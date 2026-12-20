"""Judgment queue engine with Gate G3 and Decision D21 structured rationale enforcement.

Pure-Python engine module with zero UI imports (Gate G7).
Implements spec Section 7.6, Gate G3 (AGENT_DECISION_FORBIDDEN), and Decision D21
(three required non-empty free-text fields: evidence_relied_on, evidence_discounted, basis).
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from survey_agent.errors import SurveyPolicyError

BOUNDARY_HIERARCHY = (
    "natural_monuments",
    "artificial_monuments",
    "adjoiners",
    "courses_distances",
    "area",
    "coordinates",
)

QUEUE_PRIORITIES = frozenset({"CRITICAL", "HIGH", "NORMAL"})
QUEUE_CATEGORIES = frozenset(
    {
        "BOUNDARY_DISCREPANCY",
        "AMBIGUITY",
        "UNWRITTEN_RIGHTS",
        "LOW_CONFIDENCE_PARSE",
        "STANDARDS_EXCEPTION",
        "ADJUSTMENT_FLAG",
    }
)
STRUCTURED_RATIONALE_CATEGORIES = frozenset({"BOUNDARY_DISCREPANCY", "AMBIGUITY"})
D21_REQUIRED_FIELDS = ("evidence_relied_on", "evidence_discounted", "basis")


def validate_d21_rationale(rationale: Any) -> dict[str, str]:
    """Enforce Decision D21 structured rationale presence (no character minimum).

    Substantive adequacy of a human PLS rationale is not mechanically scored.
    """
    if not isinstance(rationale, dict):
        raise SurveyPolicyError(
            code="INCOMPLETE_RATIONALE",
            phase="F8",
            what_happened="Boundary or ambiguity rationale must be a structured object.",
            why_it_matters="Decision D21 rejects bare strings or checkboxes on boundary items.",
            recommended_action=(
                "Provide rationale with non-empty evidence_relied_on, "
                "evidence_discounted, and basis fields."
            ),
        )
    missing = [
        f for f in D21_REQUIRED_FIELDS
        if not isinstance(rationale.get(f), str) or not rationale[f].strip()
    ]
    if missing:
        raise SurveyPolicyError(
            code="INCOMPLETE_RATIONALE",
            phase="F8",
            what_happened=f"Missing or blank D21 rationale field(s): {', '.join(missing)}.",
            why_it_matters="Decision D21 forbids closing boundary/ambiguity items with blank fields.",
            recommended_action="Populate all three D21 rationale fields before closing.",
        )
    return {f: rationale[f].strip() for f in D21_REQUIRED_FIELDS}


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    payload = json.dumps(data, indent=2, sort_keys=True) + "\n"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(payload)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def update_queue_item(
    queue_path: str | Path,
    item_id: str,
    *,
    actor_type: str,
    actor_id: str,
    decision: str,
    rationale: Any,
    close: bool = True,
    package_hash: str = "",
) -> dict[str, Any]:
    """Update a judgment queue item as a human PLS only (Gate G3 + D21).

    Raises SurveyPolicyError(AGENT_DECISION_FORBIDDEN) for any non-human actor
    without modifying queue_path.
    """
    if actor_type != "human_pls":
        raise SurveyPolicyError(
            code="AGENT_DECISION_FORBIDDEN",
            phase="F8",
            what_happened=f"Actor type '{actor_type}' attempted to decide queue item '{item_id}'.",
            why_it_matters="Hard constraint 3 forbids agents from resolving boundary discrepancies.",
            recommended_action="Route the item to a licensed surveyor (actor_type='human_pls').",
        )

    p = Path(queue_path)
    data = json.loads(p.read_text(encoding="utf-8"))
    items = data.get("items", [])
    target = None
    for it in items:
        if it.get("queue_item_id") == item_id:
            target = it
            break
    if target is None:
        raise SurveyPolicyError(
            code="QUEUE_ITEM_NOT_FOUND",
            phase="F8",
            what_happened=f"Queue item '{item_id}' not found.",
            why_it_matters="Cannot record reviewer disposition on an unknown queue item.",
            recommended_action="Verify queue_item_id against the active judgment queue.",
        )

    category = target.get("category", "")
    clean_rationale: Any = rationale
    if close:
        if not isinstance(decision, str) or not decision.strip():
            raise SurveyPolicyError(
                code="INCOMPLETE_RATIONALE",
                phase="F8",
                what_happened=f"Cannot close queue item '{item_id}' with empty decision.",
                why_it_matters="Every closed queue item requires an explicit licensee decision.",
                recommended_action="Enter a non-empty decision before closing.",
            )
        if category in STRUCTURED_RATIONALE_CATEGORIES:
            clean_rationale = validate_d21_rationale(rationale)

    target["decision"] = decision.strip() if isinstance(decision, str) else ""
    target["rationale"] = clean_rationale
    target["status"] = "CLOSED" if close else "OPEN"
    target["reviewer_id"] = actor_id
    target["updated_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if package_hash:
        target["package_hash"] = package_hash

    _atomic_write_json(p, data)
    return target
