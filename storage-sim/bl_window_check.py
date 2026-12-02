#!/usr/bin/env python
"""bl_window_check.py - NO GLITCH: the UART-side timing of the bootloader's Read-Memory refusal, TODAY, on THIS chip.
The method that gave October's window (la_measure.py + la_decode.py, uart_jitter.py; FINDINGS 2026-10-27 and
2026-10-29), on today's wiring. Run it before every stage-2 run (bl_glitch_read.py).

WHAT HAPPENS: power on with BOOT0 high / BOOT1 low from the Pico, 0x7F -> 0x79, then N times the Read Memory pair
0x11 0xEE (-> 1F 1F), each inside a capture of the logic analyzer (fx2lafw / sigrok, passive on the UART lines:
D0 = host -> chip, D1 = chip -> host). No glitch driver is switched on, nothing is armed. Only 0x7F and Read Memory
are sent. The analyzer is the measurement; the FTDI's own read is only noted (while the analyzer streams, the FTDI
often delivers nothing for a second or two - the wire shows the reply).

WHAT IS MEASURED PER EXCHANGE:
  T0       start bit of 0x11 on the host line               (October's time zero)
  TRIG     first rising edge of 0x11 = the end of its start bit: the edge the CW counts ext_offset from (CW tio1)
  EE_START start bit of 0xEE
  EE_STOP  last rising edge of 0xEE = the start of its stop bit;  EE_END = EE_STOP + one bit (bit length measured)
  NACK1    start bit of the first 0x1F  = the byte recv_addr4 sends right after its RDP check (ROM 0x1FFF2352)
  NACK2    start bit of the second 0x1F (the command loop's own NACK, ROM 0x1FFF1F00)
  TXBIT    the start-bit length of the chip's reply = the chip's transmit bit time

OCTOBER (three stock level-1 chips; FINDINGS 2026-10-29 "LIVE LA capture" and "Current best parameters"):
  pair ends 191.0 us after T0 (= 182.3 after TRIG); NACK starts 196.5 us after T0 (= 187.8 after TRIG);
  clean flips at ext 30026 / 30119 / 30259 / 30315 = 180.2-181.9 us after TRIG (166.67 MHz), REPEAT 6-7.

Run (from storage-sim):   /home/tdaly/.cwvenv/bin/python -u bl_window_check.py
Env: WC_N(40 exchanges)  WC_SR_HZ(16e6)  WC_WIN_US(430)  WC_ARM_WAIT(1.5 s between starting the analyzer and sending)
     WC_RESET(0; 1 = NRST pulse and a fresh 0x7F before every exchange)
End state: target off, BOOT0 high, BOOT1 low (the bootloader wiring), feed CUT.
"""
import os, sys, time, subprocess, statistics as st

os.environ.setdefault('S2_HP', '0'); os.environ.setdefault('S2_LP', '0')      # no glitch driver
import chipwhisperer as cw
import fpb_jg_dump as J
import bl_glitch_read as S

N = int(os.environ.get('WC_N', '40'))
SR = int(float(os.environ.get('WC_SR_HZ', '16e6')))
WIN_US = float(os.environ.get('WC_WIN_US', '430'))
SAMPLES = int(SR * WIN_US * 1e-6)
ARM_WAIT = float(os.environ.get('WC_ARM_WAIT', '1.5'))
RESET = os.environ.get('WC_RESET', '0') == '1'     # 1 = NRST pulse + fresh 0x7F before every exchange (a "fresh" bootloader)
CAP = '/tmp/bl_window_%d.csv' % os.getpid()
BIT = 1e6 / 115200.0                        # nominal bit 8.6806 us; one frame (start, 8 data, parity, stop) = 11 bits
OCT_END, OCT_NACK = 191.0, 196.5            # us after T0
OCT_WIN = (180.2, 181.9)                    # us after TRIG (ext_offset at 166.67 MHz)
CLK = float(os.environ.get('S2_CLKGEN', '166.67e6'))

def capture(ser):
    """One Read Memory exchange inside a capture that starts on the start bit of the command."""
    cmd = ['sigrok-cli', '--driver', 'fx2lafw', '--config', 'samplerate=%d' % SR, '--channels', 'D0,D1',
           '--triggers', 'D0=f', '--samples', str(SAMPLES), '-O', 'csv']
    with open(CAP, 'w') as f:
        p = subprocess.Popen(cmd, stdout=f, stderr=subprocess.PIPE)
        time.sleep(ARM_WAIT)
        ser.reset_input_buffer(); ser.write(b'\x11\xee'); r = ser.read(16)
        try:
            _, err = p.communicate(timeout=8)
        except subprocess.TimeoutExpired:
            p.kill(); _, err = p.communicate()
            return None, r, (err or b'').decode(errors='replace').strip()[-200:]
    return load(CAP), r, None

def load(path):
    rows = []
    with open(path) as f:
        for line in f:
            if line[:1] not in ('0', '1'): continue          # ';' comments and the "logic,logic" header
            a = line.strip().split(',')
            rows.append((int(a[0]), int(a[1])))
    return rows

def analyse(rows):
    """The edges of one exchange, in samples. None when the shape is not the clean pair -> two NACKs."""
    bit = BIT * 1e-6 * SR
    lo = lambda i: rows[i][0]
    hi = lambda i: rows[i][1]
    n = len(rows)
    T0 = next((i for i in range(0, n - 40) if all(lo(j) == 0 for j in range(i, i + 20))), None)
    if T0 is None: return None
    TRIG = next((i for i in range(T0, n) if lo(i) == 1), None)
    if TRIG is None or not (0.5 * bit < TRIG - T0 < 1.5 * bit): return None
    a, b = int(T0 + 9.5 * bit), int(T0 + 12.5 * bit)
    EE_START = next((i for i in range(a, min(b, n)) if lo(i) == 0 and lo(i - 1) == 1), None)
    if EE_START is None: return None
    a, b = int(EE_START + 9.5 * bit), int(EE_START + 11.3 * bit)
    EE_STOP = next((i for i in range(a, min(b, n)) if lo(i) == 1 and lo(i - 1) == 0), None)
    if EE_STOP is None: return None
    bmeas = (EE_STOP - EE_START) / 10.0                      # start bit to stop bit = 10 bits on the host line
    NACK1 = next((i for i in range(EE_STOP, n) if hi(i) == 0 and hi(i - 1) == 1), None)
    if NACK1 is None: return None
    TXBIT = next((i for i in range(NACK1, n) if hi(i) == 1), None)
    if TXBIT is None: return None
    NACK2 = next((i for i in range(int(NACK1 + 9 * bit), n) if hi(i) == 0 and hi(i - 1) == 1), None)
    more = (sum(1 for i in range(int(NACK2 + 9 * bit), n) if hi(i) == 0 and hi(i - 1) == 1) if NACK2 else None)
    return dict(T0=T0, TRIG=TRIG, EE_START=EE_START, EE_STOP=EE_STOP, EE_END=EE_STOP + bmeas, NACK1=NACK1, TXBIT=TXBIT,
                NACK2=NACK2, more=more, bit=bmeas)

def us(a, b, e):
    return None if a is None or b is None else (b - a) / SR * 1e6

def stats(vals, name, oct_us=None):
    v = [x for x in vals if x is not None]
    if not v:
        print('    %-36s not captured' % name); return None
    s = '    %-36s min %7.2f  median %7.2f  max %7.2f  stdev %.2f  (n=%d)' % (name, min(v), st.median(v), max(v), st.stdev(v) if len(v) > 1 else 0.0, len(v))
    if oct_us is not None:
        s += '   October %.1f  ->  %+.2f us' % (oct_us, st.median(v) - oct_us)
    print(s, flush=True)
    return st.median(v)

def main():
    global ARM_WAIT
    if os.environ.get('S2_HP', '1') != '0' or os.environ.get('S2_LP', '1') != '0':
        sys.exit('this check runs with the glitch drivers OFF (S2_HP=0 S2_LP=0)')
    S.setup()
    J.feed(cut=True); J.boot0(high=True); J.boot1(high=False)
    ser = J.ser_open(); ser.timeout = 0.4; ser.write_timeout = 0.5
    S.ser = ser                                              # bl_glitch_read.sync() works on its own global
    print('[.] window check, no glitch: %d exchanges, Read Memory only; analyzer %s @ %.1f MHz (%.0f ns per sample), %.0f us per capture' % (
        N, CAP, SR / 1e6, 1e9 / SR, WIN_US), flush=True)
    S.power_cycle()
    if not S.sync():
        print('[!] the bootloader does not answer 0x7F at power-on (BOOT0 high and BOOT1 low at the chip?) - stopping.', flush=True)
        J.feed(cut=True); S.scope.io.target_pwr = False; S.scope.dis(); return
    print('[+] bootloader in sync (0x7F -> 0x79)', flush=True)
    print('     #   FTDI   bit us   TRIG-T0   EE_STOP   EE_END   NACK1   NACK2   txbit    more   (us after TRIG)  | after T0: EE_END  NACK1', flush=True)
    keys = ('bit', 'TRIG_T0', 'EE_STOP', 'EE_END', 'NACK1', 'NACK2', 'TXBIT'); acc = {k: [] for k in keys}; extra = 0; ftdi_miss = 0; bad = 0; missed = 0
    for k in range(1, N + 1):
        if RESET:                                           # the bootloader restarted: is its refusal timed the same?
            setattr(S.scope.io, S.NRST, 'gpio_low'); time.sleep(0.02); setattr(S.scope.io, S.NRST, 'high_z'); time.sleep(0.25)
            ok = False
            for attempt in range(4):
                ser.timeout = 0.05; ser.reset_input_buffer(); ser.write(b'\x7f'); time.sleep(0.05); rr = ser.read(8)
                if 0x79 in rr: ok = True; break
                if not S.sync(fast=True): S.sync()
            if not ok:
                print('[.]   %d: no sync after the reset - exchange skipped' % k, flush=True); continue
        rows, r, err = capture(ser)
        if rows is None:
            print('[.]   %d: capture missed (%s) - analyzer arm wait raised to %.1f s' % (k, err or 'no start bit seen', ARM_WAIT * 1.5), flush=True)
            ARM_WAIT *= 1.5; missed += 1
            if not S.sync(fast=True): S.sync()
            continue
        e = analyse(rows)
        if e is None:
            bad += 1
            print('[.]   %d: NOT the clean pair -> two NACKs on the wire (%d samples, FTDI %s) - resync' % (k, len(rows), r.hex() or 'nothing'), flush=True)
            if not S.sync(fast=True): S.sync()
            continue
        if not r: ftdi_miss += 1
        usx = lambda a, b: us(e[a], e[b], e)
        acc['bit'].append(e['bit'] / SR * 1e6); acc['TRIG_T0'].append(usx('T0', 'TRIG'))
        for name in ('EE_STOP', 'EE_END', 'NACK1', 'NACK2', 'TXBIT'): acc[name].append(usx('NACK1', 'TXBIT') if name == 'TXBIT' else usx('TRIG', name))
        extra += 1 if (e['more'] or 0) else 0
        print('   %3d   %-4s  %6.2f   %7.2f   %7.2f  %7.2f  %7.2f  %7s  %6.2f  %5s                      |  %7.2f  %7.2f' % (
            k, r.hex() or '-', acc['bit'][-1], acc['TRIG_T0'][-1], acc['EE_STOP'][-1], acc['EE_END'][-1], acc['NACK1'][-1],
            '%.2f' % acc['NACK2'][-1] if acc['NACK2'][-1] is not None else '-', acc['TXBIT'][-1], e['more'] if e['more'] is not None else '?',
            usx('T0', 'EE_END') or 0, usx('T0', 'NACK1')), flush=True)
    print('\n[=] %d of %d exchanges captured cleanly on the wire (%d captures missed, %d without two NACKs -> resync); the FTDI itself delivered nothing on %d of the clean ones (the wire shows the reply)' % (
        len(acc['NACK1']), N, missed, bad, ftdi_miss), flush=True)
    if acc['bit']:
        print('[=] host line: bit %.3f us (%.0f baud);  TRIG is %.2f us after the start bit of 0x11' % (
            st.median(acc['bit']), 1e6 / st.median(acc['bit']), st.median(acc['TRIG_T0'])), flush=True)
    if acc['TXBIT']:
        print('[=] chip line: reply start bit %.3f us (%.0f baud);  the second NACK starts %.2f-%.2f us after the first' % (
            st.median(acc['TXBIT']), 1e6 / st.median(acc['TXBIT']), min(x - y for x, y in zip(acc['NACK2'], acc['NACK1']) if x is not None),
            max(x - y for x, y in zip(acc['NACK2'], acc['NACK1']) if x is not None)), flush=True)
    print('[.] time from TRIG (what ext_offset counts from):', flush=True)
    stats(acc['EE_STOP'], 'TRIG -> start of the 0xEE stop bit')
    e2 = stats(acc['EE_END'], 'TRIG -> end of the command pair', OCT_END - BIT)
    n1 = stats(acc['NACK1'], 'TRIG -> first NACK start bit', OCT_NACK - BIT)
    stats(acc['NACK2'], 'TRIG -> second NACK start bit')
    print('[.] time from T0 (October\'s convention):', flush=True)
    stats([x + t for x, t in zip(acc['EE_END'], acc['TRIG_T0'])], 'T0 -> end of the command pair', OCT_END)
    stats([x + t for x, t in zip(acc['NACK1'], acc['TRIG_T0'])], 'T0 -> first NACK start bit', OCT_NACK)
    if extra: print('[!] %d exchange(s) carried a third reply byte' % extra, flush=True)
    if n1 is None:
        print('[!] nothing to compare - no clean exchange', flush=True)
    else:
        d = (e2 if e2 is not None else 0) - (OCT_END - BIT); w0, w1 = OCT_WIN[0] + d, OCT_WIN[1] + d
        lo = min(OCT_WIN[0], w0) - 0.3; hi = max(OCT_WIN[1], w1) + 0.1
        print('\n[=] MEASURED: the command pair on the wire ends %+.2f us from October\'s place (median; stdev %.2f) - this is the stable marker the window is placed against.' % (d, st.stdev(acc['EE_END'])), flush=True)
        print('[=] MEASURED: the refusal\'s reply is NOT a marker: it starts anywhere between %.2f and %.2f us after TRIG (%d shots%s; October quoted 187.8).' % (
            min(acc['NACK1']), max(acc['NACK1']), len(acc['NACK1']), ', fresh bootloader after an NRST pulse for every shot' if RESET else ', no reset between shots'), flush=True)
        print('[=] So the analyzer confirms the reference and cannot see the check itself; where the check sits comes from October\'s LANDED flips:' , flush=True)
        print('    driver %.1f-%.1f us after TRIG, REPEAT 6-7, landed against this same command timing.' % OCT_WIN, flush=True)
        print('[=] Recommended for the stage-2 run: S2_MIN=%.1f S2_MAX=%.1f S2_WMIN=6 S2_WMAX=7  (October\'s window, moved by %+.2f and widened 0.3/0.1 us; ext %d-%d at %.2f MHz)' % (
            lo, hi, d, S.cycles(lo), S.cycles(hi), CLK / 1e6), flush=True)
    J.boot0(high=True); J.boot1(high=False); J.feed(cut=True)
    try: S.scope.io.target_pwr = False; ser.close(); S.scope.dis()
    except Exception as ex: print('[!] cleanup: %s %s' % (type(ex).__name__, ex), flush=True)

if __name__ == '__main__':
    main()
