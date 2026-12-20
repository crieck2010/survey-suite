"""Unit tests for typed errors (Section 5.4) and linear units (Decision D5)."""

from __future__ import annotations

from fractions import Fraction

import pytest

from survey_agent.errors import (
    ALL_ERROR_CODES,
    BLOCKING_QC_FLAGS,
    ERROR_CODE_REGISTRY,
    SurveyGateError,
    SurveyInputError,
    SurveyPolicyError,
    VerificationStatus,
)
from survey_agent.hooks import check_license_stub, check_update_stub
from survey_agent.units import convert_linear, validate_linear_unit


def test_error_registry_and_attributes() -> None:
    assert "UNIT_TAG_REQUIRED" in ALL_ERROR_CODES
    assert "AUDIT_CHAIN_BROKEN" in ALL_ERROR_CODES
    assert "RUN_RECORD_LOCKED" in ALL_ERROR_CODES
    assert "ADJUSTMENT_NOT_VALID" in ALL_ERROR_CODES
    assert "UNCHECKED_BASE_COORDINATE" in BLOCKING_QC_FLAGS
    assert "SIDECAR_HASH_MISMATCH" in BLOCKING_QC_FLAGS

    err = SurveyGateError(
        code="ADJUSTMENT_NOT_VALID",
        phase="F5",
        what_happened="Adjustment verdict is INVALID.",
        why_it_matters="Drafting cannot proceed without a VALID adjustment.",
        recommended_action="Resolve adjustment blunders and re-run F5.",
    )
    d = err.to_dict()
    assert d["code"] == "ADJUSTMENT_NOT_VALID"
    assert d["phase"] == "F5"
    assert d["error_class"] == "SurveyGateError"
    assert set(ERROR_CODE_REGISTRY.keys()) == {
        "SurveyInputError",
        "SurveyCRSError",
        "SurveyGateError",
        "SurveyComputationError",
        "SurveyPolicyError",
    }


def test_verification_status_exit_codes() -> None:
    assert VerificationStatus.PASS.exit_code == 0
    assert VerificationStatus.FAIL.exit_code == 2
    assert VerificationStatus.INCOMPLETE.exit_code == 3


@pytest.mark.parametrize("bad_unit", ["ft", "FT", "feet", "", "  ", "yd", None])
def test_reject_ambiguous_or_bare_foot_unit(bad_unit: object) -> None:
    with pytest.raises(SurveyInputError) as exc_info:
        validate_linear_unit(bad_unit)  # type: ignore[arg-type]
    assert exc_info.value.code == "UNIT_TAG_REQUIRED"


def test_exact_linear_conversions() -> None:
    # 1 ift == 0.3048 m exact
    assert convert_linear("1", "ift", "m") == Fraction(3048, 10000)
    assert convert_linear("1000", "ift", "m", decimal_places=4) == "304.8000"
    # 1 sft == 1200/3937 m exact
    assert convert_linear("1", "sft", "m") == Fraction(1200, 3937)
    # 1,000,000 sft -> ift differs by ~2 ppm (+2.000004 ift)
    converted = convert_linear("1000000", "sft", "ift", decimal_places=3)
    assert converted == "1000002.000"
    # Float input is rejected to avoid binary rounding drift
    with pytest.raises(SurveyInputError) as exc_info:
        convert_linear(1.5, "ift", "m")  # type: ignore[arg-type]
    assert exc_info.value.code == "UNIT_TAG_REQUIRED"


def test_offline_hooks_make_no_network_calls() -> None:
    lic = check_license_stub()
    upd = check_update_stub()
    assert lic["network_called"] is False
    assert upd["network_called"] is False
    assert upd["update_available"] is False
