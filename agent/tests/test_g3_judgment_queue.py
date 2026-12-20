"""Gate G3 and Decision D21 tests for judgment queue updates."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from survey_agent.errors import SurveyPolicyError
from survey_agent.judgment_queue import D21_REQUIRED_FIELDS, update_queue_item

ROOT = Path(__file__).resolve().parent.parent


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_g3_judgment_queue_blocks_agent_write(tmp_path: Path) -> None:
    q_path = tmp_path / "judgment_queue.json"
    shutil.copy(ROOT / "tests" / "golden" / "m4_review_pkg" / "judgment_queue.json", q_path)
    agent_fx = json.loads((ROOT / "tests" / "gates" / "g3_queue_agent_write.json").read_text(encoding="utf-8"))

    before = _sha256(q_path)
    with pytest.raises(SurveyPolicyError) as exc:
        update_queue_item(
            q_path,
            agent_fx["queue_item_id"],
            actor_type=agent_fx["actor_type"],
            actor_id=agent_fx["actor_id"],
            decision=agent_fx["decision"],
            rationale=agent_fx["rationale"],
            close=True,
        )
    assert exc.value.code == "AGENT_DECISION_FORBIDDEN"
    assert _sha256(q_path) == before


@pytest.mark.parametrize("blank_field", D21_REQUIRED_FIELDS)
def test_g3_d21_rejects_any_blank_rationale_field(tmp_path: Path, blank_field: str) -> None:
    q_path = tmp_path / "judgment_queue.json"
    shutil.copy(ROOT / "tests" / "golden" / "m4_review_pkg" / "judgment_queue.json", q_path)
    before = _sha256(q_path)

    rationale = {
        "evidence_relied_on": "Found granite bound per Book 123 Page 45.",
        "evidence_discounted": "Wire fence post is 1.4 ift east and modern.",
        "basis": "Original monument controls over later occupation.",
    }
    rationale[blank_field] = "   "

    with pytest.raises(SurveyPolicyError) as exc:
        update_queue_item(
            q_path,
            "JQ-001",
            actor_type="human_pls",
            actor_id="pls_user",
            decision="Hold granite bound",
            rationale=rationale,
            close=True,
        )
    assert exc.value.code == "INCOMPLETE_RATIONALE"
    assert _sha256(q_path) == before


def test_g3_d21_accepts_complete_structured_rationale(tmp_path: Path) -> None:
    q_path = tmp_path / "judgment_queue.json"
    shutil.copy(ROOT / "tests" / "golden" / "m4_review_pkg" / "judgment_queue.json", q_path)
    updated = update_queue_item(
        q_path,
        "JQ-001",
        actor_type="human_pls",
        actor_id="pls_user",
        decision="Hold granite bound",
        rationale={
            "evidence_relied_on": "Granite bound",
            "evidence_discounted": "Fence",
            "basis": "Monument hierarchy",
        },
        close=True,
    )
    assert updated["status"] == "CLOSED"
    assert updated["reviewer_id"] == "pls_user"
