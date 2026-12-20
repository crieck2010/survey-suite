"""G5 local-first / no-cloud egress gate test (Hard Constraint 5, spec Section 6.2)."""

from __future__ import annotations

import json
import socket
from pathlib import Path

import pytest

from survey_agent.errors import SurveyGateError
from survey_agent.providers import assert_loopback_endpoint, validate_project_cloud_policy

GATES_DIR = Path(__file__).parent / "gates"


def test_g5_local_first(monkeypatch: pytest.MonkeyPatch) -> None:
    socket_opens = 0

    def _spy_create_connection(*args: object, **kwargs: object) -> object:
        nonlocal socket_opens
        socket_opens += 1
        raise AssertionError("Socket open attempted under G5!")

    monkeypatch.setattr(socket, "create_connection", _spy_create_connection)

    # 1. no_cloud project refuses non-loopback endpoint
    no_cloud_manifest = json.loads((GATES_DIR / "g5_no_cloud.sproj").read_text(encoding="utf-8"))
    res_nc = validate_project_cloud_policy(no_cloud_manifest)
    assert res_nc["cloud_allowed"] is False
    with pytest.raises(SurveyGateError) as exc1:
        assert_loopback_endpoint("https://api.example.com/v1", no_cloud=True)
    assert exc1.value.code == "CLOUD_EGRESS_BLOCKED"

    # 2. SENSITIVE_SEGREGATED with cloud_opt_in=true and null cloud_override_ref fails at F1
    seg_manifest = json.loads((GATES_DIR / "g5_segregated_opt_in.sproj").read_text(encoding="utf-8"))
    with pytest.raises(SurveyGateError) as exc2:
        validate_project_cloud_policy(seg_manifest)
    assert exc2.value.code == "CLOUD_EGRESS_BLOCKED"

    # 3. Non-loopback URL fixture blocked before socket open
    nl_fixture = json.loads((GATES_DIR / "g5_non_loopback_url.json").read_text(encoding="utf-8"))
    with pytest.raises(SurveyGateError) as exc3:
        assert_loopback_endpoint(nl_fixture["endpoint"], no_cloud=nl_fixture["no_cloud"])
    assert exc3.value.code == "CLOUD_EGRESS_BLOCKED"

    assert socket_opens == 0
