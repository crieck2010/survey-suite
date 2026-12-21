"""Drafting-side Gate G6 tests: DRAFT - UNREVIEWED watermark & f8_approval.json seal gate (D25)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from drafting import (
    DEFAULT_STYLE,
    DRAFT_WATERMARK,
    SealRefused,
    compose_deliverable,
)
from drafting.cli import main as draft_main


def _write_valid_inputs(tmp_path: Path) -> tuple[str, str]:
    sadj = {
        "format": "survey-adjust-workflow/adjusted",
        "schema_version": 1,
        "generator": "survey-adjust-workflow 0.1.2",
        "source_job": {"path": "job.sfield.json", "sha256": "a" * 64},
        "weights": {"path": None, "sha256": None, "config_sha256": "b" * 64},
        "paths_run": ["traverse"],
        "points": [
            {"name": "P1", "easting": 0.0, "northing": 0.0, "elevation": None, "sigma_e": 0.01, "sigma_n": 0.01, "sigma_u": None, "source": "traverse"},
            {"name": "P2", "easting": 30.0, "northing": 0.0, "elevation": None, "sigma_e": 0.01, "sigma_n": 0.01, "sigma_u": None, "source": "traverse"},
            {"name": "P3", "easting": 30.0, "northing": 40.0, "elevation": None, "sigma_e": 0.01, "sigma_n": 0.01, "sigma_u": None, "source": "traverse"},
            {"name": "P4", "easting": 0.0, "northing": 40.0, "elevation": None, "sigma_e": 0.01, "sigma_n": 0.01, "sigma_u": None, "source": "traverse"},
        ],
        "validity": {"valid": True, "checks": [["Datum defined", True, "ok"]]},
        "report": None,
        "notes": [],
    }
    parcel = {
        "format": "survey-drafting/parcel",
        "schema_version": 1,
        "name": "Lot 1",
        "units": "ift",
        "segments": [
            {"from": "P1", "to": "P2"},
            {"from": "P2", "to": "P3"},
            {"from": "P3", "to": "P4"},
            {"from": "P4", "to": "P1"},
        ],
    }
    sadj_path = tmp_path / "job.sadj.json"
    parcel_path = tmp_path / "parcel.json"
    sadj_path.write_text(json.dumps(sadj), encoding="utf-8")
    parcel_path.write_text(json.dumps(parcel), encoding="utf-8")
    return str(sadj_path), str(parcel_path)


def _write_approval(path: Path, pdf_bytes: bytes, **overrides) -> Path:
    doc = {
        "schema_version": "1.0.0",
        "attestation_method": "local_os_user_hash_bound",
        "decision_ref": "D13",
        "reviewer_os_user": "pls_tester",
        "timestamp_utc": "2026-12-20T00:00:00Z",
        "disposition": "APPROVED",
        "reviewed_pdf_sha256": hashlib.sha256(pdf_bytes).hexdigest(),
        "run_record_head_hash": "c" * 64,
    }
    doc.update(overrides)
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def test_unapproved_draft_is_watermarked_without_seal(tmp_path):
    sadj_path, parcel_path = _write_valid_inputs(tmp_path)
    out = tmp_path / "draft.pdf"
    manifest = compose_deliverable(
        sadj_path, parcel_path, DEFAULT_STYLE, str(out), {"kind": "plat"}
    )
    data = out.read_bytes()
    assert DRAFT_WATERMARK.encode("ascii") in data
    assert b"PROFESSIONAL LAND SURVEYOR" not in data
    assert manifest["watermark"] == DRAFT_WATERMARK
    assert manifest["seal_applied"] is False
    assert manifest["status"] == DRAFT_WATERMARK
    assert manifest["units"] == "ift"


def test_require_seal_without_approval_refuses_zero_pdf_bytes(tmp_path):
    sadj_path, parcel_path = _write_valid_inputs(tmp_path)
    out = tmp_path / "sealed.pdf"
    with pytest.raises(SealRefused, match="SEAL_WITHOUT_APPROVAL"):
        compose_deliverable(
            sadj_path,
            parcel_path,
            DEFAULT_STYLE,
            str(out),
            {"kind": "plat", "require_seal": True},
        )
    assert not out.exists()


def test_valid_approval_renders_unwatermarked_sealed_plat(tmp_path):
    sadj_path, parcel_path = _write_valid_inputs(tmp_path)
    draft_pdf = tmp_path / "draft.pdf"
    compose_deliverable(
        sadj_path, parcel_path, DEFAULT_STYLE, str(draft_pdf), {"kind": "plat"}
    )
    approval_path = _write_approval(
        tmp_path / "f8_approval.json", draft_pdf.read_bytes()
    )
    final_pdf = tmp_path / "final.pdf"
    manifest = compose_deliverable(
        sadj_path,
        parcel_path,
        DEFAULT_STYLE,
        str(final_pdf),
        {
            "kind": "plat",
            "approval_path": str(approval_path),
            "reviewed_pdf_path": str(draft_pdf),
            "run_record_head_hash": "c" * 64,
        },
    )
    data = final_pdf.read_bytes()
    assert DRAFT_WATERMARK.encode("ascii") not in data
    assert b"PROFESSIONAL LAND SURVEYOR" in data
    assert manifest["seal_applied"] is True
    assert manifest["watermark"] is None
    assert manifest["status"] == "FINAL - SEALED"


def test_one_byte_post_approval_edit_refuses_seal(tmp_path):
    sadj_path, parcel_path = _write_valid_inputs(tmp_path)
    draft_pdf = tmp_path / "draft.pdf"
    compose_deliverable(
        sadj_path, parcel_path, DEFAULT_STYLE, str(draft_pdf), {"kind": "plat"}
    )
    approval_path = _write_approval(
        tmp_path / "f8_approval.json", draft_pdf.read_bytes()
    )
    # Tamper by 1 byte after approval
    draft_pdf.write_bytes(draft_pdf.read_bytes() + b" ")
    final_pdf = tmp_path / "final.pdf"
    with pytest.raises(SealRefused, match="SHA-256"):
        compose_deliverable(
            sadj_path,
            parcel_path,
            DEFAULT_STYLE,
            str(final_pdf),
            {
                "kind": "plat",
                "approval_path": str(approval_path),
                "reviewed_pdf_path": str(draft_pdf),
            },
        )
    assert not final_pdf.exists()


def test_rejected_disposition_refuses_seal(tmp_path):
    sadj_path, parcel_path = _write_valid_inputs(tmp_path)
    draft_pdf = tmp_path / "draft.pdf"
    compose_deliverable(
        sadj_path, parcel_path, DEFAULT_STYLE, str(draft_pdf), {"kind": "plat"}
    )
    approval_path = _write_approval(
        tmp_path / "f8_approval.json",
        draft_pdf.read_bytes(),
        disposition="REJECTED",
    )
    final_pdf = tmp_path / "final.pdf"
    with pytest.raises(SealRefused, match="REJECTED"):
        compose_deliverable(
            sadj_path,
            parcel_path,
            DEFAULT_STYLE,
            str(final_pdf),
            {"kind": "plat", "approval_path": str(approval_path)},
        )
    assert not final_pdf.exists()


def test_cli_json_and_require_seal_exit_3(tmp_path, capsys):
    sadj_path, parcel_path = _write_valid_inputs(tmp_path)
    out = tmp_path / "blocked.pdf"
    rc = draft_main([
        "plat",
        "--adjusted", sadj_path,
        "--parcel", parcel_path,
        "--out", str(out),
        "--require-seal",
        "--json",
    ])
    assert rc == 3
    assert not out.exists()
    payload = json.loads(capsys.readouterr().out)
    assert payload["code"] == "SEAL_WITHOUT_APPROVAL"
    assert payload["status"] == "REFUSED"
