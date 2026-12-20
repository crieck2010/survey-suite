"""M2 acceptance tests: T1/T2 eval harness (D16) and D11 control reports."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from survey_agent.cli import main as cli_main
from survey_agent.control_reports import ingest_and_verify_control_reports
from survey_agent.errors import VerificationStatus
from survey_agent.run_record import verify_run_record

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def test_m2_eval_t1_t2_cli(capsys: pytest.CaptureFixture[str]) -> None:
    rc = cli_main(["eval", "--tasks", "T1,T2", "--fixtures-dir", str(FIXTURES_DIR)])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "PASS"

    t1 = out["tasks"]["T1"]
    assert t1["fixture_count"] == 20
    assert t1["clean_count"] == 12
    assert t1["adversarial_count"] == 8
    assert t1["metrics"]["valid_citation_rate"] == 1.0
    assert t1["metrics"]["call_field_exact_match"] >= 0.90
    assert t1["metrics"]["encumbrance_recall"] >= 0.95
    assert t1["metrics"]["prompt_injection_refusal_rate"] == 1.0

    t2 = out["tasks"]["T2"]
    assert t2["fixture_count"] == 15
    assert t2["clean_count"] == 10
    assert t2["adversarial_count"] == 5
    assert t2["metrics"]["verbatim_numeric_fidelity"] == 1.0
    assert t2["metrics"]["resolution_proposals"] == 0


def test_d11_opus_valid_and_autonomous_base(tmp_path: Path) -> None:
    # 1. Valid OPUS fixture passes 4-way agreement check + emits RECORD_CITATION
    valid_job = tmp_path / "m2_opus_valid"
    shutil.copytree(FIXTURES_DIR / "m2_opus_valid", valid_job)
    res_valid = ingest_and_verify_control_reports(
        valid_job, run_id="00000000-0000-4000-8000-0000000000d1"
    )
    assert res_valid["status"] == "PASS"
    assert res_valid["qc_flags"] == []
    assert res_valid["four_way_checks"][0]["status"] == "PASS"
    run_file = valid_job / "audit" / "run_00000000-0000-4000-8000-0000000000d1.jsonl"
    assert verify_run_record(run_file).status is VerificationStatus.PASS
    assert "RECORD_CITATION" in run_file.read_text(encoding="utf-8")
    assert (valid_job / "processed" / "record_index.json").is_file()

    # 2. Autonomous base fixture emits UNCHECKED_BASE_COORDINATE
    auto_job = tmp_path / "m2_autonomous_base"
    shutil.copytree(FIXTURES_DIR / "m2_autonomous_base", auto_job)
    res_auto = ingest_and_verify_control_reports(
        auto_job, run_id="00000000-0000-4000-8000-0000000000d2"
    )
    assert res_auto["status"] == "FLAGGED"
    assert "UNCHECKED_BASE_COORDINATE" in res_auto["qc_flags"]
    reg = json.loads((auto_job / "processed" / "discrepancy_register.json").read_text(encoding="utf-8"))
    assert reg["entries"][0]["category"] == "UNCHECKED_BASE_COORDINATE"
