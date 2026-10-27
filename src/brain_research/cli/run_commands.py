"""CLI commands: run commands."""

from __future__ import annotations

import argparse
import json
import logging

from brain_research.adapters.live_probe import LiveContractProbe
from brain_research.application.service import AutonomousRunService
from brain_research.application.worker import AutonomousWorker
from brain_research.config import load_settings

logger = logging.getLogger(__name__)


def _run(args: argparse.Namespace) -> int:
    service = AutonomousRunService(load_settings())
    try:
        if args.loop:
            results = service.run_loop(
                source_uris=args.sources or None,
                run_id=args.run_id,
                max_iterations=args.max_iterations,
                topic=getattr(args, "topic", None),
            )
            print(
                json.dumps(
                    {
                        "run_id": results[-1].run_id if results else args.run_id,
                        "iterations": [
                            {
                                "iteration_id": result.iteration_id,
                                "status": result.status.value,
                                "current_node": result.current_node,
                            }
                            for result in results
                        ],
                    },
                    sort_keys=True,
                ),
                flush=True,
            )
        else:
            result = service.run_once(
                source_uris=args.sources or None,
                run_id=args.run_id,
                topic=getattr(args, "topic", None),
            )
            print(
                json.dumps(
                    {
                        "run_id": result.run_id,
                        "status": result.status.value,
                        "current_node": result.current_node,
                    },
                    sort_keys=True,
                ),
                flush=True,
            )
    finally:
        service.close()
    return 0


def _research_lab(args: argparse.Namespace) -> int:
    from brain_research.application.research_lab import ResearchLab

    settings = load_settings()
    lab = ResearchLab(
        settings,
        generate_expressions=not args.no_expressions,
    )
    try:
        report = lab.run(
            topic=args.topic,
            turns=args.turns,
            run_id=args.run_id,
            source_uris=args.sources or None,
            start_index=args.start_index,
            report_path=args.report,
        )
        print(json.dumps(report.model_dump(mode="json"), indent=2, sort_keys=True))
        return (
            0
            if report.independent and len(report.turns) == report.requested_turns
            else 2
        )
    except Exception as exc:
        print(json.dumps({"error": str(exc), "status": "FAILED"}, indent=2))
        return 1
    finally:
        lab.close()


def _worker(args: argparse.Namespace) -> int:
    service = AutonomousRunService(load_settings())
    try:
        results = AutonomousWorker(service).run_forever(
            source_uris=args.sources or None,
            max_cycles=args.max_cycles,
        )
        print(
            json.dumps(
                {
                    "iterations": [
                        {
                            "run_id": result.run_id,
                            "iteration_id": result.iteration_id,
                            "status": result.status.value,
                            "current_node": result.current_node,
                        }
                        for result in results
                    ]
                },
                sort_keys=True,
            )
        )
    finally:
        service.close()
    return 0


def _probe(args: argparse.Namespace) -> int:
    settings = load_settings()
    probe = LiveContractProbe(settings)
    summary = probe.run_all_probes(live=args.live)
    print(json.dumps(summary.model_dump(mode="json"), indent=2, sort_keys=True))
    return 0 if summary.overall_status == "PASS" else 1


def register(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Attach this module's commands to the root parser."""
    run = subparsers.add_parser("run")
    run.add_argument("--run-id", default=None)
    run.add_argument("--source", action="append", dest="sources", default=[])
    run.add_argument("--loop", action="store_true")
    run.add_argument("--max-iterations", type=int, default=None)
    run.add_argument(
        "--topic",
        dest="topic",
        default=None,
        help="optional research topic or hypothesis seed in free-form English (ADR-218)",
    )
    run.set_defaults(handler=_run)
    lab = subparsers.add_parser(
        "research-lab",
        help="run opportunity-led independent research turns",
    )
    lab.add_argument("--topic", default="cross-sectional equity alpha discovery")
    lab.add_argument("--turns", type=int, default=5)
    lab.add_argument("--run-id", default=None)
    lab.add_argument("--source", action="append", dest="sources", default=[])
    lab.add_argument(
        "--start-index",
        type=int,
        default=0,
        help="rotate the first discovery lane for independent reruns",
    )
    lab.add_argument(
        "--no-expressions",
        action="store_true",
        help="stop after thesis and catalog feasibility; useful for cheap smoke tests",
    )
    lab.add_argument("--report", default=None, help="optional evidence report path")
    lab.set_defaults(handler=_research_lab)
    worker = subparsers.add_parser("worker")
    worker.add_argument("--source", action="append", dest="sources", default=[])
    worker.add_argument(
        "--max-cycles",
        type=int,
        default=None,
        help="worker cycles for pilot/smoke tests; omit for continuous mode",
    )
    worker.set_defaults(handler=_worker)
    probe = subparsers.add_parser("probe")
    probe.add_argument(
        "--live",
        action="store_true",
        help="execute live contract probes against external endpoints",
    )
    probe.set_defaults(handler=_probe)
