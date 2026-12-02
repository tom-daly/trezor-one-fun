#!/usr/bin/env python
"""boot_toggle_check.py - BOOT0 / BOOT1 control verification.

Drives the Pico's BOOT0 (GP12) and BOOT1 (GP13) lines so you can meter them at the
chip (BOOT0 = pin 60, BOOT1 = pad 28) and confirm the controls actually reach the pins.

For DURATION seconds (default 120 = 2 min) it flips the two lines every PERIOD seconds
(default 5). By default the two are driven ANTI-PHASE:

    step even:  BOOT0 = HIGH , BOOT1 = LOW
    step odd:   BOOT0 = LOW  , BOOT1 = HIGH

so at every instant exactly one line is high and one is low -> you can verify each line
independently AND catch a cross-wire (if metering pin 60 tracks the BOOT1 schedule, the
lines are swapped). Set PHASE=sync to drive both the same (both HIGH, then both LOW).

Each command's ack is verified against the Pico's reply (B0=/B1=); a bad ack aborts.

  *** SHORT HAZARD (read wiring-current.md) ***
  GP12/GP13 are PUSH-PULL drivers. If the adapter's BOOT0 or BOOT1 jumper is on the GND
  side, driving that line HIGH shorts the RP2040 output to ground. Only run this with the
  boot jumpers OFF the GND side (or pulled). The script starts from BOTH LOW, prints a
  warning, and waits ARMWAIT seconds (default 5) so you can Ctrl-C before any HIGH drive.

This touches ONLY the BOOT0/BOOT1 lines. It does NOT change the feed/EN (GP14), does NOT
touch target power, SWD, UART, or any glitch hardware. End state: both lines LOW.

Env: DURATION(120) PERIOD(5) PHASE(anti|sync, default anti) ARMWAIT(5)
Run:  /home/tdaly/.cwvenv/bin/python storage-sim/boot_toggle_check.py
"""
import os, sys, time, glob, subprocess, serial

DURATION = float(os.environ.get('DURATION', '120'))
PERIOD   = float(os.environ.get('PERIOD',   '5'))
PHASE    = os.environ.get('PHASE', 'anti').lower()
ARMWAIT  = float(os.environ.get('ARMWAIT',  '5'))

def find_pico():
    for p in sorted(glob.glob('/dev/ttyACM*')):
        v = subprocess.run(['bash', '-c',
                f'udevadm info -q property -n {p} 2>/dev/null | grep -i ID_VENDOR_ID'],
                capture_output=True, text=True).stdout
        if '2e8a' in v.lower():
            return p
    return None

def cmd(s, ch, want):
    """send one char, return the Pico's stripped ack line, assert `want` is in it."""
    s.reset_input_buffer()
    s.write(ch); s.flush(); time.sleep(0.12)
    ack = s.read_until(b'\n').strip()
    if want.encode() not in ack:
        raise SystemExit(f'[!] command {ch!r}: expected {want!r} in ack, got {ack!r} - ABORT')
    return ack.decode(errors='replace')

def set_lines(s, b0_high, b1_high):
    a0 = cmd(s, b'H' if b0_high else b'L', 'B0=1' if b0_high else 'B0=0')
    a1 = cmd(s, b'J' if b1_high else b'K', 'B1=1' if b1_high else 'B1=0')
    return a0, a1

def main():
    port = find_pico()
    if not port:
        print('[!] Pico (VID 2e8a) not found on /dev/ttyACM* - abort'); return 2
    s = serial.Serial(port, 115200, timeout=0.6); time.sleep(0.3)

    # MANUAL mode, else H/L/J/K are meaningless
    s.reset_input_buffer(); s.write(b'm'); time.sleep(0.15)
    ack = s.read_until(b'\n').strip()
    if b'MODE=MAN' not in ack:
        print(f'[!] Pico did not enter MANUAL (ack={ack!r}) - abort'); return 2
    print(f'[+] Pico on {port}, MANUAL mode. {ack.decode(errors="replace")}')

    # safe start: both LOW
    set_lines(s, False, False)
    print(f'[.] started from BOTH LOW. PHASE={PHASE}, PERIOD={PERIOD}s, DURATION={DURATION}s')
    print( '    meter: BOOT0 = chip pin 60,  BOOT1 = pad 28  (GND = common)')
    print(f'    *** jumpers must be OFF the GND side before any HIGH drive ***')
    print(f'    Ctrl-C within {ARMWAIT:.0f}s to abort before the first HIGH...', flush=True)
    try:
        time.sleep(ARMWAIT)
    except KeyboardInterrupt:
        set_lines(s, False, False); print('\n[.] aborted; both lines LOW.'); return 0

    t0 = time.time(); step = 0
    try:
        while time.time() - t0 < DURATION:
            if PHASE == 'sync':
                b0 = b1 = (step % 2 == 0)
            else:                                # anti-phase (default)
                b0 = (step % 2 == 0); b1 = not b0
            a0, a1 = set_lines(s, b0, b1)
            el = time.time() - t0
            print(f'[{el:6.1f}s] step {step:3d}: '
                  f'BOOT0={"HIGH" if b0 else "LOW ":4s}({a0.split()[-1] if a0 else "?"})  '
                  f'BOOT1={"HIGH" if b1 else "LOW ":4s}({a1.split()[-1] if a1 else "?"})',
                  flush=True)
            step += 1
            # sleep the remainder of this period (minus the ~0.25s spent on the two cmds)
            nxt = t0 + step * PERIOD
            while time.time() < nxt and time.time() - t0 < DURATION:
                time.sleep(0.05)
    except KeyboardInterrupt:
        print('\n[.] interrupted.')
    finally:
        set_lines(s, False, False)
        print('[.] done. Both lines left LOW (safe). Pico still in MANUAL mode.')
    return 0

if __name__ == '__main__':
    sys.exit(main())
