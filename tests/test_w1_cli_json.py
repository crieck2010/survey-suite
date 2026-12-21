"""W1 prerequisite tests: D24 --json CLIs, cogo CLI, jobio version, D28 installer/build, D29 parcel_template."""

from __future__ import annotations

import json
import math
from pathlib import Path

import adjustflow
from adjustflow import jobio
from cogo.cli import main as cogo_main
from crs.cli import main as crs_main
from drafting.cli import main as draft_main
from field.cli import main as field_main
from linework.cli import main as linework_main
from suite import runners


REPO_ROOT = Path(__file__).resolve().parents[1]


def test_cogo_cli_inverse_forward_area_json(tmp_path, capsys):
    rc = cogo_main(["inverse", "--e1", "0", "--n1", "0", "--e2", "3", "--n2", "4", "--json"])
    assert rc == 0
    inv = json.loads(capsys.readouterr().out)
    assert inv["engine"] == "cogo"
    assert math.isclose(inv["distance"], 5.0)

    rc = cogo_main(["forward", "--e1", "0", "--n1", "0", "--azimuth", "90", "--distance", "10", "--json"])
    assert rc == 0
    fwd = json.loads(capsys.readouterr().out)
    assert math.isclose(fwd["easting"], 10.0, abs_tol=1e-9)
    assert math.isclose(fwd["northing"], 0.0, abs_tol=1e-9)

    pts_file = tmp_path / "pts.json"
    pts_file.write_text(
        json.dumps([
            {"name": "A", "easting": 0, "northing": 0},
            {"name": "B", "easting": 10, "northing": 0},
            {"name": "C", "easting": 10, "northing": 5},
            {"name": "D", "easting": 0, "northing": 5},
        ]),
        encoding="utf-8",
    )
    rc = cogo_main(["area", "--points", str(pts_file), "--json"])
    assert rc == 0
    area = json.loads(capsys.readouterr().out)
    assert math.isclose(area["area"], 50.0)
    assert math.isclose(area["perimeter"], 30.0)


def test_crs_cli_json_preserves_human_default(capsys):
    rc = crs_main(["info", "6539", "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert data["engine"] == "crs"
    assert data["epsg"] == 6539

    rc = crs_main(["info", "6539"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "6539" in out
    assert not out.lstrip().startswith("{")


def test_field_cli_has_json_flag_on_subcommands():
    from field.cli import build_parser
    parser = build_parser()
    args = parser.parse_args(["inspect", "dummy.sfield.json", "--json"])
    assert args.json is True


def test_linework_cli_has_json_flag(capsys):
    rc = linework_main(["keys-template", "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert isinstance(data, dict)


def test_drafting_cli_style_template_json(capsys):
    rc = draft_main(["style-template", "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert isinstance(data, dict)


def test_adjustflow_jobio_reads_package_version(tmp_path):
    vers = jobio.package_versions()
    assert vers["survey-adjust-workflow"] == adjustflow.__version__
    job = tmp_path / "j.sfield.json"
    job.write_text("{}", encoding="utf-8")
    out = tmp_path / "j.sadj.json"
    doc = jobio.write_sadj(
        str(out),
        job_path=str(job),
        weights_path=None,
        weights_cfg={},
        paths_run=[],
        points=[],
        validity={"valid": False, "checks": []},
        report_path="r.md",
    )
    assert doc["generator"] == f"survey-adjust-workflow {adjustflow.__version__}"
    assert doc["package_versions"]["survey-adjust-workflow"] == adjustflow.__version__
    src = Path(jobio.__file__).read_text(encoding="utf-8")
    assert "survey-adjust-workflow 0.1.0" not in src


def test_d28_installer_and_build_exe():
    iss = (REPO_ROOT / "installer.iss").read_text(encoding="utf-8")
    assert r"DefaultDirName={localappdata}\Programs\{#AppName}" in iss
    assert "DefaultDirName={pf}" not in iss

    bat = (REPO_ROOT / "build_exe.bat").read_text(encoding="utf-8")
    assert 'pip install -e ".[desktop]"' in bat
    assert "requirements.txt" not in bat


def test_d29_runners_parcel_template_default_ift():
    parcel = runners.parcel_template(["101", "102", "103"])
    assert parcel["units"] == "ift"
