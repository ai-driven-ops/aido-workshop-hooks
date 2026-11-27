#!/usr/bin/env python3
"""Print how many lines contain ERROR, WARNING and INFO in the log file given as first argument."""
import sys

LEVELS = ("ERROR", "WARNING", "INFO")


def main():
    if len(sys.argv) < 2:
        sys.exit(f"usage: {sys.argv[0]} LOG_FILE")

    counts = dict.fromkeys(LEVELS, 0)
    try:
        with open(sys.argv[1], errors="replace") as log:
            for line in log:
                for level in LEVELS:
                    if level in line:
                        counts[level] += 1
    except OSError as error:
        sys.exit(f"error: {error}")

    for level, count in counts.items():
        print(f"{level}: {count}")


if __name__ == "__main__":
    main()
