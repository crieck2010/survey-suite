"""CLI entry point for survey-agent (JSON to stdout only; logging to stderr)."""

from __future__ import annotations

import argparse
import json
import platform
import sys
from pathlib import Path
from typing import Sequence

from survey_agent import __version__
from survey_agent.checklists import run_checklist_on_plat
from survey_agent.control_reports import ingest_and_verify_control_reports
from survey_agent.eval_harness import run_eval
from survey_agent.run_record import verify_run_record
from survey_agent.watcher import run_watched_folder


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="survey-agent",
        description="SurveySuite Field-to-Finish orchestration and audit CLI.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    verify_p = sub.add_parser(
        "verify-run",
        help="Verify an append-only hash-chained JSONL run record file.",
    )
    verify_p.add_argument("path", type=Path, help="Path to audit/run_<run_id>.jsonl")

    sub.add_parser(
        "check-version",
        help="Emit package and CPython version metadata as JSON.",
    )

    eval_p = sub.add_parser(
        "eval",
        help="Run agent-task eval suites (M2-M5 support T1,T2,T3,T4,T5,T6).",
    )
    eval_p.add_argument("--tasks", required=True, help="Comma-separated tasks (e.g. T3,T4)")
    eval_p.add_argument(
        "--fixtures-dir",
        type=Path,
        default=None,
        help="Optional override path to fixtures directory",
    )

    cl_p = sub.add_parser(
        "checklist",
        help="Run T3 StandardsCheck against a plat fixture JSON and versioned checklist JSON.",
    )
    cl_p.add_argument("--plat", required=True, type=Path, help="Path to plat fixture JSON")
    cl_p.add_argument("--checklist", required=True, type=Path, help="Path to checklist JSON")

    watch_p = sub.add_parser(
        "watch",
        help="Optional watched-folder backlog mode (OFF by default).",
    )
    watch_p.add_argument("--queue-dir", required=True, type=Path, help="Path to queue directory")
    watch_p.add_argument("--enable", action="store_true", help="Explicitly enable watcher execution")
    watch_p.add_argument("--output-root", type=Path, default=None)

    ctrl_p = sub.add_parser(
        "ingest-control",
        help="Run D11 control report F4-F7 ingest and verification on a job folder.",
    )
    ctrl_p.add_argument("job_dir", type=Path, help="Path to job folder")
    ctrl_p.add_argument("--run-id", default="00000000-0000-4000-8000-0000000000d1")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "check-version":
        print(
            json.dumps(
                {
                    "package": "survey-agent",
                    "version": __version__,
                    "cpython_version": platform.python_version(),
                },
                sort_keys=True,
            )
        )
        return 0

    if args.command == "verify-run":
        result = verify_run_record(args.path)
        print(json.dumps(result.to_dict(), sort_keys=True))
        return result.exit_code

    if args.command == "eval":
        task_list = [t for t in args.tasks.split(",") if t.strip()]
        out = run_eval(task_list, fixtures_root=args.fixtures_dir)
        print(json.dumps(out, sort_keys=True))
        return 0 if out["status"] == "PASS" else 2

    if args.command == "checklist":
        out = run_checklist_on_plat(args.plat, args.checklist)
        print(json.dumps(out, sort_keys=True))
        return 0

    if args.command == "watch":
        out = run_watched_folder(
            args.queue_dir,
            enabled=bool(args.enable),
            output_root=args.output_root,
        )
        print(json.dumps(out, sort_keys=True))
        return 0 if out["status"] in ("DISABLED", "COMPLETE") else 2

    if args.command == "ingest-control":
        out = ingest_and_verify_control_reports(args.job_dir, run_id=args.run_id)
        print(json.dumps(out, sort_keys=True))
        return 0

    sys.stderr.write(f"Unknown command: {args.command}\n")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
