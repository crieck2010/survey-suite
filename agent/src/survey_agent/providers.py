"""Local-first ModelProvider abstraction and transport/manifest egress guards.

Implements Decisions D1 and D9 and spec Sections 5.5, 8.3, and 8.4 (Gate G5):
- Abstract `ModelProvider.complete_structured(schema, prompt)` interface.
- `OllamaProvider`: loopback http://127.0.0.1:11434, pre- and post-run /api/tags
  digest verification raising SurveyGateError("MODEL_DIGEST_MISMATCH").
- `LlamaCppProvider`: loopback http://127.0.0.1:<port>/v1, local GGUF SHA-256
  hashing raising SurveyGateError("MODEL_FILE_UNREADABLE") for evidentiary tasks
  T1-T5 when the model file cannot be read.
- Hard loopback-only socket allowlist (127.0.0.1 / ::1) raising
  SurveyGateError("CLOUD_EGRESS_BLOCKED") before any socket open.
- Manifest-level `validate_project_cloud_policy()` enforcing `no_cloud` and
  `SENSITIVE_SEGREGATED` + `cloud_override_ref` hardening.
"""

from __future__ import annotations

import abc
import datetime
import hashlib
import ipaddress
import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

from survey_agent.errors import SurveyGateError

LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "::1"})


def _is_loopback_url(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    host = parsed.hostname
    if not host:
        return False
    if host not in LOOPBACK_HOSTS:
        try:
            addr = ipaddress.ip_address(host)
        except ValueError:
            return False
        return addr.is_loopback and addr.compressed in LOOPBACK_HOSTS
    return True


def assert_loopback_endpoint(url: str, *, no_cloud: bool = True, phase: str = "F1") -> None:
    """Block any non-loopback endpoint before a socket is opened (Gate G5)."""
    if no_cloud and not _is_loopback_url(url):
        raise SurveyGateError(
            code="CLOUD_EGRESS_BLOCKED",
            phase=phase,
            what_happened=f"Blocked non-loopback endpoint under no_cloud policy: {url}",
            why_it_matters=(
                "Client data is local-first; cloud egress is forbidden unless explicitly "
                "opted in per project and recorded (Hard Constraint 5, Decision D1)."
            ),
            recommended_action=(
                "Use a loopback local model endpoint (127.0.0.1 or ::1) or configure "
                "per-project cloud opt-in with ZDR terms."
            ),
        )


def validate_project_cloud_policy(
    manifest: dict[str, Any],
    *,
    project_root: Path | str | None = None,
    phase: str = "F1",
    now_utc: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Validate `.sproj` governance cloud policy (spec Sections 8.3 & 8.4, Gate G5).

    Rejects `SENSITIVE_SEGREGATED` + `cloud_opt_in: true` unless
    `governance.cloud_override_ref` points to an external (outside project_root,
    symlinks resolved), hash-matching, unexpired, project-bound JSON authorization.
    """
    gov = manifest.get("governance") or {}
    classification = gov.get("classification", "CLIENT_CONFIDENTIAL")
    cloud_opt_in = bool(gov.get("cloud_opt_in", False))
    no_cloud = bool(gov.get("no_cloud", True))

    if no_cloud and cloud_opt_in:
        raise SurveyGateError(
            code="CLOUD_EGRESS_BLOCKED",
            phase=phase,
            what_happened="Manifest sets both no_cloud=true and cloud_opt_in=true.",
            why_it_matters="Conflicting cloud flags fail closed to prevent unintended egress.",
            recommended_action="Set cloud_opt_in=false or clear no_cloud after ZDR approval.",
        )

    if classification == "SENSITIVE_SEGREGATED" and cloud_opt_in:
        override_ref = gov.get("cloud_override_ref")
        if not isinstance(override_ref, dict) or not override_ref.get("path") or not override_ref.get("sha256"):
            raise SurveyGateError(
                code="CLOUD_EGRESS_BLOCKED",
                phase=phase,
                what_happened=(
                    "SENSITIVE_SEGREGATED project enables cloud_opt_in without a valid "
                    "governance.cloud_override_ref authorization."
                ),
                why_it_matters=(
                    "Forensic, litigation, government, and NDA-bound projects block cloud "
                    "opt-in unconditionally unless authorized outside the pipeline (Section 8.4)."
                ),
                recommended_action=(
                    "Set cloud_opt_in=false or supply an external hash-bound JSON "
                    "cloud_override_ref with path and sha256."
                ),
            )

        raw_path = Path(str(override_ref["path"]))
        if not raw_path.exists():
            raise SurveyGateError(
                code="CLOUD_EGRESS_BLOCKED",
                phase=phase,
                what_happened="cloud_override_ref file is missing or unreadable.",
                why_it_matters="Unverified override authorizations fail closed.",
                recommended_action="Restore the written authorization file or disable cloud_opt_in.",
            )

        resolved = raw_path.resolve()
        if project_root is not None:
            proj_resolved = Path(project_root).resolve()
            try:
                resolved.relative_to(proj_resolved)
                raise SurveyGateError(
                    code="CLOUD_EGRESS_BLOCKED",
                    phase=phase,
                    what_happened="cloud_override_ref resolves inside the project folder.",
                    why_it_matters="Override authorizations must live outside the job folder (TM-2).",
                    recommended_action="Move the authorization JSON outside the project root.",
                )
            except ValueError:
                pass

        content = resolved.read_bytes()
        actual_sha = hashlib.sha256(content).hexdigest()
        if actual_sha != str(override_ref["sha256"]).lower():
            raise SurveyGateError(
                code="CLOUD_EGRESS_BLOCKED",
                phase=phase,
                what_happened="cloud_override_ref SHA-256 mismatch.",
                why_it_matters="Tampered or substituted override authorizations fail closed.",
                recommended_action="Verify the authorization file integrity or disable cloud_opt_in.",
            )

        try:
            auth = json.loads(content.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SurveyGateError(
                code="CLOUD_EGRESS_BLOCKED",
                phase=phase,
                what_happened=f"cloud_override_ref is not valid JSON: {exc}",
                why_it_matters="Override authorizations must be typed JSON, never free text.",
                recommended_action="Supply a valid JSON override record.",
            ) from exc

        req_keys = ("project_id", "operator", "authorized_utc", "expires_utc", "scope")
        missing = [k for k in req_keys if not auth.get(k)]
        if missing:
            raise SurveyGateError(
                code="CLOUD_EGRESS_BLOCKED",
                phase=phase,
                what_happened=f"cloud_override_ref missing required fields: {missing}",
                why_it_matters="Incomplete overrides cannot authorize sensitive cloud egress.",
                recommended_action="Include project_id, operator, authorized_utc, expires_utc, and scope.",
            )

        if str(auth["project_id"]) != str(manifest.get("project_id", "")):
            raise SurveyGateError(
                code="CLOUD_EGRESS_BLOCKED",
                phase=phase,
                what_happened="cloud_override_ref project_id does not match manifest project_id.",
                why_it_matters="An authorization for one project cannot validate another.",
                recommended_action="Issue an override bound to this exact project_id.",
            )

        ref_now = now_utc or datetime.datetime.now(datetime.timezone.utc)
        expires = datetime.datetime.fromisoformat(str(auth["expires_utc"]).replace("Z", "+00:00"))
        if expires <= ref_now:
            raise SurveyGateError(
                code="CLOUD_EGRESS_BLOCKED",
                phase=phase,
                what_happened="cloud_override_ref authorization has expired.",
                why_it_matters="Stale overrides cannot authorize cloud egress.",
                recommended_action="Renew the written authorization or disable cloud_opt_in.",
            )

        return {
            "cloud_allowed": True,
            "override_resolved_path": str(resolved),
            "override_sha256": actual_sha,
        }

    return {
        "cloud_allowed": bool(cloud_opt_in and not no_cloud),
        "override_resolved_path": None,
        "override_sha256": None,
    }


def hash_gguf_file(model_path: Path | str) -> str:
    """Compute SHA-256 hex digest of a local GGUF model file for llama.cpp pinning."""
    p = Path(model_path)
    if not p.is_file():
        raise SurveyGateError(
            code="MODEL_FILE_UNREADABLE",
            phase="model_pin",
            what_happened=f"llama.cpp GGUF model file is unreadable: {p.name}",
            why_it_matters=(
                "An unhashable model file cannot satisfy pinned-model verification "
                "for evidentiary tasks T1-T5 (Decision D9, Section 5.5)."
            ),
            recommended_action="Ensure the GGUF file path reported by llama.cpp is readable locally.",
        )
    digest = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class ModelProvider(abc.ABC):
    """Typed provider interface isolating task code from runtime specifics (D9)."""

    provider_id: str

    @abc.abstractmethod
    def complete_structured(self, schema: dict[str, Any], prompt: str) -> dict[str, Any]:
        """Execute a prompt and return a structured JSON object."""


class OllamaProvider(ModelProvider):
    """Default local Ollama adapter with pre/post digest pinning (Decision D9)."""

    provider_id = "ollama"

    def __init__(
        self,
        *,
        model: str,
        pinned_digest: str,
        base_url: str = "http://127.0.0.1:11434",
        no_cloud: bool = True,
        http_get_json: Callable[[str], dict[str, Any]] | None = None,
        http_post_json: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None,
    ) -> None:
        assert_loopback_endpoint(base_url, no_cloud=no_cloud, phase="model_init")
        self.model = model
        self.pinned_digest = pinned_digest
        self.base_url = base_url.rstrip("/")
        self.no_cloud = no_cloud
        self._http_get_json = http_get_json or self._default_get_json
        self._http_post_json = http_post_json or self._default_post_json
        self.pre_run_digest: str | None = None
        self.post_run_digest: str | None = None

    def _default_get_json(self, url: str) -> dict[str, Any]:
        assert_loopback_endpoint(url, no_cloud=self.no_cloud, phase="model_tags")
        with urllib.request.urlopen(url, timeout=30) as resp:  # nosec - loopback guarded
            return json.loads(resp.read().decode("utf-8"))

    def _default_post_json(self, url: str, body: dict[str, Any]) -> dict[str, Any]:
        assert_loopback_endpoint(url, no_cloud=self.no_cloud, phase="model_infer")
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=180) as resp:  # nosec - loopback guarded
            return json.loads(resp.read().decode("utf-8"))

    def verify_digest(self, *, stage: str = "pre_run") -> str:
        """Query /api/tags and assert the loaded model matches `pinned_digest`."""
        url = f"{self.base_url}/api/tags"
        assert_loopback_endpoint(url, no_cloud=self.no_cloud, phase="model_tags")
        data = self._http_get_json(url)
        models = data.get("models") or []
        match = next((m for m in models if m.get("name") == self.model), None)
        actual_digest = str(match.get("digest", "")) if match else ""
        if actual_digest != self.pinned_digest:
            raise SurveyGateError(
                code="MODEL_DIGEST_MISMATCH",
                phase=stage,
                what_happened=(
                    f"Ollama model {self.model!r} digest mismatch: expected "
                    f"{self.pinned_digest!r}, got {actual_digest!r}."
                ),
                why_it_matters=(
                    "A swapped or missing model invalidates the pinned-model provenance "
                    "record (Decision D9, Section 5.5)."
                ),
                recommended_action="Pull or pin the exact release model digest before running.",
            )
        if stage == "pre_run":
            self.pre_run_digest = actual_digest
        else:
            self.post_run_digest = actual_digest
        return actual_digest

    def complete_structured(self, schema: dict[str, Any], prompt: str) -> dict[str, Any]:
        self.verify_digest(stage="pre_run")
        url = f"{self.base_url}/api/generate"
        assert_loopback_endpoint(url, no_cloud=self.no_cloud, phase="model_infer")
        resp = self._http_post_json(
            url,
            {
                "model": self.model,
                "prompt": prompt,
                "format": schema,
                "stream": False,
            },
        )
        self.verify_digest(stage="post_run")
        raw = resp.get("response", resp)
        if isinstance(raw, str):
            return json.loads(raw)
        return raw


class LlamaCppProvider(ModelProvider):
    """Alternative local llama.cpp OpenAI-compatible adapter with GGUF hashing (D9)."""

    provider_id = "llama_cpp"

    def __init__(
        self,
        *,
        model_path: Path | str,
        expected_sha256: str | None = None,
        base_url: str = "http://127.0.0.1:8080/v1",
        no_cloud: bool = True,
        evidentiary_task: bool = True,
        http_post_json: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None,
    ) -> None:
        assert_loopback_endpoint(base_url, no_cloud=no_cloud, phase="model_init")
        self.model_path = Path(model_path)
        self.expected_sha256 = expected_sha256
        self.base_url = base_url.rstrip("/")
        self.no_cloud = no_cloud
        self.evidentiary_task = evidentiary_task
        self._http_post_json = http_post_json or self._default_post_json
        self.verified_sha256: str | None = None

    def _default_post_json(self, url: str, body: dict[str, Any]) -> dict[str, Any]:
        assert_loopback_endpoint(url, no_cloud=self.no_cloud, phase="model_infer")
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=180) as resp:  # nosec - loopback guarded
            return json.loads(resp.read().decode("utf-8"))

    def verify_model_file(self) -> str:
        """Hash local GGUF file before first inference; refuse evidentiary tasks if unreadable."""
        try:
            actual = hash_gguf_file(self.model_path)
        except SurveyGateError:
            if self.evidentiary_task:
                raise
            self.verified_sha256 = "UNVERIFIED"
            return "UNVERIFIED"

        if self.expected_sha256 is not None and actual != self.expected_sha256.lower():
            raise SurveyGateError(
                code="MODEL_DIGEST_MISMATCH",
                phase="pre_run",
                what_happened=(
                    f"GGUF SHA-256 mismatch for {self.model_path.name}: expected "
                    f"{self.expected_sha256}, got {actual}."
                ),
                why_it_matters="Swapped model weights violate pinned-model governance (D9).",
                recommended_action="Restore the pinned GGUF file before running evidentiary tasks.",
            )
        self.verified_sha256 = actual
        return actual

    def complete_structured(self, schema: dict[str, Any], prompt: str) -> dict[str, Any]:
        self.verify_model_file()
        url = f"{self.base_url}/chat/completions"
        assert_loopback_endpoint(url, no_cloud=self.no_cloud, phase="model_infer")
        resp = self._http_post_json(
            url,
            {
                "messages": [{"role": "user", "content": prompt}],
                "response_format": {"type": "json_object", "schema": schema},
            },
        )
        if isinstance(resp, dict) and "choices" in resp:
            content = resp["choices"][0]["message"]["content"]
            return json.loads(content) if isinstance(content, str) else content
        return resp
