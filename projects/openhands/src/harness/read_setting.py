"""Prints one value from a settings file, read the same way deploy reads it."""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from dotenv import dotenv_values

from harness.settings import DEFAULT_ENV_FILE


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir", type=Path)
    parser.add_argument("name")
    parser.add_argument("--env-file", default=DEFAULT_ENV_FILE)
    args = parser.parse_args(argv)
    values = dotenv_values(args.project_dir / args.env_file, interpolate=False)
    value = values.get(args.name)
    if not value:
        print(f"Fill in {args.name} in {args.env_file}", file=sys.stderr)
        return 1
    print(value)
    return 0


if __name__ == "__main__":
    sys.exit(main())
