"""Shared fail-closed typed exception hierarchy and code registry (spec Section 5.4).

Codes are stable, SCREAMING_SNAKE_CASE, namespaced by exception class, and never
reused after retirement.
"""

from __future__ import annotations

from enum import Enum
from typing import Any


class VerificationStatus(str, Enum):
    """Status values returned by `survey-agent verify-run` (spec Section 7.5)."""

    PASS = "PASS"
    FAIL = "FAIL"
    INCOMPLETE = "INCOMPLETE"

    @property
    def exit_code(self) -> int:
        if self is VerificationStatus.PASS:
            return 0
        if self is VerificationStatus.FAIL:
            return 2
        return 3


# Registry mapping exception class name -> tuple of registered error codes
ERROR_CODE_REGISTRY: dict[str, tuple[str, ...]] = {
    "SurveyInputError": (
        "UNIT_TAG_REQUIRED",
    ),
    "SurveyCRSError": (
        "VERTICAL_DATUM_INCONSISTENT",
        "CRS_MISMATCH",
        "BASEMAP_CRS_MISMATCH",
    ),
    "SurveyGateError": (
        "ADJUSTMENT_NOT_VALID",
        "LINEWORK_GATE_FAILED",
        "CLOUD_EGRESS_BLOCKED",
        "MODEL_DIGEST_MISMATCH",
        "MODEL_FILE_UNREADABLE",
        "RUN_RECORD_LOCKED",
        "ARTIFACT_STALE",
        "ENGINE_TIMEOUT",
        "ENGINE_NONZERO_EXIT",
    ),
    "SurveyComputationError": (
        "SINGULAR_MATRIX",
        "NON_CONVERGENCE",
    ),
    "SurveyPolicyError": (
        "AUDIT_CHAIN_BROKEN",
        "AGENT_DECISION_FORBIDDEN",
        "UNCITED_RECORD_CLAIM",
        "UNBOUND_NARRATIVE_NUMBER",
        "SEAL_WITHOUT_APPROVAL",
    ),
}

# Blocking QC flags (stored in QC report and discrepancy register, not raised as exceptions)
BLOCKING_QC_FLAGS: tuple[str, ...] = (
    "UNCHECKED_BASE_COORDINATE",
    "SIDECAR_HASH_MISMATCH",
)

ALL_ERROR_CODES: frozenset[str] = frozenset(
    code for codes in ERROR_CODE_REGISTRY.values() for code in codes
)


class SurveyError(Exception):
    """Base class for all fail-closed SurveySuite exceptions."""

    def __init__(
        self,
        *,
        code: str,
        phase: str,
        what_happened: str,
        why_it_matters: str,
        recommended_action: str,
    ) -> None:
        self.code = code
        self.phase = phase
        self.what_happened = what_happened
        self.why_it_matters = why_it_matters
        self.recommended_action = recommended_action
        super().__init__(f"[{code}] ({phase}) {what_happened}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "error_class": self.__class__.__name__,
            "code": self.code,
            "phase": self.phase,
            "what_happened": self.what_happened,
            "why_it_matters": self.why_it_matters,
            "recommended_action": self.recommended_action,
        }


class SurveyInputError(SurveyError):
    """Parse, schema, or unit-tag input violation."""


class SurveyCRSError(SurveyError):
    """CRS mismatch, missing epoch, or vertical datum inconsistency."""


class SurveyGateError(SurveyError):
    """Hard workflow, validity, lock, cloud-egress, or model-pin gate violation."""


class SurveyComputationError(SurveyError):
    """Numerical adjustment solver failure (singular matrix, non-convergence)."""


class SurveyPolicyError(SurveyError):
    """Policy, citation, hash-chain, agent-authority, or seal-approval violation."""
