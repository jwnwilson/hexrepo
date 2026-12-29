"""Prints one value from .env.host, read the same way deploy reads it."""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from dotenv import dotenv_values


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir", type=Path)
    parser.add_argument("name")
    args = parser.parse_args(argv)
    values = dotenv_values(args.project_dir / ".env.host", interpolate=False)
    value = values.get(args.name)
    if not value:
        print(f"Fill in {args.name} in .env.host", file=sys.stderr)
        return 1
    print(value)
    return 0


if __name__ == "__main__":
    sys.exit(main())
