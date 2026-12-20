"""Optional watched-folder backlog mode (OFF by default).

Pure-Python engine module with zero UI imports (Gate G7).
Implements spec Section 13 M5 watched-folder backlog semantics:
- Off by default; enabling is an explicit operator action recorded in the log.
- Processes clean VALID jobs to completion (watermarked draft review package).
- Stops immediately on an INVALID job with ADJUSTMENT_NOT_VALID (no override,
  no skip-and-continue past a failed validity gate).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from survey_agent.errors import SurveyGateError
from survey_agent.review_package import assemble_review_package
from survey_agent.run_record import RunRecordWriter


def run_watched_folder(
    queue_dir: str | Path,
    *,
    enabled: bool = False,
    operator_id: str = "operator",
    output_root: str | Path | None = None,
) -> dict[str, Any]:
    """Scan queue_dir once in deterministic order when enabled=True."""
    if not enabled:
        return {
            "status": "DISABLED",
            "enabled": False,
            "processed": [],
            "stopped_on": None,
            "error_code": None,
            "logs": ["Watched-folder mode is disabled by default."],
        }

    qdir = Path(queue_dir)
    out_root = Path(output_root) if output_root is not None else (qdir / "_outputs")
    out_root.mkdir(parents=True, exist_ok=True)

    logs: list[str] = [
        f"{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')} WATCHER_MODE_ENABLED operator={operator_id}"
    ]
    processed: list[str] = []

    job_dirs = sorted(
        d for d in qdir.iterdir()
        if d.is_dir() and not d.name.startswith("_") and (d / "job.json").is_file()
    )

    for jdir in job_dirs:
        job = json.loads((jdir / "job.json").read_text(encoding="utf-8"))
        job_out = out_root / jdir.name
        audit_dir = job_out / "audit"
        audit_dir.mkdir(parents=True, exist_ok=True)
        run_id = job.get("run_id", f"00000000-0000-4000-8000-0000000000{len(processed) + 1:02d}")
        run_file = audit_dir / f"run_{run_id}.jsonl"

        with RunRecordWriter(run_file, run_id=run_id, operator_id=operator_id) as writer:
            writer.append(
                "RUN_START",
                {
                    "watcher_mode_enabled": True,
                    "project_id": job.get("project_id", jdir.name),
                },
            )
            writer.append("RUN_END", {"status": "COMPLETE"})

        try:
            assemble_review_package(
                job_info=job,
                artifacts=job.get("artifacts", []),
                run_record_path=run_file,
                output_dir=job_out / "pkg",
            )
            processed.append(jdir.name)
            logs.append(f"JOB_COMPLETE {jdir.name}")
        except SurveyGateError as exc:
            logs.append(f"JOB_STOPPED {jdir.name} code={exc.code}")
            return {
                "status": "STOPPED_INVALID",
                "enabled": True,
                "processed": processed,
                "stopped_on": jdir.name,
                "error_code": exc.code,
                "logs": logs,
            }

    return {
        "status": "COMPLETE",
        "enabled": True,
        "processed": processed,
        "stopped_on": None,
        "error_code": None,
        "logs": logs,
    }
