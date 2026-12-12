#!/usr/bin/env bash
# Every EVERY seconds: write status.json and push it with the readings so far to branch devin/overnight-status.
# Usage: heartbeat.sh   (from the repository root; uses a separate worktree so the study checkout is never touched)
set -u
PY=${PY:-python}
EVERY=${EVERY:-600}
ROOT=$(pwd)
TREE=${TREE:-$ROOT/../fs-sp500-status}
BRANCH=devin/overnight-status
if [ ! -d "$TREE" ]; then
    git worktree add --detach "$TREE" > /dev/null 2>&1
    git -C "$TREE" checkout --orphan "$BRANCH" > /dev/null 2>&1
    git -C "$TREE" rm -rfq . > /dev/null 2>&1
fi
while :; do
    "$PY" scripts/overnight/status.py "$ROOT" > "$TREE/status.json" 2> "$TREE/status-error.txt"
    cp outputs/sp500/llm2-rest-readings.jsonl "$TREE/readings.jsonl" 2> /dev/null
    cp outputs/sp500/overnight/runner.log "$TREE/runner.log" 2> /dev/null
    git -C "$TREE" add -A
    git -C "$TREE" commit -qm "status $(date -Is)" && git -C "$TREE" push -q origin "HEAD:$BRANCH" >> outputs/sp500/overnight/heartbeat.log 2>&1
    [ "$(cat outputs/sp500/overnight/phase 2> /dev/null)" = done ] && exit 0
    [ -e outputs/sp500/overnight/STOP ] && exit 0
    sleep "$EVERY"
done
