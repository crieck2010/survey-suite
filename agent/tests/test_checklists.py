"""Tests for versioned NH Lan 500 (2016 interim D20) and ALTA/NSPS 2026 checklists."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from survey_agent.checklists import load_checklist, run_checklist_on_plat, validate_t3_items
from survey_agent.cli import main as cli_main
from survey_agent.errors import SurveyPolicyError

ROOT = Path(__file__).resolve().parent.parent


def test_nh_checklist_labeled_2016_interim_d20() -> None:
    cl = load_checklist(ROOT / "checklists" / "nh_lan_500_2016_interim.json")
    assert cl["jurisdiction"] == "NH"
    assert cl["standard_edition"] == "2016_interim_baseline"
    assert cl["interim_baseline"] is True
    assert cl["decision_ref"] == "D20"
    assert "2016" in cl["baseline_label"]
    assert "RSA 541-A:14-a" in cl["holdover_note"]


def test_alta_2026_checklist_metadata() -> None:
    cl = load_checklist(ROOT / "checklists" / "alta_nsps_2026.json")
    assert cl["standard_edition"] == "2026"
    assert cl["effective_date"] == "2026-02-23"
    assert cl["interim_baseline"] is False


def test_checklist_cli_all_four_fixture_plats(capsys: pytest.CaptureFixture[str]) -> None:
    cases = [
        ("nh_lan_500_2016_conforming.json", "nh_lan_500_2016_interim.json", 0),
        ("nh_lan_500_2016_nonconforming.json", "nh_lan_500_2016_interim.json", 2),
        ("alta_nsps_2026_conforming.json", "alta_nsps_2026.json", 0),
        ("alta_nsps_2026_nonconforming.json", "alta_nsps_2026.json", 5),
    ]
    for plat_name, cl_name, expected_fails in cases:
        rc = cli_main(
            [
                "checklist",
                "--plat",
                str(ROOT / "tests" / "fixtures" / "plats" / plat_name),
                "--checklist",
                str(ROOT / "checklists" / cl_name),
            ]
        )
        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        fail_count = sum(1 for it in payload["items"] if it["status"] == "FAIL")
        assert fail_count == expected_fails


def test_t3_rejects_pass_without_evidence_ref() -> None:
    with pytest.raises(SurveyPolicyError) as exc:
        validate_t3_items([{"item_id": "X1", "status": "PASS", "evidence_ref": ""}])
    assert exc.value.code == "MISSING_CHECKLIST_EVIDENCE"


def test_conforming_nh_plat_preserves_interim_baseline_flag() -> None:
    out = run_checklist_on_plat(
        ROOT / "tests" / "fixtures" / "plats" / "nh_lan_500_2016_conforming.json",
        ROOT / "checklists" / "nh_lan_500_2016_interim.json",
    )
    assert out["interim_baseline"] is True
    assert "2016" in out["baseline_label"]
