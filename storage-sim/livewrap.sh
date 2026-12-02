#!/bin/bash
# livewrap.sh <run.log> <command ...>          (run it from storage-sim)
#
# Runs a rig command with its output
#   - written in full to <run.log>,
#   - shown on this terminal without the library noise lines,
#   - mirrored into the live window ("DUMP CHAIN (live)" xterm, fed by glitch-results/live.log) by ONE
#     tail that dies with the run - nothing is left dangling, nothing is stacked.
#
# Why this exists: CLAUDE.md "CAMPAIGN RUNS" - every long run must be visible in the live window. On
# 2026-11-30 that window sat blind from 12:37 through eight runs, because the commands given to the
# owner teed a log and filtered noise but never fed live.log. With this wrapper the mirror is part of
# the command and cannot be forgotten.
#
# Example:
#   EXT_MIN=20050 EXT_MAX=20200 ./livewrap.sh glitch-results/2026-11-30_romstub_run5.log \
#       /home/tdaly/.cwvenv/bin/python -u romstub_run.py
# Exit code = the command's. Ctrl-C reaches the command (its cleanup runs). LIVELOG=<file> overrides
# the mirror target (for tests, so test lines never reach the real window).

LOG=$(realpath -m "$1") || exit 2
shift
[ $# -ge 1 ] || { echo "usage: livewrap.sh <run.log> <command ...>" >&2; exit 2; }
NOISE='xdrlib|Device|Exception ignored|ConversionError|rpc\.py|vxi11\.py|_call|self\.|Timeout in OpenADC|Status: '
LIVE=${LIVELOG:-/home/tdaly/trezor-btc/storage-sim/glitch-results/live.log}

: > "$LOG"                                            # exists before the tail starts
bash -c 'sleep 0.3; exec "$@"' _ "$@" > >(tee "$LOG" | stdbuf -oL grep --line-buffered -avE "$NOISE") 2>&1 &
PID=$!                                               # the bash becomes the command (exec), so --pid follows the run
echo "=== $(date '+%F %T') $(basename "$1") ${*:2} -> $(basename "$LOG") ===" >> "$LIVE"
setsid bash -c "exec stdbuf -oL tail -n 0 -f --pid=$PID '$LOG' | stdbuf -oL grep --line-buffered -vaE '$NOISE' >> '$LIVE'" \
    > /dev/null 2>&1 < /dev/null &
wait $PID; rc=$?
sleep 0.6                                              # let tee / grep / the mirror drain
exit $rc
