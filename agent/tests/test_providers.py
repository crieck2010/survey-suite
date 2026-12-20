"""Unit tests for D9 local ModelProvider adapters and cloud_override_ref hardening."""

from __future__ import annotations

import datetime
import hashlib
import json
from pathlib import Path

import pytest

from survey_agent.errors import SurveyGateError
from survey_agent.providers import (
    LlamaCppProvider,
    OllamaProvider,
    validate_project_cloud_policy,
)


def test_ollama_digest_pinning_pass_and_mismatch() -> None:
    expected = "sha256:" + "a" * 64
    provider = OllamaProvider(
        model="qwen2.5:7b",
        pinned_digest=expected,
        http_get_json=lambda _url: {"models": [{"name": "qwen2.5:7b", "digest": expected}]},
        http_post_json=lambda _url, _body: {"response": '{"ok": true}'},
    )
    out = provider.complete_structured({"type": "object"}, "test")
    assert out == {"ok": True}
    assert provider.pre_run_digest == expected
    assert provider.post_run_digest == expected

    bad = OllamaProvider(
        model="qwen2.5:7b",
        pinned_digest=expected,
        http_get_json=lambda _url: {"models": [{"name": "qwen2.5:7b", "digest": "sha256:" + "b" * 64}]},
    )
    with pytest.raises(SurveyGateError) as exc_info:
        bad.verify_digest()
    assert exc_info.value.code == "MODEL_DIGEST_MISMATCH"


def test_llamacpp_gguf_hashing_and_unreadable_refusal(tmp_path: Path) -> None:
    gguf = tmp_path / "model.gguf"
    gguf.write_bytes(b"fake-gguf-weights")
    sha = hashlib.sha256(b"fake-gguf-weights").hexdigest()

    ok_prov = LlamaCppProvider(
        model_path=gguf,
        expected_sha256=sha,
        http_post_json=lambda _url, _body: {"choices": [{"message": {"content": '{"ok": true}'}}]},
    )
    assert ok_prov.complete_structured({"type": "object"}, "test") == {"ok": True}
    assert ok_prov.verified_sha256 == sha

    missing_prov = LlamaCppProvider(model_path=tmp_path / "missing.gguf", evidentiary_task=True)
    with pytest.raises(SurveyGateError) as exc_info:
        missing_prov.verify_model_file()
    assert exc_info.value.code == "MODEL_FILE_UNREADABLE"


def test_cloud_override_ref_external_valid_and_inside_rejected(tmp_path: Path) -> None:
    proj_dir = tmp_path / "project"
    proj_dir.mkdir()
    ext_auth = tmp_path / "external_override.json"
    future = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    auth_doc = {
        "project_id": "00000000-0000-4000-8000-000000000055",
        "operator": "pls-1",
        "authorized_utc": "2026-12-20T00:00:00Z",
        "expires_utc": future,
        "scope": "T1",
    }
    ext_bytes = json.dumps(auth_doc).encode("utf-8")
    ext_auth.write_bytes(ext_bytes)
    ext_sha = hashlib.sha256(ext_bytes).hexdigest()

    manifest = {
        "project_id": auth_doc["project_id"],
        "governance": {
            "classification": "SENSITIVE_SEGREGATED",
            "cloud_opt_in": True,
            "no_cloud": False,
            "cloud_override_ref": {"path": str(ext_auth), "sha256": ext_sha},
        },
    }
    res = validate_project_cloud_policy(manifest, project_root=proj_dir)
    assert res["cloud_allowed"] is True

    # Moving override inside project folder must fail closed
    inside_auth = proj_dir / "override.json"
    inside_auth.write_bytes(ext_bytes)
    manifest["governance"]["cloud_override_ref"]["path"] = str(inside_auth)
    with pytest.raises(SurveyGateError) as exc_info:
        validate_project_cloud_policy(manifest, project_root=proj_dir)
    assert exc_info.value.code == "CLOUD_EGRESS_BLOCKED"
