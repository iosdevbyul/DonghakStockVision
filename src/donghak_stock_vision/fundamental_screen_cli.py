"""Offline JSON entry point for the independent fundamental screen."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .signals.fundamental_screen import screen


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        payload: object = json.loads(args.input.read_text(encoding="utf-8"))
        result = screen(payload)
    except (OSError, ValueError) as exc:
        print(f"Fundamental screen input rejected: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
