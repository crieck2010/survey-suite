"""Tests for .githooks/pre-commit public-repo leak guard (Decision D17)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

HOOK_SRC = Path(__file__).parent.parent / ".githooks" / "pre-commit"


def _init_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo, check=True)
    hooks_dir = repo / ".githooks"
    hooks_dir.mkdir()
    dest = hooks_dir / "pre-commit"
    shutil.copy2(HOOK_SRC, dest)
    dest.chmod(dest.stat().st_mode | 0o111)
    subprocess.run(["git", "config", "core.hooksPath", ".githooks"], cwd=repo, check=True)
    return repo


def test_d17_blocks_client_artifacts_and_exempts_tests(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)

    # Allowed: normal code + tests/ fixture
    (repo / "src").mkdir()
    (repo / "src" / "mod.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "tests" / "gates").mkdir(parents=True)
    (repo / "tests" / "gates" / "g5_no_cloud.sproj").write_text("{}\n", encoding="utf-8")
    subprocess.run(["git", "add", "src/mod.py", "tests/gates/g5_no_cloud.sproj"], cwd=repo, check=True)
    ok = subprocess.run(["git", "commit", "-m", "allowed"], cwd=repo, capture_output=True, text=True)
    assert ok.returncode == 0, ok.stderr

    # Blocked cases
    blocked_paths = [
        "job.sproj",
        "sub/job.sfield.json",
        "raw/field.csv",
        "project/records/deed.pdf",
        "audit/run_123.jsonl",
        "deliverables/plat.pdf",
    ]
    for rel in blocked_paths:
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("secret\n", encoding="utf-8")
        subprocess.run(["git", "add", "-f", rel], cwd=repo, check=True)
        res = subprocess.run(["git", "commit", "-m", "should fail"], cwd=repo, capture_output=True, text=True)
        assert res.returncode != 0, f"Expected D17 hook to block {rel}"
        subprocess.run(["git", "reset", "-q", "HEAD", rel], cwd=repo, check=True)
        p.unlink()
