"""T4 SourceDiff deterministic verification engine.

Pure-Python engine module with zero UI imports (Gate G7).
Implements spec Section 7.4 (T4) and Section 10.1 Class 1 defect detection.
Deterministic string/numeric/bearing/distance/area/legal-description match runs first;
agents never alter source values or propose boundary resolutions.
"""

from __future__ import annotations

import re
from typing import Any

CLASS_1_CATEGORIES = frozenset(
    {"numeric", "bearing", "distance", "area", "coordinate", "unit", "legal_description"}
)
_NUM_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")


def _normalize(value: str) -> str:
    return " ".join(str(value).strip().split())


def classify_severity(category: str) -> str:
    """Return CLASS_1 for stop-ship categories, CLASS_3 for non-meaning text labels."""
    if category in CLASS_1_CATEGORIES:
        return "CLASS_1"
    return "CLASS_3"


def run_source_diff(
    drafted_items: list[dict[str, Any]],
    source_map: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Compare drafted plat labels/calls deterministically against canonical source outputs.

    Each drafted item carries: {label_id, drafted_value, category}.
    Each source entry keyed by label_id carries: {value, source_ref, category (optional)}.
    """
    mismatches: list[dict[str, Any]] = []
    class_1_count = 0
    class_3_count = 0

    for item in drafted_items:
        label_id = item["label_id"]
        drafted_val = str(item["drafted_value"])
        src = source_map.get(label_id)
        if src is None:
            mismatches.append(
                {
                    "label_id": label_id,
                    "drafted_value": drafted_val,
                    "source_value": None,
                    "source_ref": "MISSING_SOURCE",
                    "severity": "CLASS_1",
                    "category": item.get("category", "numeric"),
                }
            )
            class_1_count += 1
            continue

        source_val = str(src["value"])
        category = str(src.get("category", item.get("category", "label_text")))
        source_ref = str(src.get("source_ref", ""))

        d_norm = _normalize(drafted_val)
        s_norm = _normalize(source_val)

        if d_norm == s_norm:
            continue

        # Even if category claims label_text, any numeric token mismatch escalates to CLASS_1.
        if _NUM_RE.findall(d_norm) != _NUM_RE.findall(s_norm):
            effective_category = "numeric" if category not in CLASS_1_CATEGORIES else category
        else:
            effective_category = category

        severity = classify_severity(effective_category)
        if severity == "CLASS_1":
            class_1_count += 1
        else:
            class_3_count += 1

        mismatches.append(
            {
                "label_id": label_id,
                "drafted_value": drafted_val,
                "source_value": source_val,
                "source_ref": source_ref,
                "severity": severity,
                "category": effective_category,
            }
        )

    return {
        "checked_count": len(drafted_items),
        "mismatches": mismatches,
        "class_1_count": class_1_count,
        "class_3_count": class_3_count,
    }
