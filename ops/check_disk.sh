#!/usr/bin/env bash
# Print a warning when the disk usage of / is above the threshold.
set -euo pipefail

readonly THRESHOLD=80

# -P keeps each filesystem on one line; column 5 is the usage, e.g. "42%".
usage=$(df -P / | awk 'NR == 2 { sub(/%/, "", $5); print $5 }')

if (( usage > THRESHOLD )); then
  echo "WARNING: disk usage of / is ${usage}% (threshold: ${THRESHOLD}%)" >&2
fi
