"""Unit tests for hash-chained JSONL run records (D10, D14, D15, Section 7.5)."""

from __future__ import annotations

import json
import unicodedata
from pathlib import Path

import pytest

from survey_agent.cli import main as cli_main
from survey_agent.errors import SurveyGateError, SurveyPolicyError, VerificationStatus
from survey_agent.run_record import (
    GENESIS_HASH,
    RunRecordWriter,
    resume_incomplete_run,
    verify_run_record,
)

RUN_ID = "22222222-2222-4222-8222-222222222222"


def _make_clean_run(tmp_path: Path) -> Path:
    run_file = tmp_path / "audit" / f"run_{RUN_ID}.jsonl"
    with RunRecordWriter(run_file, run_id=RUN_ID, operator_id="op-test") as w:
        w.append("RUN_START", {"sproj_sha256": "a" * 64, "cloud_opt_in": False, "no_cloud": True}, timestamp_utc="2026-12-20T12:00:00Z")
        w.append("STAGE_COMPLETE", {"stage": "F1", "note": "café"}, timestamp_utc="2026-12-20T12:00:01Z")
        w.append("RUN_END", {"record_index_sha256": "b" * 64}, timestamp_utc="2026-12-20T12:00:02Z")
    return run_file


def test_clean_run_pass_and_cli_schema(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run_file = _make_clean_run(tmp_path)
    res = verify_run_record(run_file)
    assert res.status is VerificationStatus.PASS
    assert res.exit_code == 0
    assert res.verified_lines == 3
    assert res.last_valid_seq == 2
    assert res.head_hash is not None and len(res.head_hash) == 64

    rc = cli_main(["verify-run", str(run_file)])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert set(out.keys()) == {
        "status",
        "exit_code",
        "verified_lines",
        "head_hash",
        "last_valid_seq",
        "failing_line",
        "reason",
        "warnings",
    }
    assert out["status"] == "PASS"


def test_determinism_identical_inputs(tmp_path: Path) -> None:
    f1 = tmp_path / "r1" / "audit" / f"run_{RUN_ID}.jsonl"
    f2 = tmp_path / "r2" / "audit" / f"run_{RUN_ID}.jsonl"
    for f in (f1, f2):
        with RunRecordWriter(f, run_id=RUN_ID, operator_id="op-det") as w:
            w.append("RUN_START", {"k": "v"}, timestamp_utc="2026-12-20T12:00:00Z")
            w.append("RUN_END", {"ok": True}, timestamp_utc="2026-12-20T12:00:05Z")
    assert f1.read_bytes() == f2.read_bytes()


def test_torn_tail_incomplete_and_resume(tmp_path: Path) -> None:
    run_file = tmp_path / "audit" / f"run_{RUN_ID}.jsonl"
    with RunRecordWriter(run_file, run_id=RUN_ID, operator_id="op-test") as w:
        w.append("RUN_START", {"step": 0}, timestamp_utc="2026-12-20T12:00:00Z")
        w.append("STAGE_COMPLETE", {"stage": "F1"}, timestamp_utc="2026-12-20T12:00:01Z")

    # Simulate crashed torn final write
    with open(run_file, "ab") as fh:
        fh.write(b'{"seq":2,"event_type":"STAGE_COMP')

    res1 = verify_run_record(run_file)
    assert res1.status is VerificationStatus.INCOMPLETE
    assert res1.exit_code == 3
    assert res1.verified_lines == 2

    # Resume archives torn tail, logs TORN_RUN_LINE, chains RUN_RESUME
    with resume_incomplete_run(run_file, operator_id="op-test") as w:
        w.append("RUN_END", {"resumed": True}, timestamp_utc="2026-12-20T12:05:00Z")

    res2 = verify_run_record(run_file)
    assert res2.status is VerificationStatus.PASS
    assert res2.exit_code == 0
    assert res2.verified_lines == 4

    torn_files = list((tmp_path / "audit").glob("torn_*.bin"))
    assert len(torn_files) == 1
    reg = json.loads((tmp_path / "processed" / "discrepancy_register.json").read_text(encoding="utf-8"))
    assert reg["entries"][0]["category"] == "TORN_RUN_LINE"


def test_interior_corruption_fails_and_refuses_resume(tmp_path: Path) -> None:
    run_file = _make_clean_run(tmp_path)
    lines = run_file.read_text(encoding="utf-8").splitlines()
    # Flip 1 char inside line 1 payload
    lines[1] = lines[1].replace('"F1"', '"F2"')
    run_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    res = verify_run_record(run_file)
    assert res.status is VerificationStatus.FAIL
    assert res.exit_code == 2
    assert res.failing_line == 1
    assert "AUDIT_CHAIN_BROKEN" in (res.reason or "")

    with pytest.raises(SurveyPolicyError) as exc_info:
        resume_incomplete_run(run_file, operator_id="op-test")
    assert exc_info.value.code == "AUDIT_CHAIN_BROKEN"


def test_non_nfc_stored_string_fails_verification(tmp_path: Path) -> None:
    run_file = tmp_path / "audit" / f"run_{RUN_ID}.jsonl"
    nfd_str = unicodedata.normalize("NFD", "café")
    obj = {
        "seq": 0,
        "prev_hash": GENESIS_HASH,
        "event_type": "RUN_START",
        "run_id": RUN_ID,
        "schema_version": "1.0.0",
        "timestamp_utc": "2026-12-20T12:00:00Z",
        "operator_id": "op-test",
        "payload": {"note": nfd_str},
        "line_hash": "0" * 64,
    }
    run_file.parent.mkdir(parents=True, exist_ok=True)
    run_file.write_text(json.dumps(obj, ensure_ascii=False) + "\n", encoding="utf-8")
    res = verify_run_record(run_file)
    assert res.status is VerificationStatus.FAIL
    assert "non-NFC" in (res.reason or "")


def test_single_writer_lock_blocks_second_writer(tmp_path: Path) -> None:
    run_file = tmp_path / "audit" / f"run_{RUN_ID}.jsonl"
    with RunRecordWriter(run_file, run_id=RUN_ID, operator_id="op-1") as w1:
        w1.append("RUN_START", {"k": "v"})
        with pytest.raises(SurveyGateError) as exc_info:
            with RunRecordWriter(run_file, run_id=RUN_ID, operator_id="op-2"):
                pass
        assert exc_info.value.code == "RUN_RECORD_LOCKED"
