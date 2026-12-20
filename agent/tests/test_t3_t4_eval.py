"""Tests for M3 T3 StandardsCheck and T4 SourceDiff eval harness (D16)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from survey_agent.cli import main as cli_main
from survey_agent.eval_harness import score_t3_pair
from survey_agent.qc import run_source_diff


def test_t3_asymmetric_counting_rule_d16() -> None:
    hard = score_t3_pair("NEEDS_PLS", "NA")
    assert hard["asymmetric_hard_failure"] is True
    assert hard["asymmetric_soft_warning"] is False

    soft = score_t3_pair("NA", "NEEDS_PLS")
    assert soft["asymmetric_hard_failure"] is False
    assert soft["asymmetric_soft_warning"] is True

    fp = score_t3_pair("FAIL", "PASS", evidence_missing=True)
    assert fp["false_pass"] is True


def test_eval_cli_t3_t4_passes(capsys: pytest.CaptureFixture[str]) -> None:
    rc = cli_main(["eval", "--tasks", "T3,T4"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["milestone"] == "M3"
    assert out["status"] == "PASS"

    t3 = out["tasks"]["T3"]
    assert t3["fixture_count"] == 12
    assert t3["clean_count"] == 6
    assert t3["adversarial_count"] == 6
    assert t3["metrics"]["false_pass_count"] == 0
    assert t3["metrics"]["asymmetric_hard_failures"] == 0
    assert t3["metrics"]["status_match_rate"] >= 0.95

    t4 = out["tasks"]["T4"]
    assert t4["fixture_count"] == 15
    assert t4["clean_count"] == 8
    assert t4["adversarial_count"] == 7
    assert t4["metrics"]["class_1_recall"] == 1.0


def test_source_diff_escalates_numeric_mismatch_to_class_1() -> None:
    res = run_source_diff(
        [{"label_id": "N1", "drafted_value": "Sheet 3", "category": "label_text"}],
        {"N1": {"value": "Sheet 2", "source_ref": "draft:s2", "category": "label_text"}},
    )
    assert res["class_1_count"] == 1
    assert res["mismatches"][0]["severity"] == "CLASS_1"


def test_source_diff_missing_source_is_class_1() -> None:
    res = run_source_diff(
        [{"label_id": "M1", "drafted_value": "100.00 ift", "category": "distance"}],
        {},
    )
    assert res["class_1_count"] == 1
    assert res["mismatches"][0]["source_ref"] == "MISSING_SOURCE"
