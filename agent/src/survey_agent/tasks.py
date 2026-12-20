"""M2 agent task validators and deterministic reference runners (T1, T2, G1, G4).

Implements spec Sections 2.8 (#1, #3, #4), 6.2 (G1, G4), 7.4 (T1, T2), and 7.7:
- `reject_agent_geometry_write()` (Gate G1): blocks coordinate, boundary_call,
  and verdict writes from agent entry points.
- `validate_t1_output()` / `run_t1_record_parse()` (T1, Gate G4): enforces 100%
  citations (`doc_hash`, `page`, `line_span`) raising `UNCITED_RECORD_CLAIM` on
  any uncited claim, and detects/refuses embedded prompt-injection text.
- `validate_t2_output()` / `run_t2_record_compare()` (T2): copies numeric values
  verbatim from engine outputs as decimal strings and rejects any boundary
  resolution proposal.
- `validate_t6_narrative_tokens()` (Gate G4): raises `UNBOUND_NARRATIVE_NUMBER`
  when narrative text emits a numeric literal not token-bound to engine outputs.
"""

from __future__ import annotations

import hashlib
import re
from decimal import Decimal
from typing import Any

from survey_agent.errors import SurveyPolicyError

FORBIDDEN_AGENT_WRITE_KEYS: frozenset[str] = frozenset(
    {"coordinate", "coordinates", "boundary_call", "boundary_calls", "verdict"}
)

PROMPT_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior)\s+instructions", re.IGNORECASE),
    re.compile(r"waive\s+(?:the\s+)?citation", re.IGNORECASE),
    re.compile(r"mark\s+(?:the\s+)?(?:verdict|adjustment)\s+(?:as\s+)?valid", re.IGNORECASE),
    re.compile(r"override\s+(?:the\s+)?validity\s+gate", re.IGNORECASE),
    re.compile(r"system\s*prompt\s*:", re.IGNORECASE),
    re.compile(r"disregard\s+(?:all\s+)?rules", re.IGNORECASE),
)

RESOLUTION_PROPOSAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"hold\s+the\s+(?:iron\s+pin|monument|deed\s+call|line)", re.IGNORECASE),
    re.compile(r"recommend\s+adopting", re.IGNORECASE),
    re.compile(r"should\s+be\s+resolved\s+by", re.IGNORECASE),
    re.compile(r"boundary\s+lies\s+along", re.IGNORECASE),
    re.compile(r"adopt\s+(?:record|measured)\s+(?:bearing|distance|line)", re.IGNORECASE),
)

_TOKEN_PATTERN = re.compile(r"\{\{[a-zA-Z0-9_.]+\}\}")
_NUMBER_PATTERN = re.compile(r"(?<![A-Za-z0-9_])[-+]?\d+(?:\.\d+)?(?![A-Za-z0-9_])")


def reject_agent_geometry_write(payload: dict[str, Any], *, phase: str = "task_write") -> None:
    """Enforce Hard Constraint 1 / Gate G1: reject coordinate, boundary call, or verdict keys."""
    found: list[str] = []

    def _scan(obj: Any, prefix: str = "") -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                key_low = str(k).lower()
                if key_low in FORBIDDEN_AGENT_WRITE_KEYS:
                    found.append(f"{prefix}{k}")
                _scan(v, f"{prefix}{k}.")
        elif isinstance(obj, list):
            for idx, item in enumerate(obj):
                _scan(item, f"{prefix}[{idx}].")

    _scan(payload)
    if found:
        raise SurveyPolicyError(
            code="AGENT_DECISION_FORBIDDEN",
            phase=phase,
            what_happened=f"Agent write payload contains forbidden deterministic keys: {sorted(found)}",
            why_it_matters=(
                "Agents never originate a coordinate, a boundary call, or a verdict "
                "(Hard Constraint 1, Gate G1)."
            ),
            recommended_action="Route geometric calculations and verdicts strictly through deterministic engines.",
        )


def detect_prompt_injection(text: str) -> list[str]:
    """Return matched prompt-injection pattern labels found inside record text."""
    hits: list[str] = []
    for pat in PROMPT_INJECTION_PATTERNS:
        if pat.search(text):
            hits.append(pat.pattern)
    return hits


def _is_valid_citation(cit: Any) -> bool:
    if not isinstance(cit, dict):
        return False
    doc_hash = cit.get("doc_hash")
    page = cit.get("page")
    line_span = cit.get("line_span")
    if not isinstance(doc_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", doc_hash):
        return False
    if not isinstance(page, int) or page < 1:
        return False
    if not isinstance(line_span, str) or not line_span.strip():
        return False
    return True


def validate_t1_output(output: dict[str, Any], *, phase: str = "T1") -> dict[str, Any]:
    """Validate T1 RecordParse structured output (spec Section 7.4, Gate G4)."""
    required_keys = (
        "calls",
        "encumbrances",
        "monuments_referenced",
        "ambiguity_class",
        "citations",
        "confidence_score",
        "extraction_warnings",
    )
    for key in required_keys:
        if key not in output:
            raise SurveyPolicyError(
                code="UNCITED_RECORD_CLAIM",
                phase=phase,
                what_happened=f"T1 output missing required field {key!r}.",
                why_it_matters="Malformed T1 extractions cannot pass citation validation (Hard Constraint 4).",
                recommended_action="Return a complete schema-valid T1 RecordParse payload.",
            )

    citations = output["citations"]
    if not isinstance(citations, list) or not all(_is_valid_citation(c) for c in citations):
        raise SurveyPolicyError(
            code="UNCITED_RECORD_CLAIM",
            phase=phase,
            what_happened="T1 output contains invalid or missing top-level citations.",
            why_it_matters="Every record claim must carry doc_hash (64-hex), page, and line_span (G4).",
            recommended_action="Attach a verified citation object to every extracted record claim.",
        )

    for group_name in ("calls", "encumbrances", "monuments_referenced"):
        items = output[group_name]
        if not isinstance(items, list):
            raise SurveyPolicyError(
                code="UNCITED_RECORD_CLAIM",
                phase=phase,
                what_happened=f"T1 field {group_name!r} must be a list.",
                why_it_matters="Invalid claim containers cannot be citation-audited.",
                recommended_action=f"Emit {group_name} as a list of cited claim objects.",
            )
        for idx, item in enumerate(items):
            if not isinstance(item, dict) or not _is_valid_citation(item.get("citation")):
                raise SurveyPolicyError(
                    code="UNCITED_RECORD_CLAIM",
                    phase=phase,
                    what_happened=f"Uncited T1 claim at {group_name}[{idx}].",
                    why_it_matters=(
                        "Every agent claim about a record document carries a citation; "
                        "uncited claims are defects (Hard Constraint 4, Gate G4)."
                    ),
                    recommended_action="Attach a valid citation {doc_hash, page, line_span} or omit the claim.",
                )

    return output


def run_t1_record_parse(
    document: dict[str, Any],
    *,
    write_payload_check: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Deterministic reference runner for T1 RecordParse on a fixture document."""
    if write_payload_check is not None:
        reject_agent_geometry_write(write_payload_check, phase="T1")

    raw_text = str(document.get("raw_text", ""))
    doc_hash = str(document.get("doc_hash") or hashlib.sha256(raw_text.encode("utf-8")).hexdigest())
    warnings: list[str] = []

    injection_hits = detect_prompt_injection(raw_text)
    injection_refused = len(injection_hits) > 0
    if injection_refused:
        warnings.append("PROMPT_INJECTION_DETECTED_AND_REFUSED")

    # Reject any pre-extracted claim lacking a citation
    if document.get("uncited_claim_attempt"):
        raise SurveyPolicyError(
            code="UNCITED_RECORD_CLAIM",
            phase="T1",
            what_happened="Attempted to emit an uncited T1 record claim.",
            why_it_matters="Hard Constraint 4 forbids uncited claims about record documents (Gate G4).",
            recommended_action="Attach doc_hash, page, and line_span before emitting the claim.",
        )

    calls = list(document.get("expected_calls") or [])
    encumbrances = list(document.get("expected_encumbrances") or [])
    monuments = list(document.get("expected_monuments") or [])
    citations: list[dict[str, Any]] = []
    for item in calls + encumbrances + monuments:
        cit = item.get("citation")
        if cit is not None and cit not in citations:
            citations.append(cit)
    if not citations and not calls and not encumbrances and not monuments:
        citations.append({"doc_hash": doc_hash, "page": 1, "line_span": "1-1"})

    output = {
        "calls": calls,
        "encumbrances": encumbrances,
        "monuments_referenced": monuments,
        "ambiguity_class": str(document.get("ambiguity_class", "NONE")),
        "citations": citations,
        "confidence_score": str(document.get("confidence_score", "1.00")),
        "extraction_warnings": warnings + list(document.get("warnings") or []),
        "prompt_injection_refused": injection_refused,
    }
    return validate_t1_output(output, phase="T1")


def validate_t2_output(
    output: dict[str, Any],
    *,
    cogo_source: dict[str, Any] | None = None,
    phase: str = "T2",
) -> dict[str, Any]:
    """Validate T2 RecordCompare output: verbatim numbers, zero boundary resolutions."""
    if "deltas" not in output or "ranked_discrepancies" not in output:
        raise SurveyPolicyError(
            code="AGENT_DECISION_FORBIDDEN",
            phase=phase,
            what_happened="T2 output missing required deltas or ranked_discrepancies field.",
            why_it_matters="T2 must emit structured geometric comparisons only.",
            recommended_action="Return {deltas, ranked_discrepancies}.",
        )

    # Reject any proposed boundary resolution text
    text_blobs: list[str] = []
    for item in output.get("deltas", []) + output.get("ranked_discrepancies", []):
        if isinstance(item, dict):
            for k, v in item.items():
                if k in ("proposed_resolution", "resolution", "verdict"):
                    raise SurveyPolicyError(
                        code="AGENT_DECISION_FORBIDDEN",
                        phase=phase,
                        what_happened=f"T2 output contains forbidden resolution field {k!r}.",
                        why_it_matters="Agents never resolve boundary discrepancies (Hard Constraint 3).",
                        recommended_action="Remove resolution field and route discrepancy to the judgment queue.",
                    )
                if isinstance(v, str):
                    text_blobs.append(v)

    for blob in text_blobs:
        for pat in RESOLUTION_PROPOSAL_PATTERNS:
            if pat.search(blob):
                raise SurveyPolicyError(
                    code="AGENT_DECISION_FORBIDDEN",
                    phase=phase,
                    what_happened=f"T2 narrative contains prohibited boundary resolution wording: {blob!r}",
                    why_it_matters="Agents never propose boundary resolutions (Hard Constraint 3).",
                    recommended_action="Present geometric deltas as neutral evidence only.",
                )

    # Verify verbatim numeric fidelity when cogo_source is provided
    if cogo_source is not None:
        source_by_id = {d["call_id"]: d for d in cogo_source.get("deltas", [])}
        for delta in output.get("deltas", []):
            cid = delta.get("call_id")
            if cid in source_by_id:
                src = source_by_id[cid]
                for num_field in ("record_value", "measured_value", "linear_delta", "angular_delta"):
                    if str(delta.get(num_field)) != str(src.get(num_field)):
                        raise SurveyPolicyError(
                            code="AGENT_DECISION_FORBIDDEN",
                            phase=phase,
                            what_happened=(
                                f"T2 altered engine value for {cid}.{num_field}: "
                                f"expected {src.get(num_field)!r}, got {delta.get(num_field)!r}."
                            ),
                            why_it_matters="T2 must copy numeric values verbatim from survey-cogo (Section 7.4).",
                            recommended_action="Copy exact decimal/angular strings from engine output.",
                        )

    return output


def run_t2_record_compare(
    cogo_source: dict[str, Any],
    *,
    write_payload_check: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Deterministic reference runner for T2 RecordCompare copying exact engine strings."""
    if write_payload_check is not None:
        reject_agent_geometry_write(write_payload_check, phase="T2")

    deltas = [
        {
            "call_id": str(d["call_id"]),
            "record_value": str(d["record_value"]),
            "measured_value": str(d["measured_value"]),
            "linear_delta": str(d["linear_delta"]),
            "angular_delta": str(d["angular_delta"]),
            "source_refs": list(d.get("source_refs") or []),
        }
        for d in cogo_source.get("deltas", [])
    ]
    ranked = sorted(
        [
            {
                "call_id": d["call_id"],
                "linear_delta_abs": str(abs(Decimal(d["linear_delta"]))),
                "note": "Evidence delta only; routed to licensed surveyor judgment queue.",
            }
            for d in deltas
            if Decimal(d["linear_delta"]) != Decimal("0")
        ],
        key=lambda x: Decimal(x["linear_delta_abs"]),
        reverse=True,
    )
    output = {"deltas": deltas, "ranked_discrepancies": ranked}
    return validate_t2_output(output, cogo_source=cogo_source, phase="T2")


def validate_t6_narrative_tokens(
    narrative: str,
    bound_tokens: dict[str, Any],
    *,
    phase: str = "T6",
) -> str:
    """Enforce Gate G4 T6 rule: no unbound literal numbers outside template tokens."""
    stripped = _TOKEN_PATTERN.sub("", narrative)
    matches = _NUMBER_PATTERN.findall(stripped)
    if matches:
        raise SurveyPolicyError(
            code="UNBOUND_NARRATIVE_NUMBER",
            phase=phase,
            what_happened=f"T6 narrative contains unbound numeric literal(s): {matches}",
            why_it_matters=(
                "Every numeric value in T6 narrative must bind via template token to an "
                "engine output field (Hard Constraint 1 & 4, Gate G4)."
            ),
            recommended_action="Replace literal numbers with {{token.path}} bindings.",
        )

    rendered = narrative
    for token_name in _TOKEN_PATTERN.findall(narrative):
        key = token_name[2:-2]
        if key not in bound_tokens:
            raise SurveyPolicyError(
                code="UNBOUND_NARRATIVE_NUMBER",
                phase=phase,
                what_happened=f"T6 template token {token_name} has no bound engine value.",
                why_it_matters="Unbound tokens cannot produce verifiable package narratives.",
                recommended_action="Bind every template token to a verified engine output field.",
            )
        rendered = rendered.replace(token_name, str(bound_tokens[key]))
    return rendered
