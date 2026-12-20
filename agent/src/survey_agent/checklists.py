"""Versioned standards checklist loader and T3 StandardsCheck runner.

Pure-Python engine module with zero UI imports (Gate G7).
Implements spec Sections 3.1, 3.2, 7.4 (T3), and Decision D20.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from survey_agent.errors import SurveyInputError, SurveyPolicyError

VALID_STATUSES = frozenset({"PASS", "FAIL", "NA", "NEEDS_PLS"})
REQUIRED_CHECKLIST_KEYS = (
    "checklist_id",
    "checklist_version",
    "jurisdiction",
    "standard_edition",
    "effective_date",
    "items",
)


def load_checklist(path: str | Path) -> dict[str, Any]:
    """Load and validate a versioned JSON standards checklist."""
    p = Path(path)
    data = json.loads(p.read_text(encoding="utf-8"))
    for key in REQUIRED_CHECKLIST_KEYS:
        if key not in data or data[key] in (None, ""):
            raise SurveyInputError(
        code="CHECKLIST_SCHEMA_INVALID",
        phase="F1",
        what_happened=f"Checklist missing required field: {key}",
        why_it_matters="Standards checklist validation enforces fail-closed Section 2.8 compliance.",
        recommended_action="Provide valid checklist JSON and non-empty evidence_ref values before rerunning.",
    )
    if not isinstance(data["items"], list) or not data["items"]:
        raise SurveyInputError(
        code="CHECKLIST_SCHEMA_INVALID",
        phase="F1",
        what_happened="Checklist items must be a non-empty list",
        why_it_matters="Standards checklist validation enforces fail-closed Section 2.8 compliance.",
        recommended_action="Provide valid checklist JSON and non-empty evidence_ref values before rerunning.",
    )
    if data.get("jurisdiction") == "NH" and data.get("standard_edition") == "2016_interim_baseline":
        if not data.get("interim_baseline") or "2016" not in str(data.get("baseline_label", "")):
            raise SurveyInputError(
        code="CHECKLIST_SCHEMA_INVALID",
        phase="F1",
        what_happened="NH 2016 checklist must carry interim_baseline=true and 2016 label (Decision D20)",
        why_it_matters="Standards checklist validation enforces fail-closed Section 2.8 compliance.",
        recommended_action="Provide valid checklist JSON and non-empty evidence_ref values before rerunning.",
    )
    return data


def _eval_item(item: dict[str, Any], evidence: dict[str, Any]) -> tuple[str, str, str]:
    """Evaluate a single checklist item against draft evidence.

    Returns (status, evidence_ref, note). Missing required evidence never returns PASS.
    """
    key = item["evidence_key"]
    rule = item["rule_type"]
    missing_status = item.get("missing_status", "NEEDS_PLS")
    val = evidence.get(key)
    ref = str(evidence.get(f"{key}_ref", f"draft.{key}" if key in evidence else ""))

    if rule == "min_ratio_for_class":
        if evidence.get("survey_class") != item.get("applies_to_class"):
            return "NA", f"draft.survey_class={evidence.get('survey_class')}", "Not applicable to survey class."
        if val is None:
            return missing_status, "", f"Missing required evidence: {key}"
        if float(val) >= float(item["min_denominator"]):
            return "PASS", ref, f"Ratio 1:{val} meets or exceeds 1:{item['min_denominator']}."
        return "FAIL", ref, f"Ratio 1:{val} worse than required 1:{item['min_denominator']}."

    if rule == "bool_true_except_class_f":
        if evidence.get("survey_class") == "F":
            return "NA", "draft.survey_class=F", "Farmland class exempt per Lan 503.06."
        if val is None:
            return missing_status, "", f"Missing required evidence: {key}"
        if val is True:
            return "PASS", ref, "Requirement confirmed."
        return "FAIL", ref, "Requirement not satisfied."

    if rule == "optional_table_a":
        if not evidence.get(item["flag_key"], False):
            return "NA", f"draft.{item['flag_key']}=false", "Optional Table A item not selected."
        if val in (None, "", False):
            return missing_status, "", f"Selected Table A item missing evidence: {key}"
        return "PASS", ref, "Selected Table A item documented."

    if val is None or val == "":
        return missing_status, "", f"Missing required evidence: {key}"

    if rule == "enum_required":
        if val in item["allowed_values"]:
            return "PASS", ref, f"Value '{val}' accepted."
        return "FAIL", ref, f"Value '{val}' not in {item['allowed_values']}."

    if rule == "equals":
        if val == item["expected_value"]:
            return "PASS", ref, f"Matched expected value '{item['expected_value']}'."
        return "FAIL", ref, f"Got '{val}', expected '{item['expected_value']}'."

    if rule == "bool_true":
        if val is True:
            return "PASS", ref, "Confirmed true."
        return "FAIL", ref, f"Expected true, got {val!r}."

    if rule == "non_empty_str":
        if isinstance(val, str) and val.strip():
            return "PASS", ref, "Label recorded."
        return "FAIL", ref, "Empty string not accepted."

    raise SurveyInputError(
        code="CHECKLIST_RULE_INVALID",
        phase="F1",
        what_happened=f"Unsupported checklist rule_type: {rule}",
        why_it_matters="Standards checklist validation enforces fail-closed Section 2.8 compliance.",
        recommended_action="Provide valid checklist JSON and non-empty evidence_ref values before rerunning.",
    )


def validate_t3_items(items: list[dict[str, Any]]) -> None:
    """Enforce fail-closed T3 invariant: PASS without evidence_ref is forbidden."""
    for it in items:
        status = it.get("status")
        if status not in VALID_STATUSES:
            raise SurveyPolicyError(
        code="INVALID_CHECKLIST_STATUS",
        phase="F7",
        what_happened=f"Invalid T3 status: {status}",
        why_it_matters="Standards checklist validation enforces fail-closed Section 2.8 compliance.",
        recommended_action="Provide valid checklist JSON and non-empty evidence_ref values before rerunning.",
    )
        if status == "PASS" and not str(it.get("evidence_ref", "")).strip():
            raise SurveyPolicyError(
        code="MISSING_CHECKLIST_EVIDENCE",
        phase="F7",
        what_happened=f"Checklist item {it.get('item_id')} marked PASS without evidence_ref",
        why_it_matters="Standards checklist validation enforces fail-closed Section 2.8 compliance.",
        recommended_action="Provide valid checklist JSON and non-empty evidence_ref values before rerunning.",
    )


def run_standards_check(draft_model: dict[str, Any], checklist: dict[str, Any]) -> dict[str, Any]:
    """Run T3 StandardsCheck on a draft model against a versioned checklist."""
    evidence = draft_model.get("evidence", draft_model)
    results: list[dict[str, Any]] = []
    for item in checklist["items"]:
        status, ev_ref, note = _eval_item(item, evidence)
        results.append(
            {
                "item_id": item["item_id"],
                "rule_citation": item["rule_citation"],
                "status": status,
                "evidence_ref": ev_ref,
                "note": note,
            }
        )
    validate_t3_items(results)
    return {
        "checklist_id": checklist["checklist_id"],
        "checklist_version": checklist["checklist_version"],
        "jurisdiction": checklist["jurisdiction"],
        "standard_edition": checklist["standard_edition"],
        "effective_date": checklist["effective_date"],
        "interim_baseline": bool(checklist.get("interim_baseline", False)),
        "baseline_label": checklist.get("baseline_label", ""),
        "items": results,
    }


def run_checklist_on_plat(plat_path: str | Path, checklist_path: str | Path) -> dict[str, Any]:
    """Load a plat fixture JSON and checklist JSON and return item-level T3 output."""
    plat = json.loads(Path(plat_path).read_text(encoding="utf-8"))
    checklist = load_checklist(checklist_path)
    out = run_standards_check(plat, checklist)
    out["plat_id"] = plat.get("plat_id", Path(plat_path).stem)
    return out
