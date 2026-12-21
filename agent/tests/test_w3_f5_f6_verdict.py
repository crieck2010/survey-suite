"""W3 golden acceptance suite: F5-F6 wiring, 3-way verdict, G2/G6 gates, D24 strict JSON."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from drafting.sadj import DraftRefused, SadjDoc, check_validity  # noqa: E402
from suite.project import SurveyProject, migrate_sproj_v1_to_v2  # noqa: E402
from survey_agent.engine_runner import run_f1_to_f6_pipeline  # noqa: E402
from survey_agent.errors import SurveyGateError, VerificationStatus  # noqa: E402
from survey_agent.run_record import verify_run_record  # noqa: E402

# Redundant 2-occupation RTK CSV (4 corners x 2 occupations = 8 occ / 4 pts -> VALID)
REDUNDANT_RTK_CSV = (
    "Name,Easting,Northing,Elevation,Description,Longitude,Latitude,"
    "Ellipsoidal height,Easting RMS,Northing RMS,Elevation RMS,"
    "Lateral RMS,Antenna height,Solution status,Averaging start,"
    "Averaging end,Samples,PDOP,Base easting,Base northing,"
    "Base elevation,Base longitude,Base latitude,Base ellipsoidal height,"
    "Baseline,CS name\n"
    "C1,1000.000,1000.000,10.000,IPF,-70.92650000,43.13390000,10.000,0.010,0.010,0.015,0.014,2.000,FIX,2026-06-01 12:00:00,2026-06-01 12:00:30,30,1.6,900.000,900.000,15.000,-70.92000000,43.13000000,15.000,720.0,NAD83(2011) / New Hampshire (ftUS)\n"
    "C1,1000.005,1000.003,10.002,IPF,-70.92650000,43.13390000,10.002,0.010,0.010,0.015,0.014,2.000,FIX,2026-06-02 12:10:00,2026-06-02 12:10:30,30,1.6,900.000,900.000,15.000,-70.92000000,43.13000000,15.000,720.0,NAD83(2011) / New Hampshire (ftUS)\n"
    "C2,1100.000,1000.000,10.000,IPF,-70.92610000,43.13390000,10.000,0.010,0.010,0.015,0.014,2.000,FIX,2026-06-01 12:01:00,2026-06-01 12:01:30,30,1.6,900.000,900.000,15.000,-70.92000000,43.13000000,15.000,720.0,NAD83(2011) / New Hampshire (ftUS)\n"
    "C2,1099.997,1000.004,9.999,IPF,-70.92610000,43.13390000,9.999,0.010,0.010,0.015,0.014,2.000,FIX,2026-06-02 12:11:00,2026-06-02 12:11:30,30,1.6,900.000,900.000,15.000,-70.92000000,43.13000000,15.000,720.0,NAD83(2011) / New Hampshire (ftUS)\n"
    "C3,1100.000,1100.000,10.000,IPF,-70.92610000,43.13420000,10.000,0.010,0.010,0.015,0.014,2.000,FIX,2026-06-01 12:02:00,2026-06-01 12:02:30,30,1.6,900.000,900.000,15.000,-70.92000000,43.13000000,15.000,720.0,NAD83(2011) / New Hampshire (ftUS)\n"
    "C3,1100.002,1099.996,10.001,IPF,-70.92610000,43.13420000,10.001,0.010,0.010,0.015,0.014,2.000,FIX,2026-06-02 12:12:00,2026-06-02 12:12:30,30,1.6,900.000,900.000,15.000,-70.92000000,43.13000000,15.000,720.0,NAD83(2011) / New Hampshire (ftUS)\n"
    "C4,1000.000,1100.000,10.000,IPF,-70.92650000,43.13420000,10.000,0.010,0.010,0.015,0.014,2.000,FIX,2026-06-01 12:03:00,2026-06-01 12:03:30,30,1.6,900.000,900.000,15.000,-70.92000000,43.13000000,15.000,720.0,NAD83(2011) / New Hampshire (ftUS)\n"
    "C4,999.998,1100.001,10.000,IPF,-70.92650000,43.13420000,10.000,0.010,0.010,0.015,0.014,2.000,FIX,2026-06-02 12:13:00,2026-06-02 12:13:30,30,1.6,900.000,900.000,15.000,-70.92000000,43.13000000,15.000,720.0,NAD83(2011) / New Hampshire (ftUS)\n"
)

# Single-occupation RTK CSV (no redundancy -> INDETERMINATE)
SINGLE_OCC_RTK_CSV = (
    "Name,Easting,Northing,Elevation,Description,Longitude,Latitude,"
    "Ellipsoidal height,Easting RMS,Northing RMS,Elevation RMS,"
    "Lateral RMS,Antenna height,Solution status,Averaging start,"
    "Averaging end,Samples,PDOP,Base easting,Base northing,"
    "Base elevation,Base longitude,Base latitude,Base ellipsoidal height,"
    "Baseline,CS name\n"
    "C1,1000.000,1000.000,10.000,IPF,-70.92650000,43.13390000,10.000,0.010,0.010,0.015,0.014,2.000,FIX,2026-06-01 12:00:00,2026-06-01 12:00:30,30,1.6,900.000,900.000,15.000,-70.92000000,43.13000000,15.000,720.0,NAD83(2011) / New Hampshire (ftUS)\n"
)

SYNTHETIC_PARCEL = {
    "format": "survey-drafting/parcel",
    "schema_version": 1,
    "name": "Lot 1 Synthetic Parcel",
    "units": "sft",
    "segments": [
        {"type": "line", "from": "C1", "to": "C2"},
        {"type": "line", "from": "C2", "to": "C3"},
        {"type": "line", "from": "C3", "to": "C4"},
        {"type": "line", "from": "C4", "to": "C1"},
    ],
}


def _make_v2_project(tmp_path: Path, name: str = "demo_w3") -> Path:
    proj = SurveyProject.new(name=name, directory=str(tmp_path), crs="EPSG:6525")
    v1_path = Path(proj.save())
    v2_path = tmp_path / f"{name}_v2.sproj"
    migrate_sproj_v1_to_v2(
        v1_path,
        v2_path,
        project_id="22222222-3333-4444-8555-666666666666",
        jurisdiction="NH",
        epsg_or_wkt2="EPSG:6525",
        frame="NAD83(2011)",
        epoch=2010.0,
        linear_unit="sft",
    )
    return v2_path


def test_w3_clean_synthetic_f1_to_f6_end_to_end(tmp_path: Path):
    v2_path = _make_v2_project(tmp_path, "m1_clean_job")
    raw_csv = tmp_path / "redundant.csv"
    raw_csv.write_text(REDUNDANT_RTK_CSV, encoding="utf-8")
    parcel_path = tmp_path / "parcel.json"
    parcel_path.write_text(json.dumps(SYNTHETIC_PARCEL, indent=2), encoding="utf-8")

    result = run_f1_to_f6_pipeline(
        v2_path,
        raw_csv_path=raw_csv,
        parcel_path=parcel_path,
        cogo_inverse=(1000.0, 1000.0, 1100.0, 1000.0),
        run_id="00000000-0000-4000-8000-00000000f1f6",
    )
    assert result["status"] == "PASS"
    assert result["verdict"] == "VALID"
    assert result["stages_completed"] == ["F1", "F2", "F4", "F5", "F6"]
    plat_pdf = tmp_path / "deliverables" / "draft_plat.pdf"
    assert plat_pdf.is_file() and plat_pdf.stat().st_size > 0
    assert result["deliverables"][0]["watermarked_draft"] is True
    assert result["deliverables"][0]["seal_rendered"] is False
    # Drafting manifest confirms watermarked draft / seal absent (G6)
    draft_out = result["engine_outputs"]["drafting"]
    assert draft_out.get("status") == "DRAFT - UNREVIEWED"

    verify = verify_run_record(Path(result["audit_path"]))
    assert verify.status is VerificationStatus.PASS
    assert verify.exit_code == 0


def test_w3_planted_invalid_adjustment_emits_zero_plats(tmp_path: Path):
    v2_path = _make_v2_project(tmp_path, "m1_invalid_adjustment")
    raw_csv = tmp_path / "redundant.csv"
    raw_csv.write_text(REDUNDANT_RTK_CSV, encoding="utf-8")
    parcel_path = tmp_path / "parcel.json"
    parcel_path.write_text(json.dumps(SYNTHETIC_PARCEL, indent=2), encoding="utf-8")

    # Stub adjustflow returning exit 1 + valid JSON with verdict=INVALID
    stub = tmp_path / "stub_invalid_af.py"
    stub.write_text(
        "import json, sys\n"
        "payload = {\n"
        "  'engine': 'adjustflow', 'valid': False, 'verdict': 'INVALID',\n"
        "  'validity': {'valid': False, 'verdict': 'INVALID', 'checks': [\n"
        "    ['Datum defined', True, 'ok'],\n"
        "    ['Sufficient redundancy', True, 'ok'],\n"
        "    ['Stochastic model validated', False, 'chi-square FAIL'],\n"
        "    ['No unresolved blunders', False, '1 blunder unresolved'],\n"
        "  ]}\n"
        "}\n"
        "print(json.dumps(payload))\n"
        "sys.exit(1)\n",
        encoding="utf-8",
    )

    rid = "00000000-0000-4000-8000-00000000bad5"
    with pytest.raises(SurveyGateError) as exc_info:
        run_f1_to_f6_pipeline(
            v2_path,
            raw_csv_path=raw_csv,
            parcel_path=parcel_path,
            run_id=rid,
            adjustflow_argv_override=[sys.executable, str(stub)],
        )
    assert exc_info.value.code == "ADJUSTMENT_NOT_VALID"
    pdfs = list((tmp_path / "deliverables").rglob("*.pdf"))
    assert pdfs == []

    audit_path = tmp_path / "audit" / f"run_{rid}.jsonl"
    assert verify_run_record(audit_path).status is VerificationStatus.PASS
    lines = [json.loads(ln) for ln in audit_path.read_text(encoding="utf-8").splitlines()]
    assert lines[-1]["event_type"] == "ERROR_STOP"


def test_w3_indeterminate_verdict_emits_zero_plats_and_routes_to_queue(tmp_path: Path):
    v2_path = _make_v2_project(tmp_path, "m1_indeterminate_job")
    raw_csv = tmp_path / "single_occ.csv"
    raw_csv.write_text(SINGLE_OCC_RTK_CSV, encoding="utf-8")
    parcel_path = tmp_path / "parcel.json"
    parcel_path.write_text(json.dumps(SYNTHETIC_PARCEL, indent=2), encoding="utf-8")

    rid = "00000000-0000-4000-8000-000000001d37"
    with pytest.raises(SurveyGateError) as exc_info:
        run_f1_to_f6_pipeline(
            v2_path,
            raw_csv_path=raw_csv,
            parcel_path=parcel_path,
            run_id=rid,
        )
    assert exc_info.value.code == "ADJUSTMENT_NOT_VALID"
    assert list((tmp_path / "deliverables").rglob("*.pdf")) == []

    q_path = tmp_path / "processed" / "judgment_queue.json"
    assert q_path.is_file()
    q_data = json.loads(q_path.read_text(encoding="utf-8"))
    assert len(q_data["items"]) == 1
    item = q_data["items"][0]
    assert item["status"] == "OPEN"
    assert item["category"] == "ADJUSTMENT_FLAG"
    assert item["decision"] == ""
    assert item["rationale"] == {}

    audit_path = tmp_path / "audit" / f"run_{rid}.jsonl"
    assert verify_run_record(audit_path).status is VerificationStatus.PASS


def test_w3_non_json_stdout_on_f5_remains_hard_failure(tmp_path: Path):
    v2_path = _make_v2_project(tmp_path, "f5_bad_json")
    raw_csv = tmp_path / "redundant.csv"
    raw_csv.write_text(REDUNDANT_RTK_CSV, encoding="utf-8")
    stub = tmp_path / "stub_not_json.py"
    stub.write_text("print('NOT JSON FROM ADJUSTFLOW')\n", encoding="utf-8")

    with pytest.raises(SurveyGateError) as exc_info:
        run_f1_to_f6_pipeline(
            v2_path,
            raw_csv_path=raw_csv,
            run_id="00000000-0000-4000-8000-00000000badd",
            adjustflow_argv_override=[sys.executable, str(stub)],
        )
    assert exc_info.value.code == "ENGINE_NONZERO_EXIT"
    assert list((tmp_path / "deliverables").rglob("*.pdf")) == []


def test_w3_drafting_sadj_refuses_non_valid_verdict_even_if_valid_true():
    for bad_verdict in ("INVALID", "INDETERMINATE"):
        doc = SadjDoc(
            path="forged.sadj.json",
            generator="test",
            source_job={},
            weights={},
            paths_run=["rtk"],
            points=[],
            validity={"valid": True, "verdict": bad_verdict, "checks": []},
            report=None,
        )
        with pytest.raises(DraftRefused):
            check_validity(doc)


def test_w3_g6_seal_gate_refuses_without_approval(tmp_path: Path):
    v2_path = _make_v2_project(tmp_path, "g6_seal_check")
    raw_csv = tmp_path / "redundant.csv"
    raw_csv.write_text(REDUNDANT_RTK_CSV, encoding="utf-8")
    parcel_path = tmp_path / "parcel.json"
    parcel_path.write_text(json.dumps(SYNTHETIC_PARCEL, indent=2), encoding="utf-8")

    run_f1_to_f6_pipeline(
        v2_path,
        raw_csv_path=raw_csv,
        parcel_path=parcel_path,
        run_id="00000000-0000-4000-8000-000000006600",
    )
    sadj_path = tmp_path / "processed" / "g6_seal_check_v2.sadj.json"
    sealed_out = tmp_path / "sealed_plat.pdf"
    proc = subprocess.run(
        [
            sys.executable, "-m", "drafting", "plat",
            "--adjusted", str(sadj_path),
            "--parcel", str(parcel_path),
            "--out", str(sealed_out),
            "--require-seal",
            "--json",
        ],
        env={"PYTHONPATH": str(SRC_DIR)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 3
    payload = json.loads(proc.stdout)
    assert payload["status"] == "REFUSED"
    assert payload["code"] == "SEAL_WITHOUT_APPROVAL"
    assert not sealed_out.exists()
