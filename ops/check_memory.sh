#!/usr/bin/env bash
# Print a warning when the free memory is below the threshold.
set -euo pipefail

readonly THRESHOLD=10

# MemAvailable counts reclaimable cache as free, unlike MemFree.
free_pct=$(awk '
  /^MemTotal:/     { total = $2 }
  /^MemAvailable:/ { available = $2 }
  END { printf "%d", available * 100 / total }
' /proc/meminfo)

if (( free_pct < THRESHOLD )); then
  echo "WARNING: free memory is ${free_pct}% (threshold: ${THRESHOLD}%)" >&2
fi
