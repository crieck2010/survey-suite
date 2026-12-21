"""W1 prerequisite tests for agent: D26 error codes, D27 loopback IP literals, D29 legacy unit adapter."""

from __future__ import annotations

import pytest

from survey_agent import (
    ALL_ERROR_CODES,
    ERROR_CODE_REGISTRY,
    SurveyInputError,
    adapt_legacy_unit,
    assert_loopback_endpoint,
    validate_linear_unit,
)
from survey_agent.providers import LOOPBACK_HOSTS


def test_d26_new_error_codes_registered():
    for code in ("CRS_MISMATCH", "BASEMAP_CRS_MISMATCH"):
        assert code in ERROR_CODE_REGISTRY["SurveyCRSError"]
        assert code in ALL_ERROR_CODES
    for code in ("ENGINE_TIMEOUT", "ENGINE_NONZERO_EXIT"):
        assert code in ERROR_CODE_REGISTRY["SurveyGateError"]
        assert code in ALL_ERROR_CODES


def test_d27_loopback_hosts_restricted_to_ip_literals():
    assert LOOPBACK_HOSTS == frozenset({"127.0.0.1", "::1"})
    assert_loopback_endpoint("http://127.0.0.1:11434/api/tags", no_cloud=True)
    assert_loopback_endpoint("http://[::1]:11434/api/tags", no_cloud=True)
    with pytest.raises(Exception, match="CLOUD_EGRESS_BLOCKED"):
        assert_loopback_endpoint("http://localhost:11434/api/tags", no_cloud=True)


def test_d29_legacy_adapter_and_bare_ft_rejection():
    assert adapt_legacy_unit("ftUS") == "sft"
    assert adapt_legacy_unit("ift") == "ift"
    assert adapt_legacy_unit("sft") == "sft"
    assert adapt_legacy_unit("m") == "m"

    with pytest.raises(SurveyInputError, match="UNIT_TAG_REQUIRED"):
        adapt_legacy_unit("ft")
    with pytest.raises(SurveyInputError, match="UNIT_TAG_REQUIRED"):
        validate_linear_unit("ft")
    with pytest.raises(SurveyInputError, match="UNIT_TAG_REQUIRED"):
        validate_linear_unit("ftUS")
