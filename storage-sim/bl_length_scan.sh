#!/bin/bash
# bl_length_scan.sh - LOCATE the glitch length that flips the Read-Memory check cleanly on THIS chip TODAY.
# The length is not constant (2026-12-02: 36 ns flipped 11:37-12:46 only; 33 and 35 ns from 13:58; 33 ns dry by
# 15:30 and back at 15:39).  When about 1,000 shots give no clean flip, run this instead of firing on.
# Each length: L_SHOTS shots of bl_glitch_read.py at REPEAT 6 with clkgen = 6 / length (uniform over the window,
# every flip continues the dump), then opt_check.py (read-only).  Stops at /tmp/bl_length_scan.stop.
# NEVER include 42 (REPEAT 7 at 166.67 MHz): that length produces the bare-ACK class that wrote the option bytes.
# Usage (from storage-sim):  L_LENGTHS="30 33 35 36 37 38 39" L_SHOTS=300 ./bl_length_scan.sh
cd "$(dirname "$0")" || exit 1
LENGTHS=${L_LENGTHS:-"30 33 35 36 37 38 39"}; SHOTS=${L_SHOTS:-300}; MIN=${L_MIN:-180.0}; MAX=${L_MAX:-181.75}
HP=${L_HP:-1}; LP=${L_LP:-1}; SUM=glitch-results/$(date +%F)_length_scan_summary.log
rm -f /tmp/bl_length_scan.stop
for ns in $LENGTHS; do
  [ "$ns" = "42" ] && { echo "[scan] 42 ns refused: the option-byte class" | tee -a "$SUM"; continue; }
  [ -e /tmp/bl_length_scan.stop ] && { echo "[scan] stop file seen before $ns ns" | tee -a "$SUM"; break; }
  clk=$(awk -v n="$ns" 'BEGIN{printf "%.4ge6", 6/n}')
  log=glitch-results/$(date +%F)_length_$(echo $ns | tr '.' '_')ns.log
  echo "[scan] $(date +%T) ${ns} ns: clkgen $clk, REPEAT 6, $SHOTS shots, window $MIN-$MAX us" | tee -a "$SUM"
  S2_SHOTS=$SHOTS S2_MIN=$MIN S2_MAX=$MAX S2_CLKGEN=$clk S2_WMIN=6 S2_WMAX=6 S2_HP=$HP S2_LP=$LP \
  S2_SETTLE=0.12 S2_COOLDOWN=0.06 S2_STOP_BARE=1 ./livewrap.sh "$log" /home/tdaly/.cwvenv/bin/python -u bl_glitch_read.py >/dev/null 2>&1
  /home/tdaly/.cwvenv/bin/python bl_run_tally.py "$log" 2>&1 | sed -n '3,40p' | cut -c1-300 | tee -a "$SUM"
  /home/tdaly/.cwvenv/bin/python -u opt_check.py 2>&1 | grep -aE 'option register|Traceback|Error' | cut -c1-200 | tee -a "$SUM"
done
echo "[scan] $(date +%T) ended" | tee -a "$SUM"
