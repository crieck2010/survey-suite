"""Gate G6 tests: DRAFT - UNREVIEWED watermark and SEAL_WITHOUT_APPROVAL."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from survey_agent.errors import SurveyPolicyError
from survey_agent.review_package import (
    APPROVAL_METHOD_OPTION_A,
    WATERMARK_TEXT,
    assemble_review_package,
    render_final_sealed_pdf,
    write_f8_approval,
)
from survey_agent.run_record import RunRecordWriter

ROOT = Path(__file__).resolve().parent.parent


def _make_closed_run(audit_dir: Path, run_id: str = "00000000-0000-4000-8000-0000000000f8") -> Path:
    audit_dir.mkdir(parents=True, exist_ok=True)
    run_file = audit_dir / f"run_{run_id}.jsonl"
    with RunRecordWriter(run_file, run_id=run_id, operator_id="pls_user") as writer:
        writer.append("RUN_START", {"sproj_sha256": "0" * 64})
        writer.append("RUN_END", {"status": "COMPLETE"})
    return run_file


def test_g6_watermark_seal_full_lifecycle(tmp_path: Path) -> None:
    job = json.loads((ROOT / "tests" / "golden" / "m4_review_pkg" / "clean_job.json").read_text(encoding="utf-8"))
    audit_dir = tmp_path / "audit"
    pkg_dir = tmp_path / "pkg"
    run_file = _make_closed_run(audit_dir)

    assemble_review_package(
        job_info=job,
        artifacts=job["artifacts"],
        run_record_path=run_file,
        output_dir=pkg_dir,
    )
    draft_pdf = pkg_dir / "draft_plat.pdf"
    assert WATERMARK_TEXT.encode("latin-1") in draft_pdf.read_bytes()

    # Unapproved seal fails.
    with pytest.raises(SurveyPolicyError) as exc1:
        render_final_sealed_pdf(
            job_info=job,
            reviewed_pdf_path=draft_pdf,
            run_record_path=run_file,
            approval_path=audit_dir / "f8_approval.json",
            output_pdf_path=tmp_path / "final.pdf",
        )
    assert exc1.value.code == "SEAL_WITHOUT_APPROVAL"

    # Write D13 Option A approval.
    approval_path = write_f8_approval(
        audit_dir=audit_dir,
        reviewed_pdf_path=draft_pdf,
        run_record_path=run_file,
        artifacts=job["artifacts"],
        disposition="APPROVED",
        reviewer_os_user="pls_local",
    )
    ap_data = json.loads(approval_path.read_text(encoding="utf-8"))
    assert ap_data["attestation_method"] == APPROVAL_METHOD_OPTION_A
    assert ap_data["option_b_pki_x509_placeholder"]["status"] == "DEFERRED_POST_COMMERCIALIZATION"

    # Clean seal renders without DRAFT - UNREVIEWED watermark.
    final_pdf = render_final_sealed_pdf(
        job_info=job,
        reviewed_pdf_path=draft_pdf,
        run_record_path=run_file,
        approval_path=approval_path,
        output_pdf_path=tmp_path / "final.pdf",
    )
    assert WATERMARK_TEXT.encode("latin-1") not in final_pdf.read_bytes()

    # 1-byte post-approval edit raises SEAL_WITHOUT_APPROVAL.
    tampered = tmp_path / "draft_tampered.pdf"
    raw = bytearray(draft_pdf.read_bytes())
    raw[-1] = ord(" ") if raw[-1] != ord(" ") else ord("\n")
    tampered.write_bytes(bytes(raw))

    with pytest.raises(SurveyPolicyError) as exc2:
        render_final_sealed_pdf(
            job_info=job,
            reviewed_pdf_path=tampered,
            run_record_path=run_file,
            approval_path=approval_path,
            output_pdf_path=tmp_path / "final_bad.pdf",
        )
    assert exc2.value.code == "SEAL_WITHOUT_APPROVAL"
