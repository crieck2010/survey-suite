"""Subprocess-first engine runner and F1-F4 orchestration (Wiring Spec v0.3.0).

Implements:
- Isolated subprocess execution with 180s default timeout, process-tree kill,
  .part/.tmp cleanup, and zero auto-retry (Section 3.1, 3.3, D26).
- Strict D24 --json enforcement: non-JSON stdout under --json is a hard failure
  (ENGINE_NONZERO_EXIT), never a tolerant-parse fallback.
- Copy-then-verify ingest (.part -> flush -> fsync -> SHA-256 -> os.replace)
  into raw/ and records/ (Section 3.3).
- Hard block on `survey_opus submit` (Section 3.2, G5).
- F1-F4 end-to-end orchestration with append-only hash-chained JSONL run record.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import platform
import shutil
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Sequence

from survey_agent import __version__
from survey_agent.errors import (
    SurveyCRSError,
    SurveyGateError,
    SurveyInputError,
)
from survey_agent.providers import validate_project_cloud_policy
from survey_agent.run_record import RunRecordWriter
from survey_agent.units import validate_linear_unit

DEFAULT_TIMEOUT_SECONDS = 180.0
JOB_SUBDIRS: tuple[str, ...] = (
    "raw",
    "records",
    "processed",
    "deliverables",
    "audit",
)


@dataclasses.dataclass(frozen=True)
class IngestResult:
    """Result of a copy-then-verify ingest operation."""

    source_name: str
    dest_path: Path
    byte_size: int
    sha256: str


@dataclasses.dataclass(frozen=True)
class EngineResult:
    """Result of an isolated engine subprocess call."""

    engine_name: str
    command_argv: tuple[str, ...]
    exit_code: int
    elapsed_ms: int
    stdout_text: str
    stderr_text: str
    parsed_json: dict[str, Any] | None


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def cleanup_temp_artifacts(directories: Sequence[Path]) -> list[str]:
    """Remove leftover .part and .tmp files inside the given directories."""
    removed: list[str] = []
    for d in directories:
        if not d.is_dir():
            continue
        for p in d.iterdir():
            if p.is_file() and (p.name.endswith(".part") or p.name.endswith(".tmp")):
                try:
                    p.unlink()
                    removed.append(p.name)
                except OSError:
                    pass
    return removed


def atomic_write_bytes(dest_path: Path, data: bytes) -> str:
    """Write bytes to a sibling .tmp file, fsync, and atomically os.replace."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_name(f"{dest_path.name}.tmp")
    digest = hashlib.sha256(data).hexdigest()
    try:
        with tmp_path.open("wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, dest_path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink()
        raise
    return digest


def atomic_write_json(dest_path: Path, payload: Any) -> str:
    raw = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    return atomic_write_bytes(dest_path, raw)


def copy_then_verify_ingest(
    src_path: Path,
    dest_dir: Path,
    *,
    final_name: str | None = None,
) -> IngestResult:
    """Copy a raw or record file via .part -> fsync -> SHA-256 -> os.replace."""
    src = Path(src_path)
    if not src.is_file():
        raise FileNotFoundError(f"ingest source not found: {src}")
    dest_dir.mkdir(parents=True, exist_ok=True)
    name = final_name or src.name
    final_path = dest_dir / name
    part_path = dest_dir / f"{name}.part"
    h = hashlib.sha256()
    byte_size = 0
    try:
        with src.open("rb") as rfh, part_path.open("wb") as wfh:
            for chunk in iter(lambda: rfh.read(65536), b""):
                wfh.write(chunk)
                h.update(chunk)
                byte_size += len(chunk)
            wfh.flush()
            os.fsync(wfh.fileno())
        digest = h.hexdigest()
        os.replace(part_path, final_path)
    except Exception:
        if part_path.exists():
            part_path.unlink()
        raise
    return IngestResult(
        source_name=name,
        dest_path=final_path,
        byte_size=byte_size,
        sha256=digest,
    )


def _kill_process_tree(proc: subprocess.Popen[str]) -> None:
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            capture_output=True,
            check=False,
        )
    else:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except OSError:
            try:
                proc.kill()
            except OSError:
                pass


def _guard_forbidden_opus_submit(argv: Sequence[str]) -> None:
    tokens = [str(t) for t in argv]
    for idx, tok in enumerate(tokens):
        if "survey_opus" in tok:
            if "submit" in tokens[idx + 1 :]:
                raise SurveyGateError(
                    code="CLOUD_EGRESS_BLOCKED",
                    phase="F4",
                    what_happened="Refused forbidden 'survey_opus submit' invocation.",
                    why_it_matters="Only offline 'survey_opus parse' is permitted by policy.",
                    recommended_action="Parse an emailed OPUS report locally with 'survey_opus.cli parse'.",
                )


def run_engine_subprocess(
    argv: Sequence[str],
    *,
    phase: str,
    engine_name: str,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    expect_json: bool = True,
    cleanup_dirs: Sequence[Path] = (),
) -> EngineResult:
    """Execute one engine command in an isolated subprocess with strict D24/D26 rules."""
    _guard_forbidden_opus_submit(argv)
    start = time.monotonic()
    popen_kwargs: dict[str, Any] = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "cwd": str(cwd) if cwd else None,
        "env": env,
    }
    if sys.platform != "win32":
        popen_kwargs["start_new_session"] = True

    proc = subprocess.Popen(list(argv), **popen_kwargs)
    try:
        stdout_text, stderr_text = proc.communicate(timeout=timeout_seconds)
    except subprocess.TimeoutExpired:
        _kill_process_tree(proc)
        try:
            proc.communicate(timeout=5)
        except Exception:
            pass
        cleanup_temp_artifacts(cleanup_dirs)
        elapsed_ms = int((time.monotonic() - start) * 1000)
        raise SurveyGateError(
            code="ENGINE_TIMEOUT",
            phase=phase,
            what_happened=(
                f"Engine '{engine_name}' exceeded timeout of {timeout_seconds}s "
                f"(elapsed {elapsed_ms}ms)."
            ),
            why_it_matters="Timed-out engine runs must fail closed with zero auto-retry.",
            recommended_action="Inspect inputs and run parameters before starting a new run.",
        )

    elapsed_ms = int((time.monotonic() - start) * 1000)
    exit_code = int(proc.returncode or 0)
    if exit_code != 0:
        cleanup_temp_artifacts(cleanup_dirs)
        err_snippet = (stderr_text or stdout_text).strip()[:400]
        if "crs mismatch" in err_snippet.lower() or "different projected crs" in err_snippet.lower():
            raise SurveyCRSError(
                code="CRS_MISMATCH",
                phase=phase,
                what_happened=f"Engine '{engine_name}' reported CRS mismatch (exit {exit_code}): {err_snippet}",
                why_it_matters="Mixed coordinate reference systems corrupt survey geometry.",
                recommended_action="Verify input CRS matches .sproj crs.epsg_or_wkt2 before re-running.",
            )
        raise SurveyGateError(
            code="ENGINE_NONZERO_EXIT",
            phase=phase,
            what_happened=f"Engine '{engine_name}' exited with code {exit_code}: {err_snippet}",
            why_it_matters="Engine failures stop the pipeline immediately without silent fallback.",
            recommended_action="Review stderr output and fix the input before re-running.",
        )

    parsed_json: dict[str, Any] | None = None
    if expect_json:
        raw_out = stdout_text.strip()
        if not raw_out:
            cleanup_temp_artifacts(cleanup_dirs)
            raise SurveyGateError(
                code="ENGINE_NONZERO_EXIT",
                phase=phase,
                what_happened=f"Engine '{engine_name}' emitted empty stdout under --json.",
                why_it_matters="D24 forbids tolerant-parse fallback when --json output is invalid.",
                recommended_action="Ensure the engine emits a single valid JSON object to stdout.",
            )
        try:
            obj = json.loads(raw_out)
        except json.JSONDecodeError as exc:
            cleanup_temp_artifacts(cleanup_dirs)
            raise SurveyGateError(
                code="ENGINE_NONZERO_EXIT",
                phase=phase,
                what_happened=(
                    f"Engine '{engine_name}' emitted non-JSON stdout under --json: "
                    f"{exc.msg} at pos {exc.pos}."
                ),
                why_it_matters="D24 forbids tolerant-parse fallback when --json output is invalid.",
                recommended_action="Fix engine stdout to emit pure JSON under --json.",
            )
        if not isinstance(obj, dict):
            cleanup_temp_artifacts(cleanup_dirs)
            raise SurveyGateError(
                code="ENGINE_NONZERO_EXIT",
                phase=phase,
                what_happened=(
                    f"Engine '{engine_name}' emitted JSON type {type(obj).__name__} "
                    "instead of an object under --json."
                ),
                why_it_matters="Structured engine contracts require a JSON object payload.",
                recommended_action="Update engine CLI output to return a JSON object.",
            )
        parsed_json = obj

    return EngineResult(
        engine_name=engine_name,
        command_argv=tuple(str(a) for a in argv),
        exit_code=exit_code,
        elapsed_ms=elapsed_ms,
        stdout_text=stdout_text,
        stderr_text=stderr_text,
        parsed_json=parsed_json,
    )


def _normalize_epsg(val: str) -> str:
    s = val.strip().upper()
    if s.startswith("EPSG:"):
        return s
    if s.isdigit():
        return f"EPSG:{s}"
    return s


def _validate_sproj_for_run(data: dict[str, Any]) -> None:
    if data.get("format") != "survey-suite/project":
        raise SurveyInputError(
            code="UNIT_TAG_REQUIRED",
            phase="F1",
            what_happened="Invalid .sproj format identifier.",
            why_it_matters="F1 requires a valid survey-suite/project manifest.",
            recommended_action="Provide a valid schema_version 2 .sproj file.",
        )
    schema_ver = data.get("schema_version")
    if schema_ver != 2:
        raise SurveyInputError(
            code="UNIT_TAG_REQUIRED",
            phase="F1",
            what_happened=f"Expected .sproj schema_version 2, got {schema_ver!r}.",
            why_it_matters="W2 refuses silent in-place mutation of v1 project manifests.",
            recommended_action="Run migrate_sproj_v1_to_v2 to create a new schema_version 2 .sproj.",
        )
    crs = data.get("crs") or {}
    validate_linear_unit(str(crs.get("linear_unit", "")))
    vd = data.get("vertical_datum") or {}
    ht = vd.get("height_type", "ellipsoidal_only")
    suppress = vd.get("suppress_orthometric_outputs")
    has_geoid = bool(vd.get("geoid_model_name")) or bool(vd.get("geoid_model_version"))
    if (ht == "ellipsoidal_only" and suppress is not True) or (
        ht == "orthometric_external" and not has_geoid
    ) or (suppress is False and not has_geoid):
        raise SurveyCRSError(
            code="VERTICAL_DATUM_INCONSISTENT",
            phase="F1",
            what_happened="vertical_datum violates D12 bidirectional invariant.",
            why_it_matters="Orthometric outputs cannot be enabled without geoid metadata.",
            recommended_action="Align height_type, geoid_model_name/version, and suppress_orthometric_outputs.",
        )
    validate_project_cloud_policy(data)


def run_f1_to_f4_pipeline(
    sproj_path: Path,
    *,
    raw_csv_path: Path | None = None,
    opus_report_path: Path | None = None,
    cogo_inverse: tuple[float, float, float, float] | None = None,
    run_id: str | None = None,
    operator_id: str = "operator",
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    python_executable: str | None = None,
    env_override: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Run F1-F4 orchestration end-to-end with hash-chained audit logging."""
    sproj = Path(sproj_path).resolve()
    project_root = sproj.parent
    rid = run_id or str(uuid.uuid4())
    py_exe = python_executable or sys.executable

    for sub in JOB_SUBDIRS:
        (project_root / sub).mkdir(parents=True, exist_ok=True)
    cleanup_dirs = (
        project_root / "raw",
        project_root / "records",
        project_root / "processed",
        project_root / "deliverables",
    )

    audit_path = project_root / "audit" / f"run_{rid}.jsonl"
    sproj_data = json.loads(sproj.read_text(encoding="utf-8"))
    sproj_sha = sha256_file(sproj)

    env = dict(os.environ)
    if env_override:
        env.update(env_override)
    # Ensure src/ is importable if running directly from repo checkout
    repo_src = Path(__file__).resolve().parents[3] / "src"
    if repo_src.is_dir():
        existing_pp = env.get("PYTHONPATH", "")
        parts = [str(repo_src)] + ([existing_pp] if existing_pp else [])
        env["PYTHONPATH"] = os.pathsep.join(parts)

    stages_completed: list[str] = []
    ingested_files: list[dict[str, Any]] = []
    engine_outputs: dict[str, Any] = {}

    with RunRecordWriter(audit_path, run_id=rid, operator_id=operator_id) as writer:
        writer.append(
            "RUN_START",
            {
                "agent_version": __version__,
                "cpython_version": platform.python_version(),
                "sproj_filename": sproj.name,
                "sproj_sha256": sproj_sha,
                "phase_target": "F1-F4",
            },
        )
        try:
            # F1: Setup & manifest validation
            _validate_sproj_for_run(sproj_data)
            crs_cfg = sproj_data["crs"]
            target_epsg = _normalize_epsg(str(crs_cfg["epsg_or_wkt2"]))
            writer.append(
                "STAGE_COMPLETE",
                {
                    "phase": "F1",
                    "status": "PASS",
                    "sproj_schema_version": 2,
                    "target_crs": target_epsg,
                    "linear_unit": crs_cfg["linear_unit"],
                },
            )
            stages_completed.append("F1")

            # F2: Optional COGO check via isolated subprocess
            if cogo_inverse is not None:
                e1, n1, e2, n2 = cogo_inverse
                cogo_res = run_engine_subprocess(
                    [
                        py_exe,
                        "-m",
                        "cogo.cli",
                        "inverse",
                        "--e1",
                        str(e1),
                        "--n1",
                        str(n1),
                        "--e2",
                        str(e2),
                        "--n2",
                        str(n2),
                        "--json",
                    ],
                    phase="F2",
                    engine_name="cogo",
                    timeout_seconds=timeout_seconds,
                    cwd=project_root,
                    env=env,
                    expect_json=True,
                    cleanup_dirs=cleanup_dirs,
                )
                engine_outputs["cogo_inverse"] = cogo_res.parsed_json
                writer.append(
                    "STAGE_COMPLETE",
                    {
                        "phase": "F2",
                        "status": "PASS",
                        "engine": "cogo",
                        "elapsed_ms": cogo_res.elapsed_ms,
                    },
                )
                stages_completed.append("F2")

            # F4: CRS info verification via isolated subprocess
            crs_res = run_engine_subprocess(
                [py_exe, "-m", "crs", "info", target_epsg.removeprefix("EPSG:"), "--json"],
                phase="F4",
                engine_name="crs",
                timeout_seconds=timeout_seconds,
                cwd=project_root,
                env=env,
                expect_json=True,
                cleanup_dirs=cleanup_dirs,
            )
            crs_info = crs_res.parsed_json or {}
            returned_epsg = str(crs_info.get("epsg", "")).strip()
            if returned_epsg and _normalize_epsg(returned_epsg) != target_epsg:
                raise SurveyCRSError(
                    code="CRS_MISMATCH",
                    phase="F4",
                    what_happened=(
                        f"crs info returned {_normalize_epsg(returned_epsg)}, "
                        f"expected {target_epsg}."
                    ),
                    why_it_matters="Project CRS metadata must match registry resolution.",
                    recommended_action="Verify crs.epsg_or_wkt2 in the .sproj manifest.",
                )
            engine_outputs["crs_info"] = crs_info

            # F4: Copy-then-verify ingest + field import
            if raw_csv_path is not None:
                ing = copy_then_verify_ingest(
                    Path(raw_csv_path),
                    project_root / "raw",
                )
                ingested_files.append(
                    {
                        "folder": "raw",
                        "filename": ing.source_name,
                        "byte_size": ing.byte_size,
                        "sha256": ing.sha256,
                    }
                )
                sfield_out = project_root / "processed" / ".sfield.json"
                field_res = run_engine_subprocess(
                    [
                        py_exe,
                        "-m",
                        "field",
                        "import",
                        str(ing.dest_path),
                        "-o",
                        str(sfield_out),
                        "--target-crs",
                        target_epsg,
                        "--json",
                    ],
                    phase="F4",
                    engine_name="field",
                    timeout_seconds=timeout_seconds,
                    cwd=project_root,
                    env=env,
                    expect_json=True,
                    cleanup_dirs=cleanup_dirs,
                )
                engine_outputs["field_import"] = field_res.parsed_json
                if sfield_out.is_file():
                    ingested_files.append(
                        {
                            "folder": "processed",
                            "filename": sfield_out.name,
                            "sha256": sha256_file(sfield_out),
                        }
                    )

            # F4: Copy-then-verify ingest + survey_opus parse (never submit)
            if opus_report_path is not None:
                ing_opus = copy_then_verify_ingest(
                    Path(opus_report_path),
                    project_root / "records",
                )
                ingested_files.append(
                    {
                        "folder": "records",
                        "filename": ing_opus.source_name,
                        "byte_size": ing_opus.byte_size,
                        "sha256": ing_opus.sha256,
                    }
                )
                opus_res = run_engine_subprocess(
                    [
                        py_exe,
                        "-m",
                        "survey_opus.cli",
                        "parse",
                        str(ing_opus.dest_path),
                        "--json",
                    ],
                    phase="F4",
                    engine_name="survey_opus",
                    timeout_seconds=timeout_seconds,
                    cwd=project_root,
                    env=env,
                    expect_json=True,
                    cleanup_dirs=cleanup_dirs,
                )
                engine_outputs["opus_parse"] = opus_res.parsed_json

            writer.append(
                "STAGE_COMPLETE",
                {
                    "phase": "F4",
                    "status": "PASS",
                    "ingested_count": len(ingested_files),
                    "target_crs": target_epsg,
                },
            )
            stages_completed.append("F4")

            writer.append(
                "RUN_END",
                {
                    "status": "PASS",
                    "stages_completed": stages_completed,
                    "ingested_files": ingested_files,
                },
            )
            return {
                "status": "PASS",
                "run_id": rid,
                "audit_path": str(audit_path),
                "stages_completed": stages_completed,
                "ingested_files": ingested_files,
                "engine_outputs": engine_outputs,
            }
        except (SurveyGateError, SurveyCRSError, SurveyInputError) as exc:
            cleanup_temp_artifacts(cleanup_dirs)
            reason = "TIMEOUT" if exc.code == "ENGINE_TIMEOUT" else exc.code
            writer.append(
                "GATE_RESULT",
                {
                    "phase": exc.phase,
                    "status": "FAIL",
                    "error_code": exc.code,
                },
            )
            writer.append(
                "ERROR_STOP",
                {
                    "phase": exc.phase,
                    "reason": reason,
                    "error_code": exc.code,
                    "message": exc.what_happened,
                },
            )
            raise


VALID_ADJUSTMENT_VERDICTS: frozenset[str] = frozenset(
    {"VALID", "INVALID", "INDETERMINATE"}
)


def _derive_three_way_verdict(validity: dict[str, Any]) -> str:
    """Resolve 3-way adjustment verdict (VALID / INVALID / INDETERMINATE) fail-closed."""
    raw = validity.get("verdict")
    if isinstance(raw, str) and raw.upper() in VALID_ADJUSTMENT_VERDICTS:
        verdict = raw.upper()
        # Defense in depth: VALID requires validity.valid is True
        if verdict == "VALID" and validity.get("valid") is not True:
            return "INVALID"
        return verdict
    if validity.get("valid") is True:
        return "VALID"
    checks = validity.get("checks") or []
    by_name = {}
    for entry in checks:
        try:
            by_name[str(entry[0])] = bool(entry[1])
        except (TypeError, IndexError):
            continue
    hard_fail = (
        not by_name.get("Datum defined", True)
        or not by_name.get("Stochastic model validated", True)
        or not by_name.get("No unresolved blunders", True)
    )
    if hard_fail:
        return "INVALID"
    if by_name.get("Sufficient redundancy") is False:
        return "INDETERMINATE"
    return "INVALID"


def _enqueue_indeterminate_flag(
    queue_path: Path,
    *,
    run_id: str,
    sadj_path: Path,
    validity: dict[str, Any],
) -> dict[str, Any]:
    """Append an OPEN ADJUSTMENT_FLAG item with blank decision/rationale (Gate G3)."""
    queue_path.parent.mkdir(parents=True, exist_ok=True)
    if queue_path.is_file():
        data = json.loads(queue_path.read_text(encoding="utf-8"))
        items = list(data.get("items", []))
    else:
        data = {"schema_version": "1.0.0", "items": []}
        items = []
    item = {
        "queue_item_id": f"JQ-IND-{run_id[:8]}-{len(items) + 1:03d}",
        "category": "ADJUSTMENT_FLAG",
        "priority": "CRITICAL",
        "status": "OPEN",
        "title": "Adjustment verdict INDETERMINATE: insufficient redundancy",
        "summary": (
            f"Run {run_id} halted before F6 drafting because {sadj_path.name} "
            "returned verdict INDETERMINATE. Licensee review required."
        ),
        "checks": validity.get("checks", []),
        "decision": "",
        "rationale": {},
        "source_run_id": run_id,
    }
    items.append(item)
    data["items"] = items
    atomic_write_json(queue_path, data)
    return item


def _run_json_allowing_exit_codes(
    argv: Sequence[str],
    *,
    phase: str,
    engine_name: str,
    allowed_exit_codes: frozenset[int],
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    cleanup_dirs: Sequence[Path] = (),
) -> EngineResult:
    """Run an engine subprocess with --json, allowing expected verdict exit codes.

    Still enforces strict D24 JSON parsing: non-JSON stdout on ANY allowed exit
    code fails closed as SurveyGateError("ENGINE_NONZERO_EXIT").
    """
    _guard_forbidden_opus_submit(argv)
    start = time.monotonic()
    popen_kwargs: dict[str, Any] = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "cwd": str(cwd) if cwd else None,
        "env": env,
    }
    if sys.platform != "win32":
        popen_kwargs["start_new_session"] = True

    proc = subprocess.Popen(list(argv), **popen_kwargs)
    try:
        stdout_text, stderr_text = proc.communicate(timeout=timeout_seconds)
    except subprocess.TimeoutExpired:
        _kill_process_tree(proc)
        try:
            proc.communicate(timeout=5)
        except Exception:
            pass
        cleanup_temp_artifacts(cleanup_dirs)
        elapsed_ms = int((time.monotonic() - start) * 1000)
        raise SurveyGateError(
            code="ENGINE_TIMEOUT",
            phase=phase,
            what_happened=(
                f"Engine '{engine_name}' exceeded timeout of {timeout_seconds}s "
                f"(elapsed {elapsed_ms}ms)."
            ),
            why_it_matters="Timed-out engine runs must fail closed with zero auto-retry.",
            recommended_action="Inspect inputs and run parameters before starting a new run.",
        )

    elapsed_ms = int((time.monotonic() - start) * 1000)
    exit_code = int(proc.returncode or 0)
    if exit_code not in allowed_exit_codes:
        cleanup_temp_artifacts(cleanup_dirs)
        err_snippet = (stderr_text or stdout_text).strip()[:400]
        raise SurveyGateError(
            code="ENGINE_NONZERO_EXIT",
            phase=phase,
            what_happened=f"Engine '{engine_name}' exited with code {exit_code}: {err_snippet}",
            why_it_matters="Unexpected engine failures stop the pipeline immediately.",
            recommended_action="Review stderr output and fix the input before re-running.",
        )

    raw_out = stdout_text.strip()
    if not raw_out:
        cleanup_temp_artifacts(cleanup_dirs)
        raise SurveyGateError(
            code="ENGINE_NONZERO_EXIT",
            phase=phase,
            what_happened=f"Engine '{engine_name}' emitted empty stdout under --json.",
            why_it_matters="D24 forbids tolerant-parse fallback when --json output is invalid.",
            recommended_action="Ensure the engine emits a single valid JSON object to stdout.",
        )
    try:
        obj = json.loads(raw_out)
    except json.JSONDecodeError as exc:
        cleanup_temp_artifacts(cleanup_dirs)
        raise SurveyGateError(
            code="ENGINE_NONZERO_EXIT",
            phase=phase,
            what_happened=(
                f"Engine '{engine_name}' emitted non-JSON stdout under --json: "
                f"{exc.msg} at pos {exc.pos}."
            ),
            why_it_matters="D24 forbids tolerant-parse fallback when --json output is invalid.",
            recommended_action="Fix engine stdout to emit pure JSON under --json.",
        )
    if not isinstance(obj, dict):
        cleanup_temp_artifacts(cleanup_dirs)
        raise SurveyGateError(
            code="ENGINE_NONZERO_EXIT",
            phase=phase,
            what_happened=(
                f"Engine '{engine_name}' emitted JSON type {type(obj).__name__} "
                "instead of an object under --json."
            ),
            why_it_matters="Structured engine contracts require a JSON object payload.",
            recommended_action="Update engine CLI output to return a JSON object.",
        )

    return EngineResult(
        engine_name=engine_name,
        command_argv=tuple(str(a) for a in argv),
        exit_code=exit_code,
        elapsed_ms=elapsed_ms,
        stdout_text=stdout_text,
        stderr_text=stderr_text,
        parsed_json=obj,
    )


def _assert_no_pdfs_emitted(deliverables_dir: Path) -> None:
    pdfs = list(deliverables_dir.rglob("*.pdf")) if deliverables_dir.is_dir() else []
    if pdfs:
        names = ", ".join(p.name for p in pdfs)
        raise SurveyGateError(
            code="ADJUSTMENT_NOT_VALID",
            phase="F6",
            what_happened=f"Unexpected PDF artifact(s) present on non-VALID verdict: {names}.",
            why_it_matters="Section 2.8 requires zero plats emitted on INVALID or INDETERMINATE.",
            recommended_action="Remove stale PDF deliverables before re-running.",
        )


def run_f1_to_f6_pipeline(
    sproj_path: Path,
    *,
    raw_csv_path: Path | None = None,
    job_path: Path | None = None,
    opus_report_path: Path | None = None,
    cogo_inverse: tuple[float, float, float, float] | None = None,
    weights_path: Path | None = None,
    parcel_path: Path | None = None,
    keys_path: Path | None = None,
    prefixes_path: Path | None = None,
    basemap_path: Path | None = None,
    draft_with_exceptions: bool = False,
    run_id: str | None = None,
    operator_id: str = "operator",
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    python_executable: str | None = None,
    env_override: dict[str, str] | None = None,
    adjustflow_argv_override: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Run F1-F6 orchestration end-to-end with 3-way verdict & absolute G2/G6 gates."""
    sproj = Path(sproj_path).resolve()
    project_root = sproj.parent
    rid = run_id or str(uuid.uuid4())
    py_exe = python_executable or sys.executable

    for sub in JOB_SUBDIRS:
        (project_root / sub).mkdir(parents=True, exist_ok=True)
    processed_dir = project_root / "processed"
    deliverables_dir = project_root / "deliverables"
    cleanup_dirs = (
        project_root / "raw",
        project_root / "records",
        processed_dir,
        deliverables_dir,
    )

    audit_path = project_root / "audit" / f"run_{rid}.jsonl"
    sproj_data = json.loads(sproj.read_text(encoding="utf-8"))
    sproj_sha = sha256_file(sproj)

    env = dict(os.environ)
    if env_override:
        env.update(env_override)
    repo_src = Path(__file__).resolve().parents[3] / "src"
    if repo_src.is_dir():
        existing_pp = env.get("PYTHONPATH", "")
        parts = [str(repo_src)] + ([existing_pp] if existing_pp else [])
        env["PYTHONPATH"] = os.pathsep.join(parts)

    stages_completed: list[str] = []
    ingested_files: list[dict[str, Any]] = []
    engine_outputs: dict[str, Any] = {}
    deliverables: list[dict[str, Any]] = []

    with RunRecordWriter(audit_path, run_id=rid, operator_id=operator_id) as writer:
        writer.append(
            "RUN_START",
            {
                "agent_version": __version__,
                "cpython_version": platform.python_version(),
                "sproj_filename": sproj.name,
                "sproj_sha256": sproj_sha,
                "phase_target": "F1-F6",
            },
        )
        try:
            # F1
            _validate_sproj_for_run(sproj_data)
            crs_cfg = sproj_data["crs"]
            target_epsg = _normalize_epsg(str(crs_cfg["epsg_or_wkt2"]))
            writer.append(
                "STAGE_COMPLETE",
                {
                    "phase": "F1",
                    "status": "PASS",
                    "sproj_schema_version": 2,
                    "target_crs": target_epsg,
                    "linear_unit": crs_cfg["linear_unit"],
                },
            )
            stages_completed.append("F1")

            # F2 (optional COGO inverse check)
            if cogo_inverse is not None:
                e1, n1, e2, n2 = cogo_inverse
                cogo_res = run_engine_subprocess(
                    [
                        py_exe, "-m", "cogo.cli", "inverse",
                        "--e1", str(e1), "--n1", str(n1),
                        "--e2", str(e2), "--n2", str(n2), "--json",
                    ],
                    phase="F2",
                    engine_name="cogo",
                    timeout_seconds=timeout_seconds,
                    cwd=project_root,
                    env=env,
                    expect_json=True,
                    cleanup_dirs=cleanup_dirs,
                )
                engine_outputs["cogo_inverse"] = cogo_res.parsed_json
                writer.append(
                    "STAGE_COMPLETE",
                    {
                        "phase": "F2",
                        "status": "PASS",
                        "engine": "cogo",
                        "elapsed_ms": cogo_res.elapsed_ms,
                    },
                )
                stages_completed.append("F2")

            # F4: CRS info + optional raw CSV / OPUS ingest
            crs_res = run_engine_subprocess(
                [py_exe, "-m", "crs", "info", target_epsg.removeprefix("EPSG:"), "--json"],
                phase="F4",
                engine_name="crs",
                timeout_seconds=timeout_seconds,
                cwd=project_root,
                env=env,
                expect_json=True,
                cleanup_dirs=cleanup_dirs,
            )
            crs_info = crs_res.parsed_json or {}
            returned_epsg = str(crs_info.get("epsg", "")).strip()
            if returned_epsg and _normalize_epsg(returned_epsg) != target_epsg:
                raise SurveyCRSError(
                    code="CRS_MISMATCH",
                    phase="F4",
                    what_happened=(
                        f"crs info returned {_normalize_epsg(returned_epsg)}, "
                        f"expected {target_epsg}."
                    ),
                    why_it_matters="Project CRS metadata must match registry resolution.",
                    recommended_action="Verify crs.epsg_or_wkt2 in the .sproj manifest.",
                )
            engine_outputs["crs_info"] = crs_info

            active_job_path: Path | None = None
            if raw_csv_path is not None:
                ing = copy_then_verify_ingest(Path(raw_csv_path), project_root / "raw")
                ingested_files.append(
                    {
                        "folder": "raw",
                        "filename": ing.source_name,
                        "byte_size": ing.byte_size,
                        "sha256": ing.sha256,
                    }
                )
                active_job_path = processed_dir / ".sfield.json"
                field_res = run_engine_subprocess(
                    [
                        py_exe, "-m", "field", "import",
                        str(ing.dest_path), "-o", str(active_job_path),
                        "--target-crs", target_epsg, "--json",
                    ],
                    phase="F4",
                    engine_name="field",
                    timeout_seconds=timeout_seconds,
                    cwd=project_root,
                    env=env,
                    expect_json=True,
                    cleanup_dirs=cleanup_dirs,
                )
                engine_outputs["field_import"] = field_res.parsed_json
                ingested_files.append(
                    {
                        "folder": "processed",
                        "filename": active_job_path.name,
                        "sha256": sha256_file(active_job_path),
                    }
                )
            elif job_path is not None:
                ing_job = copy_then_verify_ingest(
                    Path(job_path), processed_dir, final_name=".sfield.json"
                )
                active_job_path = ing_job.dest_path
                ingested_files.append(
                    {
                        "folder": "processed",
                        "filename": ing_job.source_name,
                        "byte_size": ing_job.byte_size,
                        "sha256": ing_job.sha256,
                    }
                )

            if opus_report_path is not None:
                ing_opus = copy_then_verify_ingest(
                    Path(opus_report_path), project_root / "records"
                )
                ingested_files.append(
                    {
                        "folder": "records",
                        "filename": ing_opus.source_name,
                        "byte_size": ing_opus.byte_size,
                        "sha256": ing_opus.sha256,
                    }
                )
                opus_res = run_engine_subprocess(
                    [py_exe, "-m", "survey_opus.cli", "parse", str(ing_opus.dest_path), "--json"],
                    phase="F4",
                    engine_name="survey_opus",
                    timeout_seconds=timeout_seconds,
                    cwd=project_root,
                    env=env,
                    expect_json=True,
                    cleanup_dirs=cleanup_dirs,
                )
                engine_outputs["opus_parse"] = opus_res.parsed_json

            writer.append(
                "STAGE_COMPLETE",
                {
                    "phase": "F4",
                    "status": "PASS",
                    "ingested_count": len(ingested_files),
                    "target_crs": target_epsg,
                },
            )
            stages_completed.append("F4")

            # F5: Least-squares adjustment via isolated subprocess + 3-way verdict gate
            if active_job_path is None:
                raise SurveyInputError(
                    code="UNIT_TAG_REQUIRED",
                    phase="F5",
                    what_happened="No .sfield.json job or raw CSV supplied for F5 adjustment.",
                    why_it_matters="F5 requires a canonical job file.",
                    recommended_action="Pass --raw-csv or --job to survey-agent run.",
                )
            report_out = processed_dir / "adjustment_report.md"
            sadj_out = processed_dir / f"{sproj.stem}.sadj.json"
            if adjustflow_argv_override is not None:
                af_argv = list(adjustflow_argv_override)
            else:
                af_argv = [
                    py_exe, "-m", "adjustflow", "run",
                    "--job", str(active_job_path),
                    "--report", str(report_out),
                    "--out", str(sadj_out),
                    "--json",
                ]
                if weights_path is not None:
                    af_argv.extend(["--weights", str(weights_path)])

            af_res = _run_json_allowing_exit_codes(
                af_argv,
                phase="F5",
                engine_name="adjustflow",
                allowed_exit_codes=frozenset({0, 1}),
                timeout_seconds=timeout_seconds,
                cwd=project_root,
                env=env,
                cleanup_dirs=cleanup_dirs,
            )
            af_payload = af_res.parsed_json or {}
            engine_outputs["adjustflow"] = af_payload
            validity = af_payload.get("validity") or {}
            verdict = _derive_three_way_verdict(validity)

            # Absolute Section 2.8 / Gate G2 validity gate: NO override exists
            if verdict != "VALID":
                _assert_no_pdfs_emitted(deliverables_dir)
                if verdict == "INDETERMINATE":
                    q_item = _enqueue_indeterminate_flag(
                        processed_dir / "judgment_queue.json",
                        run_id=rid,
                        sadj_path=sadj_out,
                        validity=validity,
                    )
                    writer.append(
                        "GATE_RESULT",
                        {
                            "phase": "F5",
                            "status": "FAIL",
                            "error_code": "ADJUSTMENT_NOT_VALID",
                            "verdict": "INDETERMINATE",
                            "queue_item_id": q_item["queue_item_id"],
                        },
                    )
                raise SurveyGateError(
                    code="ADJUSTMENT_NOT_VALID",
                    phase="F5",
                    what_happened=(
                        f"Adjustment verdict is {verdict}; drafting refused "
                        "(zero plats emitted, no override permitted)."
                    ),
                    why_it_matters="Section 2.8 / Gate G2 requires VALID verdict before any plat.",
                    recommended_action=(
                        "Resolve adjustment issues or complete PLS review in "
                        "processed/judgment_queue.json."
                    ),
                )

            writer.append(
                "GATE_RESULT",
                {
                    "phase": "F5",
                    "status": "PASS",
                    "verdict": "VALID",
                },
            )
            writer.append(
                "STAGE_COMPLETE",
                {
                    "phase": "F5",
                    "status": "PASS",
                    "verdict": "VALID",
                    "sadj_sha256": sha256_file(sadj_out) if sadj_out.is_file() else "",
                },
            )
            stages_completed.append("F5")

            # F6: Optional linework build + optional basemap CRS check + drafting plat
            if keys_path is not None and prefixes_path is not None:
                fig_out = processed_dir / "figures.json"
                lw_res = _run_json_allowing_exit_codes(
                    [
                        py_exe, "-m", "linework", "build",
                        "--job", str(active_job_path),
                        "--keys", str(keys_path),
                        "--prefixes", str(prefixes_path),
                        "--out", str(fig_out),
                        "--strict", "--json",
                    ],
                    phase="F6",
                    engine_name="linework",
                    allowed_exit_codes=frozenset({0, 2}),
                    timeout_seconds=timeout_seconds,
                    cwd=project_root,
                    env=env,
                    cleanup_dirs=cleanup_dirs,
                )
                engine_outputs["linework"] = lw_res.parsed_json
                if lw_res.exit_code == 2 and not draft_with_exceptions:
                    raise SurveyGateError(
                        code="LINEWORK_GATE_FAILED",
                        phase="F6",
                        what_happened="linework build --strict exited 2 with flagged figures.",
                        why_it_matters="Strict linework gate stops drafting unless exceptions are opted in.",
                        recommended_action="Fix linework flags or explicitly pass --draft-with-exceptions.",
                    )
                if lw_res.exit_code == 2 and draft_with_exceptions:
                    writer.append(
                        "GATE_RESULT",
                        {
                            "phase": "F6",
                            "status": "PASS_WITH_EXCEPTIONS",
                            "draft_with_exceptions": True,
                            "flag_count": len((lw_res.parsed_json or {}).get("flags", [])),
                        },
                    )

            if basemap_path is not None:
                bm_res = run_engine_subprocess(
                    [py_exe, "-m", "basemap", "info", str(basemap_path), "--json"],
                    phase="F6",
                    engine_name="basemap",
                    timeout_seconds=timeout_seconds,
                    cwd=project_root,
                    env=env,
                    expect_json=True,
                    cleanup_dirs=cleanup_dirs,
                )
                bm_info = bm_res.parsed_json or {}
                engine_outputs["basemap"] = bm_info
                bm_epsg = str(bm_info.get("epsg", "")).strip()
                if bm_epsg and _normalize_epsg(bm_epsg) != target_epsg:
                    raise SurveyCRSError(
                        code="BASEMAP_CRS_MISMATCH",
                        phase="F6",
                        what_happened=(
                            f"Basemap CRS {_normalize_epsg(bm_epsg)} does not match "
                            f"project CRS {target_epsg}."
                        ),
                        why_it_matters="Mismatched basemap CRS misaligns drafted geometry.",
                        recommended_action="Reproject the basemap GeoTIFF to match .sproj CRS.",
                    )

            if parcel_path is not None:
                plat_pdf = deliverables_dir / "draft_plat.pdf"
                draft_res = run_engine_subprocess(
                    [
                        py_exe, "-m", "drafting", "plat",
                        "--adjusted", str(sadj_out),
                        "--parcel", str(parcel_path),
                        "--out", str(plat_pdf),
                        "--json",
                    ],
                    phase="F6",
                    engine_name="drafting",
                    timeout_seconds=timeout_seconds,
                    cwd=project_root,
                    env=env,
                    expect_json=True,
                    cleanup_dirs=cleanup_dirs,
                )
                draft_payload = draft_res.parsed_json or {}
                engine_outputs["drafting"] = draft_payload
                if not plat_pdf.is_file() or plat_pdf.stat().st_size == 0:
                    raise SurveyGateError(
                        code="ENGINE_NONZERO_EXIT",
                        phase="F6",
                        what_happened="drafting plat succeeded without writing a non-empty PDF.",
                        why_it_matters="Draft deliverable must exist on disk after F6 completion.",
                        recommended_action="Inspect drafting manifest and output permissions.",
                    )
                deliverables.append(
                    {
                        "filename": plat_pdf.name,
                        "byte_size": plat_pdf.stat().st_size,
                        "sha256": sha256_file(plat_pdf),
                        "watermarked_draft": True,
                        "seal_rendered": False,
                    }
                )

            writer.append(
                "STAGE_COMPLETE",
                {
                    "phase": "F6",
                    "status": "PASS",
                    "deliverable_count": len(deliverables),
                },
            )
            stages_completed.append("F6")

            writer.append(
                "RUN_END",
                {
                    "status": "PASS",
                    "verdict": "VALID",
                    "stages_completed": stages_completed,
                    "ingested_files": ingested_files,
                    "deliverables": deliverables,
                },
            )
            return {
                "status": "PASS",
                "verdict": "VALID",
                "run_id": rid,
                "audit_path": str(audit_path),
                "stages_completed": stages_completed,
                "ingested_files": ingested_files,
                "deliverables": deliverables,
                "engine_outputs": engine_outputs,
            }
        except (SurveyGateError, SurveyCRSError, SurveyInputError) as exc:
            cleanup_temp_artifacts(cleanup_dirs)
            reason = "TIMEOUT" if exc.code == "ENGINE_TIMEOUT" else exc.code
            writer.append(
                "GATE_RESULT",
                {
                    "phase": exc.phase,
                    "status": "FAIL",
                    "error_code": exc.code,
                },
            )
            writer.append(
                "ERROR_STOP",
                {
                    "phase": exc.phase,
                    "reason": reason,
                    "error_code": exc.code,
                    "message": exc.what_happened,
                },
            )
            raise
