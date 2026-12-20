"""Gate G2 test: validity gate render path (no VALID verdict, no plat, no override)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from survey_agent.errors import SurveyGateError
from survey_agent.review_package import render_draft_plat_pdf

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize(
    "fixture_rel",
    [
        "tests/gates/g2_invalid_job/job.json",
        "tests/gates/g2_indeterminate_job/job.json",
    ],
)
def test_g2_validity_gate_blocks_non_valid_jobs(tmp_path: Path, fixture_rel: str) -> None:
    job = json.loads((ROOT / fixture_rel).read_text(encoding="utf-8"))
    out_dir = tmp_path / "out"
    with pytest.raises(SurveyGateError) as exc:
        render_draft_plat_pdf(job, out_dir)
    assert exc.value.code == "ADJUSTMENT_NOT_VALID"
    pdfs = list(out_dir.rglob("*.pdf")) if out_dir.exists() else []
    assert pdfs == []
