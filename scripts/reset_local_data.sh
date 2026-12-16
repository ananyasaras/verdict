#!/usr/bin/env bash
# DELIBERATELY wipe the local data (accounts, submissions, code, standings) of one mode: scripts/reset_local_data.sh app|demo
# Refuses while that mode's app is running, and asks you to type the word RESET. Touches only ~/.verdict-local/<mode>.
set -euo pipefail
MODE="${1:-}"; [[ "$MODE" == "app" || "$MODE" == "demo" ]] || { echo "usage: $0 app|demo"; exit 2; }
DIR="$HOME/.verdict-local/$MODE"
[ -d "$DIR" ] || { echo "Nothing to reset: $DIR does not exist."; exit 0; }
if [ -f "$DIR/endpoints.json" ]; then
  URL=$(python3 -c "import json,sys;print(json.load(open('$DIR/endpoints.json'))['ddb'])")
  if curl -s -m 2 -o /dev/null "$URL"; then echo "The $MODE app looks like it is still running ($URL). Stop it first (Ctrl-C in its terminal)."; exit 1; fi
fi
echo "This permanently deletes ALL $MODE data in $DIR."; read -r -p "Type RESET to continue: " ans
[ "$ans" = "RESET" ] || { echo "Cancelled. Nothing deleted."; exit 1; }
rm -rf -- "$DIR"; echo "Deleted $DIR"
