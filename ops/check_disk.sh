#!/usr/bin/env bash
set -euo pipefail

threshold=80

usage=$(df --output=pcent / | tail -n 1 | tr -dc '0-9')

if (( usage > threshold )); then
  echo "WARNING: disk usage of / is ${usage}% (threshold: ${threshold}%)"
fi
