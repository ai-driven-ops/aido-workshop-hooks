#!/usr/bin/env bash
set -euo pipefail

threshold=10

# MemAvailable (not MemFree) counts reclaimable cache as free
read -r total available < <(awk '/^MemTotal:/ {t=$2} /^MemAvailable:/ {a=$2} END {print t, a}' /proc/meminfo)

free_pct=$(( available * 100 / total ))

if (( free_pct < threshold )); then
  echo "WARNING: free memory is ${free_pct}% (threshold: ${threshold}%)"
fi
