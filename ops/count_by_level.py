import sys

LEVELS = ("ERROR", "WARNING", "INFO")


def count_by_level(path):
    counts = dict.fromkeys(LEVELS, 0)
    with open(path) as log:
        for line in log:
            for level in LEVELS:
                if level in line:
                    counts[level] += 1
    return counts


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: count_by_level.py LOGFILE")
    for level, count in count_by_level(sys.argv[1]).items():
        print(f"{level}: {count}")
