#!/bin/bash
# soak.sh <hours>          (run it from storage-sim, through livewrap.sh so the live window shows it)
#
# The multi-hour soak (owner, 2026-12-01: "before we do any board changes we continually test the board - maybe it
# will flip"). It runs soak.py in segments: each segment opens the rig afresh, fires up to MAXSHOTS downgrade shots
# at the known windows and judges every land; when a segment ends for any reason (shots used, crash, watchdog) the
# next starts after a few seconds. It stops when
#   - soak.py found a HIT: it writes glitch-results/soak.hit and HOLDS the land (target powered) until the stop file;
#   - the stop file appears:            touch glitch-results/soak.stop
#   - the hours are used up (the running segment is allowed to finish, at most about 25 minutes more).
# Environment for soak.py (REPS, WINDOWS, STEP, MAXSHOTS, ...) passes through unchanged.
#
#   ./livewrap.sh glitch-results/2026-12-01_soak.log bash soak.sh 8
#   REPS=11,11,12 ./livewrap.sh glitch-results/2026-12-01_soak.log bash soak.sh 12
NOISE='xdrlib|Device|Exception ignored|ConversionError|rpc\.py|vxi11\.py|_call|self\.|Timeout in OpenADC|Status: '
cd "$(dirname "$(realpath "$0")")" || exit 2
HOURS=${1:-8}
END=$(( $(date +%s) + ${HOURS%.*} * 3600 ))
STOPF=glitch-results/soak.stop; HITF=glitch-results/soak.hit
rm -f "$STOPF" "$HITF"
seg=0
echo "=== SOAK start $(date '+%F %T'): up to $HOURS h, REPEAT ${REPS:-11}, windows ${WINDOWS:-20080-20300,20390-20450,21180-21800,24880-25060} step ${STEP:-5} ==="
while [ "$(date +%s)" -lt "$END" ]; do
        seg=$((seg+1))
        echo "=== segment $seg  $(date '+%F %T') ==="
        /home/tdaly/.cwvenv/bin/python -u soak.py 2>&1 | stdbuf -oL grep --line-buffered -avE "$NOISE"
        rc=${PIPESTATUS[0]}
        echo "=== segment $seg ended (rc $rc)  $(date '+%F %T') ==="
        if [ -e "$HITF" ]; then echo "=== SOAK HIT: $(cat "$HITF") ==="; break; fi
        if [ -e "$STOPF" ]; then echo "=== SOAK stopped by the stop file after $seg segment(s) ==="; break; fi
        sleep 4
done
[ -e "$HITF" ] || [ -e "$STOPF" ] || echo "=== SOAK end $(date '+%F %T'): the hours are used up after $seg segment(s) ==="
