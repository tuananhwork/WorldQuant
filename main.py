"""Local CLI for bounded autonomous research runs and emergency controls."""

from __future__ import annotations

from brain_research.cli.logging_setup import configure_cli_logging
from brain_research.cli.parser import build_parser


def main() -> int:
    configure_cli_logging()
    arguments = build_parser().parse_args()
    return int(arguments.handler(arguments))


if __name__ == "__main__":
    raise SystemExit(main())
