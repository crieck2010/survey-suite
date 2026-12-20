"""F7 review package assembly, F8 D13 approval binding, and G2/G6 PDF render gates.

Pure-Python engine module with zero UI imports (Gate G7).
Implements:
- Gate G2: validity gate render path (ADJUSTMENT_NOT_VALID, 0 PDF bytes emitted).
- F7: review package assembly rejecting STALE artifacts (ARTIFACT_STALE) and broken
  run records (AUDIT_CHAIN_BROKEN).
- F8: Decision D13 Option A approval binding (local_os_user_hash_bound); Option B
  (pki_x509_digital_signature) stays a design placeholder only.
- Gate G6: DRAFT - UNREVIEWED watermark on drafts; SEAL_WITHOUT_APPROVAL on missing
  or tampered approvals.
"""

from __future__ import annotations

import getpass
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from survey_agent.errors import SurveyGateError, SurveyPolicyError
from survey_agent.run_record import verify_run_record

WATERMARK_TEXT = "DRAFT - UNREVIEWED"
VALID_DISPOSITIONS = frozenset({"APPROVED", "APPROVED_WITH_EXCEPTIONS", "REJECTED"})
APPROVAL_METHOD_OPTION_A = "local_os_user_hash_bound"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def render_minimal_pdf(lines: list[str], *, watermark: str | None = None) -> bytes:
    """Produce a deterministic PDF-1.4 document with a readable uncompressed text layer."""
    commands = ["BT", "/F1 12 Tf", "72 720 Td"]
    if watermark:
        commands.append(f"/F1 24 Tf ({_pdf_escape(watermark)}) Tj 0 -36 Td /F1 12 Tf")
    for line in lines:
        commands.append(f"({_pdf_escape(line)}) Tj 0 -16 Td")
    commands.append("ET")
    stream = "\n".join(commands).encode("latin-1", errors="replace")

    objs: list[bytes] = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n"
        ),
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        (
            f"5 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream
            + b"\nendstream\nendobj\n"
        ),
    ]

    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        (
            f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(out)


def _assert_valid_adjustment(adjustment_verdict: str) -> None:
    """Gate G2: absolute validity gate with zero override path."""
    if adjustment_verdict != "VALID":
        raise SurveyGateError(
            code="ADJUSTMENT_NOT_VALID",
            phase="F6",
            what_happened=f"Plat render blocked because adjustment verdict is '{adjustment_verdict}'.",
            why_it_matters="Hard constraint 2 forbids rendering a plat without a VALID adjustment verdict.",
            recommended_action="Resolve adjustment issues in F5 until verdict is VALID.",
        )


def _assert_no_stale_artifacts(artifacts: list[dict[str, Any]]) -> None:
    stale = [a.get("name", "<unnamed>") for a in artifacts if a.get("status") == "STALE"]
    if stale:
        raise SurveyGateError(
            code="ARTIFACT_STALE",
            phase="F7",
            what_happened=f"Stale artifact(s) blocked review/approval: {', '.join(stale)}.",
            why_it_matters="Workflow rule W4 forbids approving or packaging stale downstream artifacts.",
            recommended_action="Re-run the invalidated phase(s) before assembling F7 or approving F8.",
        )


def _assert_run_record_pass(run_record_path: Path) -> str:
    res = verify_run_record(run_record_path)
    if res.status != "PASS" or not res.head_hash:
        raise SurveyPolicyError(
            code="AUDIT_CHAIN_BROKEN",
            phase="F8",
            what_happened=(
                f"Run record verification returned status='{res.status}' "
                f"(exit_code={res.exit_code}, reason={res.reason})."
            ),
            why_it_matters="F8 approval binds to a closed, hash-verified run record.",
            recommended_action="Close the run cleanly or investigate audit chain corruption.",
        )
    return res.head_hash


def render_draft_plat_pdf(
    job_info: dict[str, Any],
    output_dir: str | Path,
    *,
    filename: str = "draft_plat.pdf",
) -> Path:
    """Render a watermarked DRAFT - UNREVIEWED plat PDF after passing Gate G2."""
    _assert_valid_adjustment(str(job_info.get("adjustment_verdict", "")))
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = out_dir / filename
    lines = [
        f"SurveySuite Draft Plat: {job_info.get('project_id', 'unknown')}",
        f"Adjustment Verdict: {job_info.get('adjustment_verdict')}",
        "Reliance Notice v1, per spec Section 0.5",
    ]
    pdf_bytes = render_minimal_pdf(lines, watermark=WATERMARK_TEXT)
    with open(pdf_path, "wb") as fh:
        fh.write(pdf_bytes)
        fh.flush()
        os.fsync(fh.fileno())
    return pdf_path


def assemble_review_package(
    *,
    job_info: dict[str, Any],
    artifacts: list[dict[str, Any]],
    run_record_path: str | Path,
    output_dir: str | Path,
) -> dict[str, Any]:
    """Assemble F7 review package (zero STALE artifacts, valid run record, G2-gated draft PDF)."""
    head_hash = _assert_run_record_pass(Path(run_record_path))
    _assert_no_stale_artifacts(artifacts)
    _assert_valid_adjustment(str(job_info.get("adjustment_verdict", "")))

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    draft_pdf = render_draft_plat_pdf(job_info, out_dir, filename="draft_plat.pdf")
    manifest = {
        "schema_version": "1.0.0",
        "project_id": job_info.get("project_id", "unknown"),
        "status": "NOT DELIVERABLE - AWAITING F8 REVIEW",
        "run_record_head_hash": head_hash,
        "draft_pdf": draft_pdf.name,
        "draft_pdf_sha256": _sha256_file(draft_pdf),
        "watermark": WATERMARK_TEXT,
        "artifacts": artifacts,
    }
    manifest_path = out_dir / "review_package_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest


def write_f8_approval(
    *,
    audit_dir: str | Path,
    reviewed_pdf_path: str | Path,
    run_record_path: str | Path,
    artifacts: list[dict[str, Any]],
    disposition: str = "APPROVED",
    reviewer_os_user: str | None = None,
) -> Path:
    """Write audit/f8_approval.json using D13 Option A (local_os_user_hash_bound)."""
    if disposition not in VALID_DISPOSITIONS:
        raise SurveyPolicyError(
            code="SEAL_WITHOUT_APPROVAL",
            phase="F8",
            what_happened=f"Invalid F8 disposition: '{disposition}'.",
            why_it_matters="Only APPROVED, APPROVED_WITH_EXCEPTIONS, or REJECTED are valid.",
            recommended_action="Select a valid F8 disposition.",
        )

    head_hash = _assert_run_record_pass(Path(run_record_path))
    _assert_no_stale_artifacts(artifacts)
    pdf_sha = _sha256_file(Path(reviewed_pdf_path))
    user = reviewer_os_user or getpass.getuser()

    approval = {
        "schema_version": "1.0.0",
        "attestation_method": APPROVAL_METHOD_OPTION_A,
        "decision_ref": "D13",
        "reviewer_os_user": user,
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "disposition": disposition,
        "reviewed_pdf_sha256": pdf_sha,
        "run_record_head_hash": head_hash,
        "option_b_pki_x509_placeholder": {
            "method": "pki_x509_digital_signature",
            "status": "DEFERRED_POST_COMMERCIALIZATION",
            "note": "Design placeholder only per Decision D13; not implemented at M4.",
        },
    }
    ad = Path(audit_dir)
    ad.mkdir(parents=True, exist_ok=True)
    approval_path = ad / "f8_approval.json"
    approval_path.write_text(json.dumps(approval, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return approval_path


def render_final_sealed_pdf(
    *,
    job_info: dict[str, Any],
    reviewed_pdf_path: str | Path,
    run_record_path: str | Path,
    approval_path: str | Path,
    output_pdf_path: str | Path,
) -> Path:
    """Gate G6: render unwatermarked final PDF with seal ONLY on valid hash-matching F8 approval."""
    _assert_valid_adjustment(str(job_info.get("adjustment_verdict", "")))

    ap = Path(approval_path)
    if not ap.is_file():
        raise SurveyPolicyError(
            code="SEAL_WITHOUT_APPROVAL",
            phase="F8",
            what_happened="Missing audit/f8_approval.json; final sealed render refused.",
            why_it_matters="Hard constraint 6 requires valid F8 approval before removing watermark.",
            recommended_action="Complete F8 licensee review and write audit/f8_approval.json.",
        )

    approval = json.loads(ap.read_text(encoding="utf-8"))
    if approval.get("attestation_method") != APPROVAL_METHOD_OPTION_A:
        raise SurveyPolicyError(
            code="SEAL_WITHOUT_APPROVAL",
            phase="F8",
            what_happened=f"Unsupported attestation_method: {approval.get('attestation_method')!r}.",
            why_it_matters="M4 accepts D13 Option A (local_os_user_hash_bound) only.",
            recommended_action="Re-issue approval using local_os_user_hash_bound.",
        )
    if approval.get("disposition") not in ("APPROVED", "APPROVED_WITH_EXCEPTIONS"):
        raise SurveyPolicyError(
            code="SEAL_WITHOUT_APPROVAL",
            phase="F8",
            what_happened=f"Disposition '{approval.get('disposition')}' does not authorize sealing.",
            why_it_matters="Rejected jobs must return to the named phase before sealing.",
            recommended_action="Resolve defects and obtain APPROVED disposition.",
        )

    current_head = _assert_run_record_pass(Path(run_record_path))
    if current_head != approval.get("run_record_head_hash"):
        raise SurveyPolicyError(
            code="SEAL_WITHOUT_APPROVAL",
            phase="F8",
            what_happened="Run record head hash does not match f8_approval.json binding.",
            why_it_matters="Any run record change invalidates prior F8 approval automatically.",
            recommended_action="Re-review and re-bind F8 approval to the current run record head.",
        )

    current_pdf_sha = _sha256_file(Path(reviewed_pdf_path))
    if current_pdf_sha != approval.get("reviewed_pdf_sha256"):
        raise SurveyPolicyError(
            code="SEAL_WITHOUT_APPROVAL",
            phase="F8",
            what_happened="Reviewed PDF SHA-256 changed after F8 approval.",
            why_it_matters="Any 1-byte post-approval edit automatically invalidates approval (Gate G6).",
            recommended_action="Re-review the modified PDF and issue a new F8 approval record.",
        )

    out_pdf = Path(output_pdf_path)
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        f"SurveySuite Final Sealed Plat: {job_info.get('project_id', 'unknown')}",
        f"Approved By: {approval.get('reviewer_os_user')} ({approval.get('timestamp_utc')})",
        f"Disposition: {approval.get('disposition')}",
        f"Attestation: {APPROVAL_METHOD_OPTION_A} (D13)",
        f"Bound Run Head: {current_head}",
        f"Bound Draft PDF SHA-256: {current_pdf_sha}",
        "SEAL APPLIED - LICENSEE REVIEW COMPLETE",
    ]
    final_bytes = render_minimal_pdf(lines, watermark=None)
    with open(out_pdf, "wb") as fh:
        fh.write(final_bytes)
        fh.flush()
        os.fsync(fh.fileno())
    return out_pdf
