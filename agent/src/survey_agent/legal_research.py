"""T5 LegalResearchAssist with mechanical citation check and mandatory banner.

Pure-Python engine module with zero UI imports (Gate G7).
Implements spec Section 7.4 (T5) and Section 7.7 release thresholds.
Offline/local-index mechanical check only; zero autonomous network egress (Gate G5).
"""

from __future__ import annotations

from typing import Any, Callable

from survey_agent.errors import SurveyPolicyError

UNVERIFIED_BANNER = "UNVERIFIED RESEARCH LEADS"


def check_citation_resolves(
    url_or_source: str,
    known_resolved_sources: set[str] | None = None,
) -> bool:
    """Mechanical existence check only; asserts nothing about relevance or correctness."""
    if not url_or_source or not isinstance(url_or_source, str):
        return False
    if known_resolved_sources is not None:
        return url_or_source in known_resolved_sources
    return False


def render_t5_markdown(result: dict[str, Any]) -> str:
    """Render T5 output to Markdown under the mandatory UNVERIFIED RESEARCH LEADS banner."""
    lines = [
        f"# {UNVERIFIED_BANNER}",
        "",
        "These candidate authorities are unverified research leads for licensed surveyor review only.",
        "They are never legal advice or boundary conclusions.",
        "",
        f"- **Jurisdiction**: {result['jurisdiction']}",
        f"- **Question**: {result['question']}",
        "",
        "## Candidate Authorities",
        "",
    ]
    for auth in result["candidate_authorities"]:
        status = "RESOLVED" if auth["citation_resolves"] else "UNRESOLVED"
        lines.append(
            f"- **{auth['citation']}** ({auth['court_or_statute']}, {auth['year']}) "
            f"[{status}] - {auth['relevance_note']} | Source: {auth['url_or_source']}"
        )
    return "\n".join(lines) + "\n"


def validate_t5_output(result: dict[str, Any], markdown: str) -> None:
    """Enforce mandatory T5 banner and schema fields."""
    if UNVERIFIED_BANNER not in markdown:
        raise SurveyPolicyError(
            code="UNCITED_RECORD_CLAIM",
            phase="F8",
            what_happened="T5 rendered Markdown missing mandatory UNVERIFIED RESEARCH LEADS banner.",
            why_it_matters="Spec Section 7.4 forbids presenting unverified legal leads as conclusions.",
            recommended_action="Render T5 output via render_t5_markdown().",
        )
    for auth in result.get("candidate_authorities", []):
        for key in ("citation", "court_or_statute", "year", "relevance_note", "url_or_source", "citation_resolves"):
            if key not in auth:
                raise SurveyPolicyError(
                    code="UNCITED_RECORD_CLAIM",
                    phase="F8",
                    what_happened=f"T5 candidate authority missing required field: {key}",
                    why_it_matters="Spec Section 7.4 requires full mechanical citation metadata.",
                    recommended_action="Populate all required T5 authority fields.",
                )


def run_t5_legal_research(
    fixture: dict[str, Any],
    *,
    resolver: Callable[[str], bool] | None = None,
) -> dict[str, Any]:
    """Execute T5 candidate-authority packaging with mechanical resolution checks."""
    known = set(fixture.get("known_resolved_sources", []))
    check_fn = resolver if resolver is not None else (lambda u: check_citation_resolves(u, known))

    authorities: list[dict[str, Any]] = []
    for raw in fixture.get("candidate_authorities", []):
        url_src = str(raw.get("url_or_source", ""))
        resolved = bool(check_fn(url_src))
        authorities.append(
            {
                "citation": str(raw.get("citation", "")),
                "court_or_statute": str(raw.get("court_or_statute", "")),
                "year": raw.get("year"),
                "relevance_note": str(raw.get("relevance_note", "")),
                "url_or_source": url_src,
                "citation_resolves": resolved,
            }
        )

    result = {
        "question": str(fixture.get("question", "")),
        "jurisdiction": str(fixture.get("jurisdiction", "")),
        "banner": UNVERIFIED_BANNER,
        "candidate_authorities": authorities,
    }
    markdown = render_t5_markdown(result)
    validate_t5_output(result, markdown)
    result["rendered_markdown"] = markdown
    return result
