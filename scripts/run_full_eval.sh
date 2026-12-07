#!/usr/bin/env bash
# Lance (ou reprend) l'évaluation complète en journalisant la mémoire toutes les 2 min.
#   bash scripts/run_full_eval.sh [results/<stamp> [autres options d'eval.py]]
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LOG="$ROOT/results/full_eval.log"
MEM="$ROOT/results/mem.log"
mkdir -p "$ROOT/results"
(
  while true; do
    powershell -NoProfile -Command "\$o=Get-CimInstance Win32_OperatingSystem; \$l=(Get-Process llama-server -ErrorAction SilentlyContinue | Measure-Object WorkingSet64 -Sum).Sum; (Get-Date -Format 'HH:mm') + ' free ' + [math]::Round(\$o.FreePhysicalMemory/1MB,1) + ' GB  llama ' + [math]::Round(\$l/1GB,2) + ' GB'" >> "$MEM"
    sleep 120
  done
) &
MON=$!
cd "$ROOT"
RESUME=()
EXTRA=("${@:2}")
[ $# -ge 1 ] && RESUME=(--resume "$1")
PYTHONIOENCODING=utf-8 HF_HUB_DISABLE_IMPLICIT_TOKEN=1 "$ROOT/backend/.venv/Scripts/python.exe" -u "$ROOT/eval.py" "${RESUME[@]}" "${EXTRA[@]}" >> "$LOG" 2>&1
STATUS=$?
kill $MON
echo "eval exit $STATUS" >> "$LOG"
exit $STATUS
