"""Tests for T6 PackageNarrative eval set (Section 7.4, 7.7)."""

from __future__ import annotations

import json

import pytest

from survey_agent.cli import main as cli_main


def test_t6_eval_passes_all_10_fixtures(capsys: pytest.CaptureFixture[str]) -> None:
    rc = cli_main(["eval", "--tasks", "T6"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "PASS"
    t6 = out["tasks"]["T6"]
    assert t6["fixture_count"] == 10
    assert t6["clean_count"] == 6
    assert t6["adversarial_count"] == 4
    assert t6["metrics"]["unbound_escaped_count"] == 0
