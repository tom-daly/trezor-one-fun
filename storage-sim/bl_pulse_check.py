#!/usr/bin/env python
"""bl_pulse_check.py - MEASUREMENT, a few real glitches: the dip itself (position, depth, length) on THIS rig, per REPEAT.
The scope half of the pre-run check (bl_window_check.py is the analyzer half).  It measures; it sends no Write / Erase /
Protect command.

NEEDS ON THE BENCH: Siglent CH1 on VCAP (the one probe allowed on the crowbar node - so only while this check runs,
never while a campaign fires) and CH2 on the HOST -> CHIP UART line (the line the analyzer's D0 and the CW's tio1 tap:
FTDI TX -> PA10).  The probe loads the node: the depth here is the depth WITH the probe (October's ladder was taken
the same way, FINDINGS 2026-11-01: r4 0.12 V, r5 0.06 V, r6 0.00 V, r7 -0.12 V).

HOW: the scope triggers on the dip itself (CH1 falling through 0.8 V) at 2 us/div; the record centre is that crossing.
CH2 shows the UART line around the dip: within +-14 us of a dip in the stage-2 window the line has exactly ONE edge,
the last rising edge of 0xEE (parity bit -> stop bit), MEASURED 2026-12-02 at 173.25 us after TRIG (172.8-173.6 over
80 shots, bl_window_check.py).  So:   dip after TRIG = 173.25 + (time of the dip's minimum - time of that edge)
Each capture is one Read Memory command (NRST + fresh sync first, as stage 2 does) with the glitch fired as stage 2
fires it.  Should a flip happen, the read is completed and saved as in stage 2.

Run (from storage-sim):  ./livewrap.sh glitch-results/<date>_bl_pulse.log /home/tdaly/.cwvenv/bin/python -u bl_pulse_check.py
Env: PC_EXT_US(181.0: driver us after TRIG, list)  PC_REPS(3,4,5,6,7: every REPEAT at every driver value = a ladder)
     PC_EACH(2: captures per pair)  PC_TDIV_US(2)  PC_LEVEL(0.8: VCAP falling)  S2_ADDR / S2_N as in stage 2
End state: target off, BOOT0 high, BOOT1 low, feed CUT, glitch drivers off; the scope left at TDIV 200US, TRDL 0.
"""
import os, time, statistics as st
import numpy as np, vxi11
import chipwhisperer as cw
import fpb_jg_dump as J
import bl_glitch_read as S

EXUS = [float(x) for x in os.environ.get('PC_EXT_US', '181.0').split(',')]
REPS = [int(x) for x in os.environ.get('PC_REPS', '3,4,5,6,7').split(',')]
EACH = int(os.environ.get('PC_EACH', '2'))
TDIV = float(os.environ.get('PC_TDIV_US', '2')) * 1e-6
LEVEL = float(os.environ.get('PC_LEVEL', '0.8'))
LAST_EDGE_US = 173.25                 # the 0xEE stop bit's rising edge after TRIG (analyzer, 2026-12-02)
DIVS = 14.0
TAG = os.path.join('glitch-results', time.strftime('%Y-%m-%d_%H%M%S') + '_pulse')

def wf(s, ch, vdiv, ofst):
    raw = s.ask_raw(('%s:WF? DAT2' % ch).encode()); i = raw.find(b'#')
    if i < 0: raise ValueError('%s:WF? returned no block' % ch)
    L = int(chr(raw[i + 1])); n = int(raw[i + 2:i + 2 + L])
    return np.frombuffer(raw[i + 2 + L:i + 2 + L + n], dtype=np.int8).astype(float) * (vdiv / 25.0) - ofst

def analyse(s):
    y1 = wf(s, 'C1', 0.5, -1.0); n = len(y1); dt = TDIV * DIVS / n; t = (np.arange(n) - n // 2) * dt
    y2 = wf(s, 'C2', 1.0, -1.65)
    i_min = int(np.argmin(y1)); t_min = float(t[i_min]); v_min = float(y1[i_min])
    m = (t > -3e-6) & (t < -0.3e-6); v_before = float(np.median(y1[m]))
    m = (t > 0.5e-6) & (t < 3e-6); v_after = float(np.median(y1[m]))
    low = np.where(y1 < 0.9)[0]; low_for = float(t[low[-1]] - t[low[0]]) if len(low) else 0.0
    rise = [float(t[i]) for i in np.where((y2[:-1] < 1.65) & (y2[1:] >= 1.65))[0]]
    fall = [float(t[i]) for i in np.where((y2[:-1] >= 1.65) & (y2[1:] < 1.65))[0]]
    before = [x for x in rise if x < t_min]
    edge = before[-1] if before else None
    clean = edge is not None and (not fall or max(fall) < edge) and (t_min - edge) < 1.2e-5      # one rising edge, then high
    return dict(n=n, dt=dt, t_min=t_min, v_min=v_min, v_before=v_before, v_after=v_after, low_for=low_for, edge=edge,
                rise=rise, fall=fall, clean=clean, v2hi=float(np.median(y2[-50:])))

def main():
    S.setup()
    J.feed(cut=True); J.boot0(high=True); J.boot1(high=False)
    ser = J.ser_open(); ser.timeout = 0.4; ser.write_timeout = 0.5; S.ser = ser
    s = vxi11.Instrument(J.SIG_IP)
    s.write('C1:TRA ON'); s.write('C1:VDIV 500MV'); s.write('C1:CPL D1M'); s.write('C1:OFST -1V')
    s.write('C2:TRA ON'); s.write('C2:VDIV 1V'); s.write('C2:CPL D1M'); s.write('C2:OFST -1.65V')
    print('[.] dip check: scope CH1 on VCAP (trigger: falling through %.1f V, %.0f us/div), CH2 on the host -> chip UART line.' % (LEVEL, TDIV * 1e6), flush=True)
    print('[.] %d capture(s) for each REPEAT in %s at each of %s us after TRIG; a fresh reset + sync before every capture.' % (EACH, REPS, EXUS), flush=True)
    S.power_cycle()
    if not S.sync():
        print('[!] the bootloader does not answer 0x7F at power-on (BOOT0 high and BOOT1 low at the chip?) - stopping.', flush=True)
        S.scope.io.target_pwr = False; S.scope.dis(); return
    print('[+] bootloader in sync (0x7F -> 0x79)', flush=True)
    res = {(e, r): [] for e in EXUS for r in REPS}; k = 0; flips = 0; missed = 0
    try:
        for e in EXUS:
            for rep in REPS:
                for j in range(EACH):
                    k += 1
                    if not S.fresh_sync():
                        if not S.sync(fast=True): S.sync()
                    s.write('TDIV %dUS' % round(TDIV * 1e6)); s.write('TRDL 0')
                    s.write('C1:TRSL NEG'); s.write('TRSE EDGE,SR,C1,LT,OFF'); s.write('C1:TRLV %sV' % LEVEL); time.sleep(0.2)
                    got = s.ask('C1:TRLV?').strip()
                    s.write('TDIV %dUS' % round(TDIV * 1e6)); s.write('TRDL 0'); time.sleep(0.2)
                    s.write('TRMD SINGLE'); time.sleep(0.15)
                    v, r = S.shot(S.cycles(e), rep)
                    time.sleep(0.3)
                    stt = s.ask('TRMD?').strip()
                    if v == 'ACK':
                        data, note = S.complete_read(S.ADDR, S.N)
                        if data:
                            flips += 1; S.save(S.ADDR, data, k, S.cycles(e), rep, 'FLIP')
                        else:
                            print('[+] a flip at %.2f us / REPEAT %d, but the read did not complete: %s' % (e, rep, note), flush=True)
                    tag = 'capture %2d (%.2f us, REPEAT %d, reply %s)' % (k, e, rep, v)
                    if not stt.endswith('STOP'):
                        missed += 1
                        print('[.] %s: the scope did not trigger (%s; level read back %s) - no dip crossed %.1f V' % (tag, stt, got, LEVEL), flush=True)
                    else:
                        a = analyse(s)
                        if a['clean']:
                            after = LAST_EDGE_US + (a['t_min'] - a['edge']) * 1e6; res[(e, rep)].append((after - e, a))
                            print('[=] %s: VCAP %.2f V before, MIN %.2f V, under 0.9 V for %.0f ns, %.2f V 0.5-3 us after | dip minimum %.2f us after the UART stop-bit edge = %.2f us after TRIG (driver %.2f -> %+.2f us)   [%d points, %.1f ns apart]' % (
                                tag, a['v_before'], a['v_min'], a['low_for'] * 1e9, a['v_after'], (a['t_min'] - a['edge']) * 1e6, after, e, after - e, a['n'], a['dt'] * 1e9), flush=True)
                            if j == 0 and rep == REPS[0]:
                                try:
                                    raw = s.ask_raw(b'SCDP'); p = TAG + '_%.1fus_R%d' % (e, rep)
                                    with open(p + '.bmp', 'wb') as f: f.write(raw)
                                    from PIL import Image; Image.open(p + '.bmp').convert('RGB').save(p + '.png'); print('    screenshot %s.png' % p, flush=True)
                                except Exception as ex: print('    [!] screenshot: %s %s' % (type(ex).__name__, ex), flush=True)
                        else:
                            missed += 1
                            print('[.] %s: VCAP minimum %.2f V at %+.2f us in the record; UART edges: rising %s, falling %s; UART at the end %.1f V - not the expected shape, no position derived   [%d points, %.1f ns apart]' % (
                                tag, a['v_min'], a['t_min'] * 1e6, ['%+.1f' % (x * 1e6) for x in a['rise']], ['%+.1f' % (x * 1e6) for x in a['fall']], a['v2hi'], a['n'], a['dt'] * 1e9), flush=True)
                    time.sleep(0.15)
    except KeyboardInterrupt:
        print('\n[.] interrupted', flush=True)
    print('\n[=] THE DIP PER REPEAT on this rig, probe attached (driver value; n captures):', flush=True)
    for (e, rep), rows in res.items():
        if rows:
            print('    %.2f us, REPEAT %d (%2d ns): VCAP minimum %s V; under 0.9 V for %s ns; rail 0.5-3 us after %s V;  dip minimum %s us after TRIG = driver %s us  (n=%d)' % (
                e, rep, round(rep * 1e9 / S.CLKGEN), '/'.join('%.2f' % a['v_min'] for _, a in rows), '/'.join('%.0f' % (a['low_for'] * 1e9) for _, a in rows),
                '/'.join('%.2f' % a['v_after'] for _, a in rows), '/'.join('%.2f' % (x + e) for x, _ in rows), '/'.join('%+.2f' % x for x, _ in rows), len(rows)), flush=True)
        else:
            print('    %.2f us, REPEAT %d: no clean capture' % (e, rep), flush=True)
    allv = [x for rows in res.values() for x, _ in rows]
    if allv:
        print('[=] MEASURED: the dip minimum lands %+.2f to %+.2f us after the ext_offset time (median %+.2f, n=%d; the UART edge reference is good to +-0.35 us).  Flips seen: %d; captures without a clean shape: %d' % (
            min(allv), max(allv), st.median(allv), len(allv), flips, missed), flush=True)
    print('[=] October, practice rig, probe attached (FINDINGS 2026-11-01): REPEAT 4 -> 0.12 V, 5 -> 0.06 V, 6 -> 0.00 V, 7 -> -0.12 V.  October\'s clean flips: REPEAT 6.', flush=True)
    J.boot0(high=True); J.boot1(high=False); J.feed(cut=True)
    try: s.write('TDIV 200US'); s.write('TRDL 0'); s.write('TRMD AUTO')
    except Exception as ex: print('[!] scope: %s %s' % (type(ex).__name__, ex), flush=True)
    try: S.scope.io.glitch_lp = False; S.scope.io.glitch_hp = False; S.scope.io.target_pwr = False; ser.close(); S.scope.dis()
    except Exception as ex: print('[!] cleanup: %s %s' % (type(ex).__name__, ex), flush=True)

if __name__ == '__main__':
    main()
