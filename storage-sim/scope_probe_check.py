#!/usr/bin/env python
"""scope_probe_check.py - READ-ONLY: what are the two Siglent probes on right now?  No glitch, nothing armed.

WHY: the owner moves the probes by hand; before a run that depends on them (`bl_pulse_check.py`: CH1 on VCAP as the
dip trigger, CH2 on the HOST -> CHIP UART line as the time reference) the rig, not the message, must say where they are.

HOW (the scope measures its own channels):
  1. as the scope was found: VDIV / coupling / offset / trigger / time base are printed, then CH1 500 mV/div (centre
     1.0 V) and CH2 1 V/div (centre 1.65 V) are set;
  2. levels with the TARGET OFF, then with the TARGET ON (bootloader wiring: BOOT0 high, BOOT1 low): a probe on VCAP
     reads about 0 V off and 1.2 V on (the core regulator); any other level = not on VCAP;
  3. UART test: the scope waits for a falling edge on CH2 (1.5 V, 20 us/div); one 0x7F goes out on the host line.
       CH2 on the host -> chip line  ->  the 0x7F: low 8.7 us (start bit), high 60.6 us (seven 1-bits), low 8.7 us
       CH2 on the chip -> host line  ->  the 0x79 reply: low 8.3 us, high 8.3 us, low 16.6 us, high 33 us
       CH2 elsewhere (nRST) or loose -> no edge, the scope does not trigger.
The scope is left as the other scripts leave it: AUTO, TDIV 200US, TRDL 0.

Run (from storage-sim):  /home/tdaly/.cwvenv/bin/python -u scope_probe_check.py
End state: target off, BOOT0 high, BOOT1 low, feed CUT.
"""
import os, time
os.environ.setdefault('S2_HP', '0'); os.environ.setdefault('S2_LP', '0')      # no glitch driver
import numpy as np, vxi11
import chipwhisperer as cw
import fpb_jg_dump as J
import bl_glitch_read as S

DIVS = 14.0

def wf(s, ch, vdiv, ofst):
    raw = s.ask_raw(('%s:WF? DAT2' % ch).encode()); i = raw.find(b'#')
    if i < 0: raise ValueError('%s:WF? returned no block: %r' % (ch, raw[:60]))
    L = int(chr(raw[i + 1])); n = int(raw[i + 2:i + 2 + L])
    return np.frombuffer(raw[i + 2 + L:i + 2 + L + n], dtype=np.int8).astype(float) * (vdiv / 25.0) - ofst

def levels(s):
    s.write('TDIV 100US'); s.write('TRDL 0'); s.write('TRMD AUTO'); time.sleep(0.8)
    y1 = wf(s, 'C1', 0.5, -1.0); y2 = wf(s, 'C2', 1.0, -1.65)
    f = lambda y: (float(np.median(y)), float(np.percentile(y, 5)), float(np.percentile(y, 95)))
    return f(y1), f(y2), len(y1)

def uart_test(s, ser, byte=b'\x7f'):
    s.write('TDIV 20US'); s.write('TRDL 0')
    s.write('C2:TRSL NEG'); s.write('TRSE EDGE,SR,C2,LT,OFF'); s.write('C2:TRLV 1.5V'); time.sleep(0.2)
    got = s.ask('C2:TRLV?').strip()
    s.write('TDIV 20US'); s.write('TRDL 0'); time.sleep(0.2)
    s.write('TRMD SINGLE'); time.sleep(0.2)
    ser.timeout = 0.2; ser.reset_input_buffer(); ser.write(byte); r = ser.read(8); time.sleep(0.3)
    stt = s.ask('TRMD?').strip()
    if not stt.endswith('STOP'):
        return None, r, stt, got
    y2 = wf(s, 'C2', 1.0, -1.65); n = len(y2); dt = 20e-6 * DIVS / n; t = (np.arange(n) - n // 2) * dt
    low = y2 < 1.65
    cr = [i for i in range(1, n) if low[i] != low[i - 1]]          # crossings: i = first sample at the new level
    if not cr: return [], r, stt, got
    i0 = cr[0]
    if not low[i0]:                                              # the record does not start with a falling edge
        return [('no falling edge first', 0.0)], r, stt, got
    bounds = cr + [n]; out = []                                  # [(level, duration us)] from the first falling edge
    for a, b in zip(bounds, bounds[1:]):
        out.append((('low' if low[a] else 'high'), (b - a) * dt * 1e6))
    return out, r, stt, got

def judge(segs):
    if segs is None: return 'NO EDGE on CH2: not on either UART line (still on nRST, or loose)'
    if not segs or segs[0][0] != 'low': return 'edges, but not a UART frame: %s' % (segs[:6],)
    (l0, d0), (l1, d1) = segs[0], segs[1] if len(segs) > 1 else ('-', 0.0)
    if 8.0 <= d0 <= 9.2 and 55.0 <= d1 <= 65.0: return 'HOST -> CHIP UART line (the 0x7F sent: start bit %.1f us, seven 1-bits %.1f us)' % (d0, d1)
    if 7.8 <= d0 <= 8.8 and 7.5 <= d1 <= 9.5 and len(segs) > 2 and 15.0 <= segs[2][1] <= 18.0: return 'CHIP -> HOST UART line (the 0x79 reply: start bit %.1f us, one 1-bit %.1f us, two 0-bits %.1f us)' % (d0, d1, segs[2][1])
    return 'a UART line, but not the shape expected here: %s' % (segs[:6],)

def main():
    S.setup()
    J.feed(cut=True); J.boot0(high=True); J.boot1(high=False)
    ser = J.ser_open(); ser.timeout = 0.3; ser.write_timeout = 0.5; S.ser = ser
    s = vxi11.Instrument(J.SIG_IP)
    print('[.] scope as found:', flush=True)
    for q in ('C1:VDIV?', 'C1:CPL?', 'C1:OFST?', 'C2:VDIV?', 'C2:CPL?', 'C2:OFST?', 'TRSE?', 'TRMD?', 'TDIV?'):
        try: print('    %-9s %s' % (q, s.ask(q).strip()), flush=True)
        except Exception as ex: print('    %-9s no answer (%s)' % (q, type(ex).__name__), flush=True)
    s.write('C1:TRA ON'); s.write('C1:VDIV 500MV'); s.write('C1:CPL D1M'); s.write('C1:OFST -1V')
    s.write('C2:TRA ON'); s.write('C2:VDIV 1V'); s.write('C2:CPL D1M'); s.write('C2:OFST -1.65V')
    S.scope.io.target_pwr = False; time.sleep(0.8)
    (a1, b1, c1), (a2, b2, c2), n = levels(s)
    print('[.] TARGET OFF:  CH1 %.2f V (5-95 %%: %.2f..%.2f)   CH2 %.2f V (5-95 %%: %.2f..%.2f)   [%d points]' % (a1, b1, c1, a2, b2, c2, n), flush=True)
    S.power_cycle()
    (a1, b1, c1), (a2, b2, c2), n = levels(s)
    print('[.] TARGET ON:   CH1 %.2f V (5-95 %%: %.2f..%.2f)   CH2 %.2f V (5-95 %%: %.2f..%.2f)' % (a1, b1, c1, a2, b2, c2), flush=True)
    if not S.sync():
        print('[!] the bootloader does not answer 0x7F - the UART test is still run (it needs only the host line)', flush=True)
    segs, r, stt, got = uart_test(s, ser)
    print('[.] UART test: 0x7F sent, FTDI read %s; scope %s (C2 falling 1.5 V: read back %s)' % (r.hex() or 'nothing', stt, got), flush=True)
    if segs:
        print('    CH2 from the first falling edge: %s' % ', '.join('%s %.1f us' % x for x in segs[:6]), flush=True)
    print('\n[=] CH1: %s' % ('ON VCAP (0 V off, %.2f V on)' % a1 if a1 > 1.0 and c1 - b1 < 0.15 else 'NOT on VCAP (reads %.2f V with the target on, spread %.2f V)' % (a1, c1 - b1)), flush=True)
    print('[=] CH2: %s' % judge(segs), flush=True)
    print('[=] bl_pulse_check.py %s' % ('can run: CH1 on VCAP and CH2 on the host -> chip line' if (a1 > 1.0 and c1 - b1 < 0.15 and segs and 'HOST' in judge(segs)) else 'CANNOT run as the probes are (it needs CH1 on VCAP and CH2 on the host -> chip UART line)'), flush=True)
    s.write('TDIV 200US'); s.write('TRDL 0'); s.write('TRMD AUTO')
    J.boot0(high=True); J.boot1(high=False); J.feed(cut=True)
    try: S.scope.io.target_pwr = False; ser.close(); S.scope.dis()
    except Exception as ex: print('[!] cleanup: %s %s' % (type(ex).__name__, ex), flush=True)

if __name__ == '__main__':
    main()
