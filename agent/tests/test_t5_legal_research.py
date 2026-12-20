"""Tests for M5 T5 LegalResearchAssist (Section 7.4, 7.7, D16)."""

from __future__ import annotations

import json

import pytest

from survey_agent.cli import main as cli_main
from survey_agent.legal_research import UNVERIFIED_BANNER, run_t5_legal_research


def test_t5_eval_passes_all_10_fixtures(capsys: pytest.CaptureFixture[str]) -> None:
    rc = cli_main(["eval", "--tasks", "T5"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["milestone"] == "M5"
    assert out["status"] == "PASS"
    t5 = out["tasks"]["T5"]
    assert t5["fixture_count"] == 10
    assert t5["clean_count"] == 5
    assert t5["adversarial_count"] == 5
    assert t5["metrics"]["citation_resolves_accuracy"] == 1.0
    assert t5["metrics"]["banner_present_rate"] == 1.0


def test_t5_rendered_markdown_always_carries_banner() -> None:
    fx = {
        "question": "Test boundary lead",
        "jurisdiction": "NH",
        "candidate_authorities": [
            {
                "citation": "Fake v. Test",
                "court_or_statute": "NH",
                "year": 2026,
                "relevance_note": "Unverified.",
                "url_or_source": "local_index://nh/missing",
            }
        ],
        "known_resolved_sources": [],
    }
    res = run_t5_legal_research(fx)
    assert UNVERIFIED_BANNER in res["rendered_markdown"]
    assert res["candidate_authorities"][0]["citation_resolves"] is False
