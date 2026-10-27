"""Root argument parser composed from the per-group command modules."""

from __future__ import annotations

import argparse

from brain_research.cli import (
    catalog_commands,
    control_commands,
    doctor_command,
    maintenance_commands,
    report_commands,
    run_commands,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="worldquant-brain")
    subparsers = parser.add_subparsers(dest="command", required=True)
    doctor_command.register(subparsers)
    run_commands.register(subparsers)
    control_commands.register(subparsers)
    report_commands.register(subparsers)
    catalog_commands.register(subparsers)
    maintenance_commands.register(subparsers)
    return parser
