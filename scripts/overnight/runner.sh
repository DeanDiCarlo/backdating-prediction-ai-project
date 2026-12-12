#!/usr/bin/env bash
# Runs the held-out llm2 readings; restarts Ollama and the reader when no reading is written for STALL seconds.
# Usage: runner.sh masked [named ...]   (from the repository root; stop with: touch outputs/sp500/overnight/STOP)
set -u
PY=${PY:-python}
OLLAMA=${OLLAMA:-$HOME/.local/ollama/bin/ollama}
DIR=outputs/sp500/overnight
READINGS=outputs/sp500/llm2-rest-readings.jsonl
STALL=${STALL:-300}
mkdir -p "$DIR"
log() { echo "$(date -Is) $*" >> "$DIR/runner.log"; }
serve() {
    pkill -x ollama; sleep 3
    OLLAMA_CONTEXT_LENGTH=8192 OLLAMA_KEEP_ALIVE=30m nohup "$OLLAMA" serve >> "$DIR/ollama.log" 2>&1 &
    sleep 8
    "$OLLAMA" run qwen2.5:7b-instruct "say ok" > /dev/null 2>&1
    log "ollama (re)started, warm-up exit $?"
}
curl -s -m 5 http://127.0.0.1:11434/api/version > /dev/null || serve
for variant in "$@"; do
    echo "$variant" > "$DIR/phase"
    log "phase $variant start"
    while :; do
        [ -e "$DIR/STOP" ] && { log "STOP file found"; exit 0; }
        "$PY" -m finsight.sp500 llm2-read --sample rest --variant "$variant" >> "$DIR/reader-$variant.log" 2>&1 &
        reader=$!
        while kill -0 "$reader" 2> /dev/null; do
            sleep 30
            [ -e "$DIR/STOP" ] && { kill "$reader"; log "STOP file found"; exit 0; }
            age=$(( $(date +%s) - $(stat -c %Y "$READINGS" 2> /dev/null || date +%s) ))
            if [ "$age" -gt "$STALL" ]; then
                log "stall: no reading for ${age}s, restarting"; kill "$reader"; serve; touch "$READINGS"; break
            fi
        done
        if wait "$reader"; then log "phase $variant done"; break; fi
        log "reader exited without finishing, retrying in 20s"; sleep 20
    done
done
echo done > "$DIR/phase"
log "all phases done"
