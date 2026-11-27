#!/usr/bin/env bash
# Command recorded by asciinema. Runs the real ./demo.sh (paced for reading).
set -u
cd "$(dirname "$0")/.."
export PYTHONUNBUFFERED=1
export TERM=xterm-256color
printf '\n'
printf '  BotJail  —  per-bot isolation on a shared Linux host\n'
printf '  Recording a live run of ./demo.sh\n'
printf '\n'
sleep 1.4
python3 media/pace_demo.py
rc=$?
echo
if [[ $rc -eq 0 ]]; then
  printf '  demo.sh finished: PASS\n'
else
  printf '  demo.sh finished: FAIL (exit %s)\n' "$rc"
fi
sleep 6
exit "$rc"
