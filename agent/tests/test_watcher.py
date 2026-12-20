"""Tests for optional watched-folder backlog mode (M5)."""

from __future__ import annotations

from pathlib import Path

from survey_agent.watcher import run_watched_folder

ROOT = Path(__file__).resolve().parent.parent


def test_watcher_off_by_default() -> None:
    res = run_watched_folder(ROOT / "tests" / "fixtures" / "watch_queue")
    assert res["status"] == "DISABLED"
    assert res["enabled"] is False
    assert res["processed"] == []


def test_watcher_finishes_clean_job_and_stops_on_invalid(tmp_path: Path) -> None:
    q_dir = ROOT / "tests" / "fixtures" / "watch_queue"
    out_root = tmp_path / "watch_out"
    res = run_watched_folder(q_dir, enabled=True, operator_id="pls_user", output_root=out_root)
    assert res["status"] == "STOPPED_INVALID"
    assert res["processed"] == ["01_clean_job"]
    assert res["stopped_on"] == "02_invalid_job"
    assert res["error_code"] == "ADJUSTMENT_NOT_VALID"
    assert (out_root / "01_clean_job" / "pkg" / "draft_plat.pdf").is_file()
    invalid_pdfs = list((out_root / "02_invalid_job").rglob("*.pdf")) if (out_root / "02_invalid_job").exists() else []
    assert invalid_pdfs == []
