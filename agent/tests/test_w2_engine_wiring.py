"""W2 engine wiring tests: F1-F4 subprocess run loop, D24 strict JSON, D26 codes, .sproj v2."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from suite.project import (  # noqa: E402
    SurveyProject,
    migrate_sproj_v1_to_v2,
    validate_sproj_v2,
)
from survey_agent.cli import main as agent_cli_main  # noqa: E402
from survey_agent.engine_runner import (  # noqa: E402
    copy_then_verify_ingest,
    run_engine_subprocess,
    run_f1_to_f4_pipeline,
    sha256_file,
)
from survey_agent.errors import (  # noqa: E402
    SurveyCRSError,
    SurveyGateError,
    VerificationStatus,
)
from survey_agent.run_record import verify_run_record  # noqa: E402

SYNTHETIC_OPUS_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "reports" / "opus_static_full.txt"

SYNTHETIC_EMLID_CSV = (
    "Name,Easting,Northing,Elevation,Description,Longitude,Latitude,"
    "Ellipsoidal height,Easting RMS,Northing RMS,Elevation RMS,"
    "Lateral RMS,Antenna height,Solution status,Averaging start,"
    "Averaging end,Samples,PDOP,Base easting,Base northing,"
    "Base elevation,Base longitude,Base latitude,Base ellipsoidal height,"
    "Baseline,CS name\n"
    "PT1,300000.000,60000.000,10.000,CP,-70.92650000,43.13390000,"
    "10.000,0.010,0.010,0.020,0.014,2.000,FIX,2026-06-01 12:00:00,"
    "2026-06-01 12:00:30,30,1.6,,,,-70.92000000,43.13000000,15.000,720.0,"
    "NAD83(2011) / New Hampshire (ftUS)\n"
)


def _make_v2_project(tmp_path: Path, epsg: str = "EPSG:6525", linear_unit: str = "sft") -> Path:
    proj = SurveyProject.new(name="demo_w2", directory=str(tmp_path), crs=epsg)
    v1_path = Path(proj.save())
    v2_path = tmp_path / "demo_w2_v2.sproj"
    migrate_sproj_v1_to_v2(
        v1_path,
        v2_path,
        project_id="11111111-2222-4333-8444-555555555555",
        jurisdiction="NH",
        epsg_or_wkt2=epsg,
        frame="NAD83(2011)",
        epoch=2010.0,
        linear_unit=linear_unit,
    )
    return v2_path


def test_sproj_v1_to_v2_migration_refuses_inplace_and_preserves_v1(tmp_path: Path):
    proj = SurveyProject.new(name="job1", directory=str(tmp_path), crs="EPSG:6525")
    v1_path = Path(proj.save())
    v1_before = v1_path.read_text(encoding="utf-8")

    with pytest.raises(ValueError, match="in-place"):
        migrate_sproj_v1_to_v2(
            v1_path,
            v1_path,
            project_id="aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee",
            jurisdiction="NH",
            epsg_or_wkt2="EPSG:6525",
            frame="NAD83(2011)",
            epoch=2010.0,
            linear_unit="sft",
        )
    assert v1_path.read_text(encoding="utf-8") == v1_before

    v2_path = tmp_path / "job1_v2.sproj"
    migrate_sproj_v1_to_v2(
        v1_path,
        v2_path,
        project_id="aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee",
        jurisdiction="NH",
        epsg_or_wkt2="EPSG:6525",
        frame="NAD83(2011)",
        epoch=2010.0,
        linear_unit="sft",
    )
    assert v1_path.read_text(encoding="utf-8") == v1_before
    v2_data = json.loads(v2_path.read_text(encoding="utf-8"))
    validate_sproj_v2(v2_data)
    assert v2_data["schema_version"] == 2
    assert v2_data["vertical_datum"]["suppress_orthometric_outputs"] is True

    # Reject bare 'ft' unit tag (D5/D29)
    with pytest.raises(ValueError, match="UNIT_TAG_REQUIRED"):
        migrate_sproj_v1_to_v2(
            v1_path,
            tmp_path / "job1_bad_unit.sproj",
            project_id="aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee",
            jurisdiction="NH",
            epsg_or_wkt2="EPSG:6525",
            frame="NAD83(2011)",
            epoch=2010.0,
            linear_unit="ft",
        )


def test_copy_then_verify_ingest_leaves_no_part_residue(tmp_path: Path):
    src = tmp_path / "input.csv"
    src.write_text(SYNTHETIC_EMLID_CSV, encoding="utf-8")
    dest_dir = tmp_path / "raw"

    res = copy_then_verify_ingest(src, dest_dir)
    assert res.dest_path.is_file()
    assert res.sha256 == sha256_file(src)
    assert res.byte_size == src.stat().st_size
    assert not list(dest_dir.glob("*.part"))


def test_clean_synthetic_f1_to_f4_pipeline_end_to_end(tmp_path: Path):
    v2_path = _make_v2_project(tmp_path, epsg="EPSG:6525", linear_unit="sft")
    raw_csv = tmp_path / "synthetic_emlid.csv"
    raw_csv.write_text(SYNTHETIC_EMLID_CSV, encoding="utf-8")

    result = run_f1_to_f4_pipeline(
        v2_path,
        raw_csv_path=raw_csv,
        opus_report_path=SYNTHETIC_OPUS_FIXTURE,
        cogo_inverse=(0.0, 0.0, 3.0, 4.0),
        run_id="00000000-0000-4000-8000-00000000f1f4",
    )
    assert result["status"] == "PASS"
    assert result["stages_completed"] == ["F1", "F2", "F4"]
    assert result["engine_outputs"]["cogo_inverse"]["distance"] == pytest.approx(5.0)
    assert (tmp_path / "raw" / "synthetic_emlid.csv").is_file()
    assert (tmp_path / "processed" / ".sfield.json").is_file()
    assert (tmp_path / "records" / SYNTHETIC_OPUS_FIXTURE.name).is_file()
    assert result["engine_outputs"]["opus_parse"] is not None

    verify = verify_run_record(Path(result["audit_path"]))
    assert verify.status is VerificationStatus.PASS
    assert verify.exit_code == 0


def test_non_json_stdout_under_json_is_hard_failure(tmp_path: Path):
    stub = tmp_path / "bad_json_engine.py"
    stub.write_text("print('NOT JSON OUTPUT')\n", encoding="utf-8")

    with pytest.raises(SurveyGateError) as exc_info:
        run_engine_subprocess(
            [sys.executable, str(stub), "--json"],
            phase="F4",
            engine_name="stub_bad_json",
            expect_json=True,
            cleanup_dirs=(tmp_path,),
        )
    assert exc_info.value.code == "ENGINE_NONZERO_EXIT"


def test_subprocess_timeout_cleans_part_tmp_and_records_error_stop(tmp_path: Path):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir(parents=True)
    leftover_part = raw_dir / "partial.csv.part"
    leftover_part.write_bytes(b"half")
    leftover_tmp = raw_dir / "partial.json.tmp"
    leftover_tmp.write_bytes(b"half")

    sleeper = tmp_path / "slow_engine.py"
    sleeper.write_text("import time; time.sleep(10)\n", encoding="utf-8")

    with pytest.raises(SurveyGateError) as exc_info:
        run_engine_subprocess(
            [sys.executable, str(sleeper)],
            phase="F4",
            engine_name="slow_engine",
            timeout_seconds=0.3,
            expect_json=True,
            cleanup_dirs=(raw_dir,),
        )
    assert exc_info.value.code == "ENGINE_TIMEOUT"
    assert not leftover_part.exists()
    assert not leftover_tmp.exists()


def test_crs_mismatch_raises_crs_mismatch_and_stops_run(tmp_path: Path, capsys):
    # Project claims EPSG:6525 (NH ftUS) while CSV declares projected NY LI (EPSG:6539)
    v2_path = _make_v2_project(tmp_path, epsg="EPSG:6525", linear_unit="sft")
    mismatched_csv = tmp_path / "mismatched.csv"
    mismatched_csv.write_text(
        SYNTHETIC_EMLID_CSV.replace(
            "NAD83(2011) / New Hampshire (ftUS)",
            "NAD83(2011) / New York Long Island (ftUS)",
        ),
        encoding="utf-8",
    )
    rid = "00000000-0000-4000-8000-00000000c250"
    rc = agent_cli_main(
        [
            "run",
            str(v2_path),
            "--raw-csv",
            str(mismatched_csv),
            "--run-id",
            rid,
        ]
    )
    assert rc == 2
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "FAIL"
    assert out["code"] in ("CRS_MISMATCH", "ENGINE_NONZERO_EXIT")

    audit_path = tmp_path / "audit" / f"run_{rid}.jsonl"
    verify = verify_run_record(audit_path)
    assert verify.status is VerificationStatus.PASS
    lines = [json.loads(ln) for ln in audit_path.read_text(encoding="utf-8").splitlines()]
    assert lines[-1]["event_type"] == "ERROR_STOP"


def test_opus_submit_is_hard_blocked():
    with pytest.raises(SurveyGateError) as exc_info:
        run_engine_subprocess(
            [sys.executable, "-m", "survey_opus.cli", "submit", "dummy.obs"],
            phase="F4",
            engine_name="survey_opus",
            expect_json=True,
        )
    assert exc_info.value.code == "CLOUD_EGRESS_BLOCKED"


def test_direct_crs_mismatch_signal_maps_to_crs_mismatch(tmp_path: Path):
    stub = tmp_path / "crs_fail.py"
    stub.write_text(
        "import sys; sys.stderr.write('CRS mismatch: EPSG:6539 != EPSG:6525\\n'); sys.exit(2)\n",
        encoding="utf-8",
    )
    with pytest.raises(SurveyCRSError) as exc_info:
        run_engine_subprocess(
            [sys.executable, str(stub), "--json"],
            phase="F4",
            engine_name="crs_stub",
            expect_json=True,
        )
    assert exc_info.value.code == "CRS_MISMATCH"
