"""F7 review package assembly and F8 exit-code tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from survey_agent.errors import SurveyGateError, SurveyPolicyError
from survey_agent.review_package import assemble_review_package
from survey_agent.run_record import RunRecordWriter

ROOT = Path(__file__).resolve().parent.parent


def _closed_run(audit_dir: Path) -> Path:
    audit_dir.mkdir(parents=True, exist_ok=True)
    run_id = "00000000-0000-4000-8000-0000000000f7"
    run_file = audit_dir / f"run_{run_id}.jsonl"
    with RunRecordWriter(run_file, run_id=run_id, operator_id="pls_user") as writer:
        writer.append("RUN_START", {"sproj_sha256": "1" * 64})
        writer.append("RUN_END", {"status": "COMPLETE"})
    return run_file


def test_f7_rejects_stale_artifact(tmp_path: Path) -> None:
    job = json.loads((ROOT / "tests" / "golden" / "m4_review_pkg" / "clean_job.json").read_text(encoding="utf-8"))
    run_file = _closed_run(tmp_path / "audit")
    stale_artifacts = [{"name": "adjusted_network.json", "status": "STALE", "sha256": "a" * 64}]
    with pytest.raises(SurveyGateError) as exc:
        assemble_review_package(
            job_info=job,
            artifacts=stale_artifacts,
            run_record_path=run_file,
            output_dir=tmp_path / "pkg",
        )
    assert exc.value.code == "ARTIFACT_STALE"


def test_f7_rejects_broken_audit_chain(tmp_path: Path) -> None:
    job = json.loads((ROOT / "tests" / "golden" / "m4_review_pkg" / "clean_job.json").read_text(encoding="utf-8"))
    run_file = _closed_run(tmp_path / "audit")
    text = run_file.read_text(encoding="utf-8")
    run_file.write_text(text.replace("COMPLETE", "TAMPERED"), encoding="utf-8")
    with pytest.raises(SurveyPolicyError) as exc:
        assemble_review_package(
            job_info=job,
            artifacts=job["artifacts"],
            run_record_path=run_file,
            output_dir=tmp_path / "pkg",
        )
    assert exc.value.code == "AUDIT_CHAIN_BROKEN"
