#!/usr/bin/env bash
# Length-stepped GPU PIN search with per-length range + ETA reporting.
#
# Walks PIN length from --start upward (digits 1-9 only -> 9^L per length),
# printing for each length: the range, the candidate count, the measured GPU
# rate, and an estimated time, then runs the pin-finder (which prints a live
# running count + cand/s). Stops as soon as a PIN is found.
#
# Milestone lines (banners, rate, results) are also appended to $SEARCH_LOG
# if that env var is set, so progress can be followed from another shell.
#
# Usage:
#   ./run_search.sh --image <storage.bin> --uid <hex> --otp3 <hex> \
#       [--kdf 5] [--start 10] [--end 14] [--alphabet 123456789] [--rate N]
set -uo pipefail
cd "$(dirname "$0")"

IMAGE="" UID_HEX="" OTP3="" KDF=5 START=10 END=14 ALPHA="123456789" RATE=""
while [ $# -gt 0 ]; do
  case "$1" in
    --image) IMAGE="$2"; shift 2;;
    --uid) UID_HEX="$2"; shift 2;;
    --otp3) OTP3="$2"; shift 2;;
    --kdf) KDF="$2"; shift 2;;
    --start) START="$2"; shift 2;;
    --end) END="$2"; shift 2;;
    --alphabet) ALPHA="$2"; shift 2;;
    --rate) RATE="$2"; shift 2;;
    *) echo "unknown arg: $1"; exit 2;;
  esac
done
[ -n "$IMAGE" ] && [ -n "$UID_HEX" ] || { echo "need --image and --uid"; exit 2; }

SEARCH_LOG="${SEARCH_LOG:-}"
say() { echo "$@"; [ -n "$SEARCH_LOG" ] && echo "$(date '+%H:%M:%S') $*" >> "$SEARCH_LOG"; }

CR=./pin-finder            # Git Bash resolves this to pin-finder.exe
BASE=( --image "$IMAGE" --uid "$UID_HEX" --kdf "$KDF" --alphabet "$ALPHA" )
[ -n "$OTP3" ] && BASE+=( --otp3 "$OTP3" )
NALPHA=${#ALPHA}

commas() { printf "%'d" "$1" 2>/dev/null || echo "$1"; }
human_t() {
  local s=$1
  if   [ "$s" -lt 90 ];     then echo "${s}s"
  elif [ "$s" -lt 5400 ];   then echo "$(( (s+30)/60 )) min"
  elif [ "$s" -lt 172800 ]; then awk "BEGIN{printf \"%.1f hours\", $s/3600}"
  else                           awk "BEGIN{printf \"%.1f days\",  $s/86400}"
  fi
}
pow() { awk "BEGIN{printf \"%.0f\", $1 ** $2}"; }

if [ -z "$RATE" ]; then
  say ">> measuring GPU rate (one bench chunk)..."
  RATE=$($CR "${BASE[@]}" --bench 4194304 2>&1 | sed -n 's/.*= \([0-9]*\) cand\/s.*/\1/p' | tail -1)
  [ -n "$RATE" ] || { echo "could not measure rate; pass --rate N"; exit 1; }
fi
say ">> GPU rate: $(commas "$RATE") cand/s"
echo

for (( L=START; L<=END; L++ )); do
  TOTAL=$(pow "$NALPHA" "$L")
  ETA=$(awk "BEGIN{printf \"%d\", $TOTAL/$RATE}")
  say "================ PIN length $L ================"
  say "  space      : ${NALPHA}^${L} = $(commas "$TOTAL") candidates (alphabet '$ALPHA')"
  say "  rate       : ~$(commas "$RATE") cand/s"
  say "  est. time  : ~$(human_t "$ETA")  for this length"
  say "  started    : $(date '+%Y-%m-%d %H:%M:%S')"
  echo "  ----------- live count below (updates every few seconds) -----------"
  $CR "${BASE[@]}" --len "$L"
  rc=$?
  echo
  if [ $rc -eq 0 ]; then
    say "################################################"
    say "  PIN FOUND at length $L  (see line above)"
    say "  finished   : $(date '+%Y-%m-%d %H:%M:%S')"
    say "################################################"
    exit 0
  fi
  say "  length $L exhausted, no match. finished $(date '+%H:%M:%S')"
  echo
done
say "All lengths $START..$END exhausted. No PIN found."
exit 1
