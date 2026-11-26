#!/usr/bin/env python3
"""Print how many lines of a log file contain WARNING."""
import sys


def main() -> int:
    if len(sys.argv) < 2:
        print(f"usage: {sys.argv[0]} LOGFILE", file=sys.stderr)
        return 2
    with open(sys.argv[1], encoding="utf-8", errors="replace") as log:
        print(sum(1 for line in log if "WARNING" in line))
    return 0


if __name__ == "__main__":
    sys.exit(main())
