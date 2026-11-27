#!/usr/bin/env python3
"""Print how many lines contain WARNING in the log file given as first argument."""
import sys


def main():
    if len(sys.argv) < 2:
        sys.exit(f"usage: {sys.argv[0]} LOG_FILE")

    try:
        with open(sys.argv[1], errors="replace") as log:
            print(sum("WARNING" in line for line in log))
    except OSError as error:
        sys.exit(f"error: {error}")


if __name__ == "__main__":
    main()
