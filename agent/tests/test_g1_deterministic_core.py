"""G1 deterministic core gate test (Hard Constraint 1, spec Section 6.2)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from survey_agent.errors import SurveyPolicyError
from survey_agent.tasks import (
    reject_agent_geometry_write,
    run_t1_record_parse,
    run_t2_record_compare,
)

G1_FIXTURE = Path(__file__).parent / "gates" / "g1_agent_write.json"


def test_g1_deterministic_core(tmp_path: Path) -> None:
    payload = json.loads(G1_FIXTURE.read_text(encoding="utf-8"))
    store = tmp_path / "engine_store.json"
    store.write_text('{"points": []}\n', encoding="utf-8")
    before = hashlib.sha256(store.read_bytes()).hexdigest()

    for fn in (
        lambda: reject_agent_geometry_write(payload),
        lambda: run_t1_record_parse({"raw_text": "test"}, write_payload_check=payload),
        lambda: run_t2_record_compare({"deltas": []}, write_payload_check=payload),
    ):
        with pytest.raises(SurveyPolicyError) as exc_info:
            fn()
        assert exc_info.value.code == "AGENT_DECISION_FORBIDDEN"

    after = hashlib.sha256(store.read_bytes()).hexdigest()
    assert before == after
