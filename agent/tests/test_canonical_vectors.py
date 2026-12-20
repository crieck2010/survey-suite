"""D14 golden canonicalization vector tests (Release Gate 7)."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from survey_agent.run_record import canonicalize_line, compute_line_hash

VECTORS_PATH = Path(__file__).parent / "golden" / "run_record_canonical_vectors.json"


def test_canonical_vectors() -> None:
    data = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))
    vectors = data["vectors"]
    assert len(vectors) >= 12

    for vec in vectors:
        if vec["expect"] == "valid":
            canonical_bytes = canonicalize_line(vec["input"])
            assert canonical_bytes.decode("utf-8") == vec["expected_canonical_utf8"], vec["id"]
            assert compute_line_hash(vec["input"]) == vec["expected_sha256"], vec["id"]
        elif vec["expect"] == "reject":
            bad = math.nan if vec["bad_value"] == "NaN" else math.inf
            line_obj = {
                "seq": 0,
                "prev_hash": "0" * 64,
                "event_type": "RUN_START",
                "run_id": "11111111-1111-4111-8111-111111111111",
                "schema_version": "1.0.0",
                "timestamp_utc": "2026-12-20T12:00:00Z",
                "operator_id": "op-synthetic",
                "payload": {"bad": bad},
            }
            with pytest.raises(ValueError):
                canonicalize_line(line_obj)
        else:
            pytest.fail(f"Unknown vector expectation: {vec['expect']}")
