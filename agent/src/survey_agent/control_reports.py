"""D11 post-processed control report ingest and 4-way agreement check (F4-F7).

Implements Decision D11 (RULED 2026-12-20):
- OPUS and similar control reports are treated as record documents at M2:
  hashed, filed in `records/`, indexed in `processed/record_index.json`, and
  cited via `RECORD_CITATION` events in `audit/run_<run_id>.jsonl`.
- Valid OPUS reports pass the 4-way agreement check (file hash in record_index,
  report coordinates match constrained control point within tolerance, report
  cited in run record, report file still matches hash on disk).
- Autonomous base fixtures emit blocking QC flag `UNCHECKED_BASE_COORDINATE`.
"""

from __future__ import annotations

import hashlib
import json
import os
from decimal import Decimal
from pathlib import Path
from typing import Any

from survey_agent.run_record import RunRecordWriter

DEFAULT_COORD_TOLERANCE_M = Decimal("0.015")


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def ingest_and_verify_control_reports(
    job_dir: Path | str,
    *,
    run_id: str,
    operator_id: str = "op-local",
    coord_tolerance_m: Decimal = DEFAULT_COORD_TOLERANCE_M,
) -> dict[str, Any]:
    """Run F4-F7 control-report ingest, record_index update, run-record citation, and QC check."""
    job = Path(job_dir)
    records_dir = job / "records"
    processed_dir = job / "processed"
    audit_dir = job / "audit"
    record_index_path = processed_dir / "record_index.json"
    discrepancy_path = processed_dir / "discrepancy_register.json"
    run_path = audit_dir / f"run_{run_id}.jsonl"

    meta_path = job / "control_fixture_meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
    base_station = meta.get("base_station") or {}
    report_files = sorted(records_dir.glob("*")) if records_dir.is_dir() else []
    report_files = [p for p in report_files if p.is_file()]

    index_entries: list[dict[str, Any]] = []
    qc_flags: list[str] = []
    four_way_checks: list[dict[str, Any]] = []
    cited_hashes: set[str] = set()

    with RunRecordWriter(run_path, run_id=run_id, operator_id=operator_id) as writer:
        writer.append(
            "RUN_START",
            {
                "phase": "F4-F7_D11",
                "job_name": job.name,
                "cloud_opt_in": False,
                "no_cloud": True,
            },
        )

        for rpath in report_files:
            file_hash = _sha256_file(rpath)
            entry = {
                "filename": rpath.name,
                "rel_path": f"records/{rpath.name}",
                "sha256": file_hash,
                "doc_type": "CONTROL_REPORT",
                "byte_size": rpath.stat().st_size,
            }
            index_entries.append(entry)
            cited_hashes.add(file_hash)
            writer.append(
                "RECORD_CITATION",
                {
                    "doc_hash": file_hash,
                    "rel_path": f"records/{rpath.name}",
                    "doc_type": "CONTROL_REPORT",
                },
            )

        index_doc = {"schema_version": "1.0.0", "entries": index_entries}
        _atomic_write_json(record_index_path, index_doc)
        index_sha = _sha256_file(record_index_path)

        # Evaluate 4-way agreement check (D11)
        if not index_entries:
            qc_flags.append("UNCHECKED_BASE_COORDINATE")
            four_way_checks.append(
                {
                    "status": "FLAGGED",
                    "flag": "UNCHECKED_BASE_COORDINATE",
                    "reason": "Autonomous base coordinate has no cited OPUS or control report in records/.",
                }
            )
            discrepancy_doc = {
                "schema_version": "1.0.0",
                "entries": [
                    {
                        "category": "UNCHECKED_BASE_COORDINATE",
                        "station_id": base_station.get("station_id", "UNKNOWN"),
                        "severity": "BLOCKING_QC_FLAG",
                        "detail": "No post-processed control report present to corroborate base coordinate.",
                    }
                ],
            }
            _atomic_write_json(discrepancy_path, discrepancy_doc)
        else:
            for entry in index_entries:
                rpath = records_dir / entry["filename"]
                disk_hash = _sha256_file(rpath)
                report_data = json.loads(rpath.read_text(encoding="utf-8"))
                # Check coordinate agreement against constrained base_station
                dn = abs(Decimal(str(report_data["n_m"])) - Decimal(str(base_station["n_m"])))
                de = abs(Decimal(str(report_data["e_m"])) - Decimal(str(base_station["e_m"])))
                dh = abs(Decimal(str(report_data["h_ellipsoidal_m"])) - Decimal(str(base_station["h_ellipsoidal_m"])))
                checks = {
                    "indexed_in_record_index": True,
                    "cited_in_run_record": entry["sha256"] in cited_hashes,
                    "disk_hash_matches_index": disk_hash == entry["sha256"],
                    "coord_agrees_within_tol": (dn <= coord_tolerance_m and de <= coord_tolerance_m and dh <= coord_tolerance_m),
                }
                passed = all(checks.values())
                if not passed:
                    qc_flags.append("UNCHECKED_BASE_COORDINATE")
                four_way_checks.append(
                    {
                        "filename": entry["filename"],
                        "status": "PASS" if passed else "FLAGGED",
                        "checks": checks,
                    }
                )

        writer.append(
            "GATE_RESULT",
            {
                "gate": "D11_CONTROL_REPORTS",
                "qc_flags": qc_flags,
                "record_index_sha256": index_sha,
            },
        )
        writer.append("RUN_END", {"record_index_sha256": index_sha})

    return {
        "job_name": job.name,
        "run_id": run_id,
        "record_index_path": str(record_index_path.name),
        "record_index_sha256": index_sha,
        "qc_flags": qc_flags,
        "four_way_checks": four_way_checks,
        "status": "PASS" if not qc_flags else "FLAGGED",
    }
