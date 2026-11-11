#!/usr/bin/env bash
# Start the Jobagent portal in the background and open it in the browser.
# Run automatically when Claude Code starts in this folder (see .claude/settings.json),
# or by hand: ./scripts/start.sh
set -u
# Jobagent's own model calls run Claude Code in this folder too; never react to those.
case "${CLAUDE_CODE_ENTRYPOINT:-}" in sdk-*) exit 0 ;; esac
[ "${JOBAGENT_BACKGROUND:-}" = "1" ] && exit 0
cd "$(dirname "$0")/.." || exit 0
PORT="${JOBAGENT_PORT:-8765}"
URL="http://127.0.0.1:${PORT}"
mkdir -p data
LOG="data/server.log"

open_browser() {
  if command -v open >/dev/null 2>&1; then open "$URL"
  elif command -v xdg-open >/dev/null 2>&1; then xdg-open "$URL" >/dev/null 2>&1
  elif command -v wslview >/dev/null 2>&1; then wslview "$URL"
  fi
}

if curl -sS -o /dev/null "$URL/" 2>/dev/null; then
  echo "Jobagent is running at $URL"
  [ "${JOBAGENT_NO_BROWSER:-}" = "1" ] || open_browser
  exit 0
fi

pick_python() {
  for p in python3.13 python3.12 python3.11 python3; do
    if command -v "$p" >/dev/null 2>&1 && "$p" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
      echo "$p"; return 0
    fi
  done
  return 1
}

(
  if [ ! -x .venv/bin/python ]; then
    PY="$(pick_python)" || { echo "Jobagent needs Python 3.11 or newer." >>"$LOG"; exit 1; }
    "$PY" -m venv .venv >>"$LOG" 2>&1 && .venv/bin/pip install -q -e . >>"$LOG" 2>&1
  fi
  nohup .venv/bin/python -m jobagent >>"$LOG" 2>&1 &
  for _ in $(seq 1 60); do
    sleep 1
    if curl -fsS "$URL/api/setup" >/dev/null 2>&1; then
      [ "${JOBAGENT_NO_BROWSER:-}" = "1" ] || open_browser
      exit 0
    fi
  done
  echo "Jobagent did not start within a minute; see $LOG" >>"$LOG"
) >/dev/null 2>&1 &

if [ -x .venv/bin/python ]; then
  echo "Starting Jobagent at $URL; it opens in your browser in a few seconds."
else
  echo "First run: installing Jobagent (about a minute), then it opens at $URL. Progress: $LOG"
fi
