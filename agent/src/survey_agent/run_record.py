"""Append-only hash-chained JSONL run record writer, verifier, and recovery.

Implements Decisions D10, D14, and D15 and spec Sections 7.2 and 7.5:
- 9-field envelope: seq, prev_hash, event_type, run_id, schema_version,
  timestamp_utc, operator_id, payload, line_hash.
- Genesis sentinel: "0" * 64.
- Canonical form (D14): Python reference serialization with NFC strings at write
  time only, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
  allow_nan=False.
- Single-writer OS exclusive lock raising SurveyGateError("RUN_RECORD_LOCKED").
- os.fsync after every appended line.
- Verification exit codes: 0 (PASS), 2 (FAIL / AUDIT_CHAIN_BROKEN), 3 (INCOMPLETE).
- Torn-tail archival and RUN_RESUME recovery (only for INCOMPLETE runs).
"""

from __future__ import annotations

import dataclasses
import datetime
import hashlib
import hmac
import json
import os
import sys
import unicodedata
from pathlib import Path
from typing import Any

from survey_agent.errors import (
    SurveyGateError,
    SurveyPolicyError,
    VerificationStatus,
)

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

GENESIS_HASH = "0" * 64
SCHEMA_VERSION = "1.0.0"

ENVELOPE_FIELDS: tuple[str, ...] = (
    "seq",
    "prev_hash",
    "event_type",
    "run_id",
    "schema_version",
    "timestamp_utc",
    "operator_id",
    "payload",
    "line_hash",
)

EVENT_TYPES: frozenset[str] = frozenset(
    {
        "RUN_START",
        "RUN_RESUME",
        "STAGE_COMPLETE",
        "GATE_RESULT",
        "TASK_OUTPUT",
        "MERGE_EVENT",
        "RECORD_CITATION",
        "EGRESS_EVENT",
        "REVIEW_DISPOSITION",
        "RUN_END",
        "ERROR_STOP",
    }
)

CLOSING_EVENT_TYPES: frozenset[str] = frozenset({"RUN_END", "ERROR_STOP"})


def normalize_nfc(value: Any) -> Any:
    """Recursively NFC-normalize all string values (keys and values) at write time."""
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value)
    if isinstance(value, list):
        return [normalize_nfc(item) for item in value]
    if isinstance(value, dict):
        return {
            unicodedata.normalize("NFC", str(k)): normalize_nfc(v)
            for k, v in value.items()
        }
    return value


def _assert_all_nfc(value: Any) -> bool:
    """Return True iff every string key and value is already equal to its NFC form."""
    if isinstance(value, str):
        return value == unicodedata.normalize("NFC", value)
    if isinstance(value, list):
        return all(_assert_all_nfc(item) for item in value)
    if isinstance(value, dict):
        return all(
            isinstance(k, str)
            and k == unicodedata.normalize("NFC", k)
            and _assert_all_nfc(v)
            for k, v in value.items()
        )
    return True


def canonicalize_line(line_obj: dict[str, Any]) -> bytes:
    """Return canonical UTF-8 bytes for a run record line excluding `line_hash`.

    Matches the normative Python reference rule in spec Section 7.5 (Decision D14).
    Raises `ValueError` if `NaN`, `Infinity`, or `-Infinity` appears anywhere.
    """
    hash_input = {k: v for k, v in line_obj.items() if k != "line_hash"}
    return json.dumps(
        hash_input,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def compute_line_hash(line_obj: dict[str, Any]) -> str:
    """Return 64-char lowercase hex SHA-256 of canonicalized line excluding `line_hash`."""
    return hashlib.sha256(canonicalize_line(line_obj)).hexdigest()


def _utc_now_rfc3339() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _extract_run_id_from_filename(path: Path) -> str | None:
    name = path.name
    if name.startswith("run_") and name.endswith(".jsonl"):
        return name[len("run_") : -len(".jsonl")]
    return None


def _acquire_exclusive_lock(fd: int, path: Path) -> None:
    try:
        if sys.platform == "win32":
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        raise SurveyGateError(
            code="RUN_RECORD_LOCKED",
            phase="audit",
            what_happened=f"Run record file is already locked by another writer: {path.name}.",
            why_it_matters=(
                "Concurrent writes would interleave sequence numbers and break the "
                "append-only hash chain (Decision D10)."
            ),
            recommended_action="Wait for the active writer to finish before appending or resuming.",
        ) from exc


def _release_lock(fd: int) -> None:
    try:
        if sys.platform == "win32":
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass


@dataclasses.dataclass(frozen=True)
class VerifyResult:
    """Uniform stdout JSON payload schema for `survey-agent verify-run`."""

    status: VerificationStatus
    exit_code: int
    verified_lines: int
    head_hash: str | None
    last_valid_seq: int | None
    failing_line: int | None
    reason: str | None
    warnings: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value,
            "exit_code": self.exit_code,
            "verified_lines": self.verified_lines,
            "head_hash": self.head_hash,
            "last_valid_seq": self.last_valid_seq,
            "failing_line": self.failing_line,
            "reason": self.reason,
            "warnings": list(self.warnings),
        }


class RunRecordWriter:
    """Single-writer, exclusive-locked append-only JSONL run record writer."""

    def __init__(
        self,
        path: Path | str,
        *,
        run_id: str,
        operator_id: str,
        schema_version: str = SCHEMA_VERSION,
        resume_seq: int | None = None,
        resume_prev_hash: str | None = None,
    ) -> None:
        self.path = Path(path)
        self.run_id = unicodedata.normalize("NFC", run_id)
        self.operator_id = unicodedata.normalize("NFC", operator_id)
        self.schema_version = unicodedata.normalize("NFC", schema_version)
        self._fd: int | None = None
        self._seq: int = 0 if resume_seq is None else resume_seq
        self._prev_hash: str = GENESIS_HASH if resume_prev_hash is None else resume_prev_hash
        self._closed: bool = False

    def __enter__(self) -> RunRecordWriter:
        if self._fd is None:
            self.open()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    def open(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        flags = os.O_RDWR | os.O_CREAT | os.O_APPEND
        if hasattr(os, "O_BINARY"):
            flags |= os.O_BINARY
        fd = os.open(str(self.path), flags, 0o600)
        try:
            _acquire_exclusive_lock(fd, self.path)
        except Exception:
            os.close(fd)
            raise
        self._fd = fd
        self._closed = False

    def close(self) -> None:
        if self._fd is not None:
            _release_lock(self._fd)
            os.close(self._fd)
            self._fd = None
        self._closed = True

    def append(
        self,
        event_type: str,
        payload: dict[str, Any],
        *,
        timestamp_utc: str | None = None,
    ) -> dict[str, Any]:
        """NFC-normalize, hash-chain, write, flush, and fsync one JSONL line."""
        if self._fd is None or self._closed:
            raise SurveyGateError(
                code="RUN_RECORD_LOCKED",
                phase="audit",
                what_happened="Attempted to append to a closed RunRecordWriter.",
                why_it_matters="All appends must occur while holding the exclusive file lock.",
                recommended_action="Open the RunRecordWriter via context manager before appending.",
            )
        if event_type not in EVENT_TYPES:
            raise ValueError(f"Unknown event_type: {event_type!r}")

        line_obj: dict[str, Any] = {
            "seq": self._seq,
            "prev_hash": self._prev_hash,
            "event_type": event_type,
            "run_id": self.run_id,
            "schema_version": self.schema_version,
            "timestamp_utc": timestamp_utc or _utc_now_rfc3339(),
            "operator_id": self.operator_id,
            "payload": payload,
        }
        line_obj = normalize_nfc(line_obj)
        line_hash = compute_line_hash(line_obj)
        line_obj["line_hash"] = line_hash

        raw_bytes = (
            json.dumps(
                line_obj,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
                allow_nan=False,
            ).encode("utf-8")
            + b"\n"
        )
        os.write(self._fd, raw_bytes)
        os.fsync(self._fd)

        self._prev_hash = line_hash
        self._seq += 1
        return line_obj


def _fail(
    verified_lines: int,
    head_hash: str | None,
    last_valid_seq: int | None,
    failing_line: int | None,
    reason: str,
    warnings: list[str],
) -> VerifyResult:
    return VerifyResult(
        status=VerificationStatus.FAIL,
        exit_code=VerificationStatus.FAIL.exit_code,
        verified_lines=verified_lines,
        head_hash=head_hash,
        last_valid_seq=last_valid_seq,
        failing_line=failing_line,
        reason=reason,
        warnings=warnings,
    )


def verify_run_record(path: Path | str) -> VerifyResult:
    """Verify an append-only hash-chained JSONL run record file (spec Section 7.5).

    Never normalizes stored bytes: any non-NFC string fails with `AUDIT_CHAIN_BROKEN`.
    Returns `PASS` (0), `FAIL` (2), or `INCOMPLETE` (3).
    """
    p = Path(path)
    warnings: list[str] = []
    if not p.is_file():
        return _fail(0, None, None, 0, f"Run record file not found: {p.name}", warnings)

    try:
        raw_bytes = p.read_bytes()
    except OSError as exc:
        return _fail(0, None, None, 0, f"Unable to read run record: {exc}", warnings)

    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        return _fail(0, None, None, 0, f"AUDIT_CHAIN_BROKEN: invalid UTF-8 ({exc})", warnings)

    segments = text.split("\n")
    # Exactly one trailing empty segment from final newline is permitted
    has_trailing_newline = text.endswith("\n")
    if has_trailing_newline:
        segments.pop()

    if not segments:
        return _fail(0, None, None, 0, "AUDIT_CHAIN_BROKEN: empty run record file", warnings)

    expected_run_id = _extract_run_id_from_filename(p)
    verified_lines = 0
    head_hash: str | None = None
    last_valid_seq: int | None = None
    prev_ts: str | None = None
    last_event_type: str | None = None
    torn_final_line = False

    def _reject_constants(val: str) -> Any:
        raise ValueError(f"Forbidden JSON constant: {val}")

    for idx, line_str in enumerate(segments):
        is_last = idx == len(segments) - 1
        if line_str == "":
            if is_last and not has_trailing_newline:
                torn_final_line = True
                break
            return _fail(
                verified_lines,
                head_hash,
                last_valid_seq,
                idx,
                "AUDIT_CHAIN_BROKEN: empty interior line",
                warnings,
            )

        try:
            obj = json.loads(line_str, parse_constant=_reject_constants)
        except (json.JSONDecodeError, ValueError) as exc:
            if is_last:
                torn_final_line = True
                warnings.append(f"Torn final line at index {idx}: {exc}")
                break
            return _fail(
                verified_lines,
                head_hash,
                last_valid_seq,
                idx,
                f"AUDIT_CHAIN_BROKEN: malformed interior JSON ({exc})",
                warnings,
            )

        if not isinstance(obj, dict):
            return _fail(
                verified_lines,
                head_hash,
                last_valid_seq,
                idx,
                "AUDIT_CHAIN_BROKEN: line is not a JSON object",
                warnings,
            )

        missing = [f for f in ENVELOPE_FIELDS if f not in obj]
        if missing:
            return _fail(
                verified_lines,
                head_hash,
                last_valid_seq,
                idx,
                f"AUDIT_CHAIN_BROKEN: missing envelope fields {missing}",
                warnings,
            )

        if not _assert_all_nfc(obj):
            return _fail(
                verified_lines,
                head_hash,
                last_valid_seq,
                idx,
                "AUDIT_CHAIN_BROKEN: non-NFC string stored on disk",
                warnings,
            )

        if obj["seq"] != idx:
            return _fail(
                verified_lines,
                head_hash,
                last_valid_seq,
                idx,
                f"AUDIT_CHAIN_BROKEN: expected seq={idx}, got {obj['seq']!r}",
                warnings,
            )

        if idx == 0:
            if obj["event_type"] != "RUN_START":
                return _fail(
                    verified_lines,
                    head_hash,
                    last_valid_seq,
                    idx,
                    f"AUDIT_CHAIN_BROKEN: line 0 event_type must be RUN_START, got {obj['event_type']!r}",
                    warnings,
                )
            if obj["prev_hash"] != GENESIS_HASH:
                return _fail(
                    verified_lines,
                    head_hash,
                    last_valid_seq,
                    idx,
                    "AUDIT_CHAIN_BROKEN: line 0 prev_hash must equal genesis sentinel",
                    warnings,
                )
        else:
            if obj["prev_hash"] != head_hash:
                return _fail(
                    verified_lines,
                    head_hash,
                    last_valid_seq,
                    idx,
                    "AUDIT_CHAIN_BROKEN: prev_hash does not match prior line_hash",
                    warnings,
                )

        if expected_run_id is not None and obj["run_id"] != expected_run_id:
            return _fail(
                verified_lines,
                head_hash,
                last_valid_seq,
                idx,
                f"AUDIT_CHAIN_BROKEN: run_id {obj['run_id']!r} does not match filename run_id {expected_run_id!r}",
                warnings,
            )

        if obj["event_type"] not in EVENT_TYPES:
            return _fail(
                verified_lines,
                head_hash,
                last_valid_seq,
                idx,
                f"AUDIT_CHAIN_BROKEN: unknown event_type {obj['event_type']!r}",
                warnings,
            )

        try:
            computed = compute_line_hash(obj)
        except ValueError as exc:
            return _fail(
                verified_lines,
                head_hash,
                last_valid_seq,
                idx,
                f"AUDIT_CHAIN_BROKEN: canonicalization failed ({exc})",
                warnings,
            )

        recorded = obj["line_hash"]
        if not isinstance(recorded, str) or not hmac.compare_digest(computed, recorded):
            return _fail(
                verified_lines,
                head_hash,
                last_valid_seq,
                idx,
                "AUDIT_CHAIN_BROKEN: line_hash mismatch",
                warnings,
            )

        ts = obj["timestamp_utc"]
        if prev_ts is not None and isinstance(ts, str) and ts < prev_ts:
            warnings.append(f"Non-monotonic timestamp_utc at seq={idx}: {ts} < {prev_ts}")
        if isinstance(ts, str):
            prev_ts = ts

        verified_lines += 1
        head_hash = recorded
        last_valid_seq = idx
        last_event_type = obj["event_type"]

    if verified_lines == 0:
        return _fail(0, None, None, 0, "AUDIT_CHAIN_BROKEN: no valid RUN_START line", warnings)

    if torn_final_line or not has_trailing_newline:
        return VerifyResult(
            status=VerificationStatus.INCOMPLETE,
            exit_code=VerificationStatus.INCOMPLETE.exit_code,
            verified_lines=verified_lines,
            head_hash=head_hash,
            last_valid_seq=last_valid_seq,
            failing_line=None,
            reason="Torn or unterminated final line; eligible for RUN_RESUME",
            warnings=warnings,
        )

    if last_event_type not in CLOSING_EVENT_TYPES:
        return VerifyResult(
            status=VerificationStatus.INCOMPLETE,
            exit_code=VerificationStatus.INCOMPLETE.exit_code,
            verified_lines=verified_lines,
            head_hash=head_hash,
            last_valid_seq=last_valid_seq,
            failing_line=None,
            reason=f"Run not closed (last event_type={last_event_type}); eligible for RUN_RESUME",
            warnings=warnings,
        )

    return VerifyResult(
        status=VerificationStatus.PASS,
        exit_code=VerificationStatus.PASS.exit_code,
        verified_lines=verified_lines,
        head_hash=head_hash,
        last_valid_seq=last_valid_seq,
        failing_line=None,
        reason=None,
        warnings=warnings,
    )


def resume_incomplete_run(
    run_path: Path | str,
    *,
    operator_id: str,
    discrepancy_register_path: Path | str | None = None,
    payload: dict[str, Any] | None = None,
) -> RunRecordWriter:
    """Validate and prepare an `INCOMPLETE` run record for resumption (spec Section 7.2).

    Refuses to resume `FAIL` runs with `SurveyPolicyError("AUDIT_CHAIN_BROKEN")`.
    If a torn final line exists, archives the torn tail bytes to
    `audit/torn_<run_id>_<timestamp>.bin`, logs `TORN_RUN_LINE` to
    `processed/discrepancy_register.json`, truncates cleanly to the last valid
    `\n`-terminated line, and returns an open, locked `RunRecordWriter` after
    appending `RUN_RESUME`.
    """
    p = Path(run_path)
    result = verify_run_record(p)
    if result.status is VerificationStatus.FAIL:
        raise SurveyPolicyError(
            code="AUDIT_CHAIN_BROKEN",
            phase="audit",
            what_happened=f"Refusing to resume corrupted run record: {result.reason}",
            why_it_matters=(
                "Interior corruption is never repairable by truncation and indicates "
                "possible tampering (spec Section 7.2)."
            ),
            recommended_action="Investigate the corrupted run record line before proceeding.",
        )

    if result.status is VerificationStatus.PASS:
        raise SurveyGateError(
            code="RUN_RECORD_LOCKED",
            phase="audit",
            what_happened="Cannot resume a run that is already closed with status PASS.",
            why_it_matters="Closed runs are immutable audit records.",
            recommended_action="Start a new run record with a new run_id.",
        )

    run_id = _extract_run_id_from_filename(p) or "unknown"
    raw = p.read_bytes()

    # Locate the exact byte boundary after `verified_lines` newline-terminated valid lines
    valid_end = 0
    lines_seen = 0
    for idx_byte in range(len(raw)):
        if raw[idx_byte : idx_byte + 1] == b"\n":
            lines_seen += 1
            if lines_seen == result.verified_lines:
                valid_end = idx_byte + 1
                break

    torn_bytes = raw[valid_end:]
    torn_archive_info: dict[str, Any] | None = None
    if torn_bytes:
        ts_slug = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        torn_file = p.parent / f"torn_{run_id}_{ts_slug}.bin"
        torn_file.write_bytes(torn_bytes)
        torn_sha = hashlib.sha256(torn_bytes).hexdigest()
        torn_archive_info = {
            "category": "TORN_RUN_LINE",
            "torn_file": torn_file.name,
            "sha256": torn_sha,
            "byte_length": len(torn_bytes),
            "timestamp_utc": _utc_now_rfc3339(),
            "run_id": run_id,
        }
        # Atomic truncation to last valid newline-terminated line
        with open(p, "r+b") as fh:
            fh.truncate(valid_end)
            fh.flush()
            os.fsync(fh.fileno())

        # Log to discrepancy register (default sibling processed/discrepancy_register.json)
        reg_path = (
            Path(discrepancy_register_path)
            if discrepancy_register_path is not None
            else p.parent.parent / "processed" / "discrepancy_register.json"
        )
        reg_path.parent.mkdir(parents=True, exist_ok=True)
        if reg_path.exists():
            register = json.loads(reg_path.read_text(encoding="utf-8"))
        else:
            register = {"schema_version": "1.0.0", "entries": []}
        register.setdefault("entries", []).append(torn_archive_info)
        tmp_reg = reg_path.with_suffix(".json.tmp")
        tmp_reg.write_text(
            json.dumps(register, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp_reg, reg_path)

    next_seq = (result.last_valid_seq or 0) + 1
    writer = RunRecordWriter(
        p,
        run_id=run_id,
        operator_id=operator_id,
        resume_seq=next_seq,
        resume_prev_hash=result.head_hash,
    )
    writer.open()
    resume_payload: dict[str, Any] = dict(payload or {})
    if torn_archive_info is not None:
        resume_payload["torn_tail"] = torn_archive_info
    writer.append("RUN_RESUME", resume_payload)
    return writer
