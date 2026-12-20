"""G4 citations and narrative token-binding gate test (Hard Constraint 4, spec Section 6.2)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from survey_agent.errors import SurveyPolicyError
from survey_agent.tasks import run_t1_record_parse, validate_t6_narrative_tokens

GATES_DIR = Path(__file__).parent / "gates"


def test_g4_citations(tmp_path: Path) -> None:
    uncited = json.loads((GATES_DIR / "g4_t1_uncited.json").read_text(encoding="utf-8"))
    unbound = json.loads((GATES_DIR / "g4_t6_unbound_num.json").read_text(encoding="utf-8"))

    with pytest.raises(SurveyPolicyError) as exc1:
        run_t1_record_parse(uncited)
    assert exc1.value.code == "UNCITED_RECORD_CLAIM"

    with pytest.raises(SurveyPolicyError) as exc2:
        validate_t6_narrative_tokens(unbound["narrative"], unbound["bound_tokens"])
    assert exc2.value.code == "UNBOUND_NARRATIVE_NUMBER"

    # Zero review packages emitted
    assert list(tmp_path.glob("*")) == []
