"""Command line: ``python -m ue_capture_toolset compare``. Never imports ``unreal``."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from .core.compare import run_compare
from .core.errors import CaptureError

__all__ = ["main"]


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line and return the exit code (0 pass, 1 fail, 2 usage or input error)."""
    parser = argparse.ArgumentParser(prog="python -m ue_capture_toolset")
    sub = parser.add_subparsers(dest="command", required=True)
    compare = sub.add_parser("compare", help="compare two PNG captures")
    compare.add_argument("reference", help="reference PNG")
    compare.add_argument("candidate", help="candidate PNG")
    compare.add_argument("--out", required=True, help="output folder")
    compare.add_argument("--limits", help="optional JSON file with tolerance and limits")
    args = parser.parse_args(argv)
    try:
        outcome = run_compare(args.reference, args.candidate, args.out, args.limits)
    except CaptureError as exc:
        print(f"error: {exc.code}: {exc.message[:200]}", file=sys.stderr)
        return 2
    print(outcome.summary)
    for finding in outcome.findings:
        print(f"  [{finding['severity']}] {finding['rule']}: {finding['message']}")
    return outcome.exit_code
