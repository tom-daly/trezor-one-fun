#!/usr/bin/env python
"""bl_glitch_read.py - STAGE 2 on this rig: the chip's own system bootloader, Read Memory, one glitch per shot.

THE SITUATION (2026-12-02 01:36, MEASURED): with BOOT0 high and BOOT1 low at power-on this chip starts its ROM
bootloader (v3.1) on USART1; Read Memory NACKs (0x1F). In the ROM dump the NACK comes from one software branch:
cmd_ReadMemory -> recv_addr4 -> rdp_is_active -> `cbnz r0` -> NACK (0x1FFF230A / 0x1FFF230E in the dump).

THE RECIPE THAT WORKS ON THIS CHIP (MEASURED 2026-12-02 11:37-12:06: 4000 shots, 5 clean reads started):
  clkgen 166.67 MHz (6 ns steps), enable_only, crowbar hp + lp, width 40, offset -45, REPEAT 6 (36 ns), window
  180.0-181.5 us after the UART trigger edge, **NRST pulse + fresh 0x7F before EVERY shot**.  October's analysis
  (FINDINGS 2026-10-30 21:30) says the same: clean flips at 180.5-181.2 us, REPEAT 6 = 14 of 18; REPEAT 7 and the
  times just above give the dirty classes.  Same-boot firing went cold in October (18k shots) and here (577 shots).
  After an NRST pulse the bootloader takes 0x7F only from ~100 ms on (none at 80 ms, all at 120 ms): S2_SETTLE 0.15 s.

WHAT IS DIFFERENT FROM OCTOBER: the trigger pin is CW tio1 (the UART RX line; it was tio3) and BOOT0 / BOOT1 come
from the Pico (they were tio1 / tio2).  The scope: October had it OFF VCAP; here CH1 is off VCAP since 11:10 (owner),
CH2 sits on the host -> chip UART line.  The window was re-measured on this chip first (bl_window_check.py).

THE SHOT: NRST, 0x7F -> 0x79, arm, send 0x11 0xEE, read the reply.  ACK (0x79) = the check was passed: the exchange is
finished with NO further glitch (address + checksum -> ACK; count + complement -> ACK, data - THIS ROM SENDS NO
CHECKSUM BYTE after the data: measured 12:13, the count-stage ACK + count+1 data frames, then the line idle).
THE DATA PHASE IS CAPTURED ON THE LOGIC ANALYZER (D1 = the chip's transmit line).  WHY: the chip sends at one of
about seven bauds per boot (115,100-120,300; MEASURED 11:05) while the FTDI receives at 115,200.  The five reads of
the 11:37 run each began with `4e 52 43 32 fa ff ff` ("NRC2", the NORCOW storage header) and each came back short to
the FTDI, and the script of that run kept 8 bytes.  Now the analyzer's bytes are the data; the FTDI's copy is only a
second witness; whatever arrives is saved (a short read as a shorter piece, or as bl_partial_*.txt).
Each flip is spent on the first address of the set not covered by saved pieces yet, so the run goes forward block by
block and a re-launch resumes where the set ends.

DIRTY CLASSES seen here (the check is disturbed, but not cleanly): a bare 79 then silence (REPEAT 7), `1f1f111179`,
the Get response `790b31...9279`, `791f1f`.  After an unexpected ACK the address stage is sent ONCE: the chip may sit
in another handler (a bare 79 + silence has the shape of the Extended Erase handler waiting for a page list; `FF FF`
as the first two bytes there is the global mass-erase code - our addresses never start with FF FF).

NEVER sent: Write, Erase, Extended Erase, the three Protect / Unprotect commands, Go.  (A glitch can still derail the
dispatch: mkesenheimer measures an accidental erase at up to 1 in 100,000 attempts.)

Run (from storage-sim):   ./livewrap.sh glitch-results/<date>_bl_glitch.log /home/tdaly/.cwvenv/bin/python -u bl_glitch_read.py
Env (all prefixed S2_, so they cannot collide with the names fpb_jg_dump.py reads at import): S2_SHOTS(4000)
     S2_MIN(180.0) S2_MAX(181.5) [us after the trigger edge]  S2_WMIN(6) S2_WMAX(6)  S2_CLKGEN(166.67e6)
     S2_ADDR(0x08008000) S2_N(256)  S2_BLOCKS(16: the set to read = BLOCKS consecutive N-byte blocks from ADDR)
     S2_MORE(16: unglitched follow-on reads after a flip, for as long as the chip keeps ACKing)
     S2_OVERLAP(16: each new read starts this many bytes inside the saved area, so every seam is read twice and
     compared; 'seam check ... IDENTICAL' / 'DIFFERENT' in the log)  S2_PLAN(list of addresses for the first flips, in
     order - e.g. S2_PLAN=0x08008100 re-reads a saved block first; the seam check then compares all 256 bytes;
     an address that gives no data is tried S2_PLAN_TRIES(2) times, then skipped)
     S2_HOT(list of ext cycle centres / ranges, or ranges in us, or any with a weight - see hot_list():
     "u180.50-180.62*16,u181.36-181.50*3" are the two spots of 2026-12-02 at any clkgen)
     S2_HOT_W(14: +- cycles around a centre) S2_HOT_SHARE(0.7: share of the shots fired in those zones; the rest anywhere
     in the window).  2026-12-02: the 9 clean flips of runs 3-6 lie in three spots, ext 30008-30015, 30094-30100 and
     30233-30248, each just below where the dirty events start (30027+, 30102+, 30222-30231)
     S2_STOP_BARE(1: end the run at the first bare-ACK event - the class the option-byte write came from)
     S2_RESET_EVERY(1: NRST pulse + fresh 0x7F before every shot; 0 = fire on the running session)  S2_SETTLE(0.15 s)
     S2_COOLDOWN(0.15 s after every shot, as October's G_COOLDOWN)
     S2_LA_SR(16e6) S2_LA_SAMPLES(700000: 43.75 ms) S2_LA_ARM(1.3 s between starting the analyzer and the count pair)
End state: target off, BOOT0 high, BOOT1 low (the bootloader wiring), feed CUT.
Tally a log:  /home/tdaly/.cwvenv/bin/python bl_run_tally.py <log>
"""
import os, sys, time, random, signal, glob, subprocess
import numpy as np
import chipwhisperer as cw
import fpb_jg_dump as J
import bl_entry_test as B

SHOTS = int(os.environ.get('S2_SHOTS', '4000'))
EXT_MIN = float(os.environ.get('S2_MIN', '180.0'))          # us after the trigger edge
EXT_MAX = float(os.environ.get('S2_MAX', '181.5'))
WMIN = int(os.environ.get('S2_WMIN', '6')); WMAX = int(os.environ.get('S2_WMAX', '6'))
CLKGEN = float(os.environ.get('S2_CLKGEN', '166.67e6'))
ADDR = int(os.environ.get('S2_ADDR', '0x08008000'), 0); N = int(os.environ.get('S2_N', '256'), 0)
HP = os.environ.get('S2_HP', '1') == '1'; LP = os.environ.get('S2_LP', '1') == '1'
BLOCKS = int(os.environ.get('S2_BLOCKS', '16'))      # the set to read: BLOCKS consecutive N-byte blocks from ADDR
STOP_BARE = int(os.environ.get('S2_STOP_BARE', '1'))       # 1 = end the run at the first bare-ACK event (2026-12-02: that class comes from option-byte handlers)
OVERLAP = int(os.environ.get('S2_OVERLAP', '16'))      # each new read starts this many bytes inside the saved area: every seam is read twice
PLAN = [int(x, 0) for x in os.environ.get('S2_PLAN', '').split(',') if x.strip()]   # addresses for the first flips, in order (e.g. re-reads)
PLAN_TRIES = int(os.environ.get('S2_PLAN_TRIES', '2'))       # flips without data allowed per plan entry before it is skipped
SEAMS = []                                            # (address, bytes compared, identical?) of every seam check
HOT_SPEC = [x.strip() for x in os.environ.get('S2_HOT', '').split(',') if x.strip()]   # see hot_list()
HOT_W = int(os.environ.get('S2_HOT_W', '14'))         # ... +- this many cycles is a hot zone
HOT_SHARE = float(os.environ.get('S2_HOT_SHARE', '0.7'))   # share of the shots fired in the hot zones (the rest: anywhere in the window)
MORE = int(os.environ.get('S2_MORE', '16'))          # unglitched follow-on reads after a flip
RESET_EVERY = int(os.environ.get('S2_RESET_EVERY', '1'))     # 1 = a fresh bootloader for every shot
SETTLE = float(os.environ.get('S2_SETTLE', '0.15'))         # s between NRST release and 0x7F (ready from ~100 ms on)
COOLDOWN = float(os.environ.get('S2_COOLDOWN', '0.15'))     # s after every shot (October's G_COOLDOWN)
LA_SR = int(os.environ.get('S2_LA_SR', '16000000'))
LA_SAMPLES = int(os.environ.get('S2_LA_SAMPLES', '700000'))        # 43.75 ms at 16 MHz: 258 frames take 24-26 ms
LA_ARM = float(os.environ.get('S2_LA_ARM', '1.3'))                 # s between starting the analyzer and the count pair
STAMP = time.strftime('%Y%m%d_%H%M%S')
END = ADDR + BLOCKS * N
NRST = 'tio4'
try: signal.signal(signal.SIGINT, signal.default_int_handler)
except Exception: pass

scope = None; ser = None

def hot_list(spec):
    """The ext values the hot shots are drawn from.  Each S2_HOT entry is a centre ("30097": +- S2_HOT_W cycles), a
    range ("30094-30100"), a range in MICROSECONDS ("u180.50-180.62": the same at any clkgen), or any of these
    with a weight ("*16", in sixteenths; no weight = 16).  Cycle numbers are clkgen-dependent: the 13:58 scan fired
    uniform by accident because its cycle-number zones fell below the window at the other clkgen frequencies."""
    out = []; zones = []
    for part in spec:
        w = 16.0
        if '*' in part: part, w = part.split('*'); w = float(w)
        if part[:1] in ('u', 'U'):                     # microseconds after the trigger edge: "u180.50-180.62"
            part = part[1:]
            a, b = (part.split('-') + [None])[:2]
            rng = range(cycles(float(a)), cycles(float(b if b else a)) + 1)
        elif '-' in part:
            a, b = part.split('-'); rng = range(int(a, 0), int(b, 0) + 1)
        else:
            c = int(part, 0); rng = range(c - HOT_W, c + HOT_W + 1)
        vals = [x for x in rng if cycles(EXT_MIN) <= x <= cycles(EXT_MAX)]
        out += vals * max(1, int(round(w)))
        if vals: zones.append((vals[0], vals[-1], w / 16.0))
    return out, zones

def cycles(us):
    return int(round(us * 1e-6 * CLKGEN))

def setup():
    global scope, ser
    scope = cw.scope(); scope.clock.clkgen_freq = CLKGEN          # clkgen FIRST
    for _ in range(30):
        if scope.clock.adc_locked: break
        time.sleep(0.2)
    try: scope.clock.adc_src = 'clkgen_x1'; scope.clock.reset_adc(); time.sleep(0.3)
    except Exception: pass
    scope.adc.samples = 24400; scope.adc.offset = 0; scope.adc.basic_mode = 'rising_edge'; scope.adc.decimate = 10; scope.adc.timeout = 0.05
    g = scope.glitch
    g.clk_src = 'clkgen'; g.output = 'enable_only'; g.trigger_src = 'ext_single'
    g.width = 40; g.offset = -45
    scope.io.glitch_lp = False; scope.io.glitch_hp = False
    if LP: scope.io.glitch_lp = True
    if HP: scope.io.glitch_hp = True
    scope.trigger.triggers = 'tio1'
    for t in ('tio1', 'tio2', 'tio3', NRST): setattr(scope.io, t, 'high_z')
    print('[.] rig: clkgen %.2f MHz (%.1f ns steps), enable_only, glitch_lp %s, glitch_hp %s, trigger tio1 (the UART RX line), rising edge' % (
        CLKGEN / 1e6, 1e9 / CLKGEN, LP, HP), flush=True)

def power_cycle():
    setattr(scope.io, NRST, 'high_z'); scope.io.target_pwr = False; time.sleep(0.5)
    if LP: scope.io.glitch_lp = False; scope.io.glitch_lp = True       # re-latch the drivers after a power event
    if HP: scope.io.glitch_hp = False; scope.io.glitch_hp = True
    scope.io.target_pwr = True; time.sleep(0.25)

def sync(fast=False):
    """0x7F -> 0x79. fast = NRST pulse first (the ROM runs again: BOOT0 high, BOOT1 low, no debugger)."""
    ser.timeout = 0.01
    for attempt in range(8):
        if attempt == 1 and fast:
            setattr(scope.io, NRST, 'gpio_low'); time.sleep(0.02); setattr(scope.io, NRST, 'high_z'); time.sleep(0.25)
        elif attempt > (1 if fast else 3):
            power_cycle()
        ser.reset_input_buffer(); ser.write(b'\x7f'); time.sleep(0.02)
        r = ser.read(8)
        if 0x79 in r: return True
        time.sleep(0.04)
    return False

def fresh_sync():
    """A FRESH bootloader for the shot: NRST pulse, wait, then 0x7F -> 0x79.  False = the bootloader did not answer."""
    setattr(scope.io, NRST, 'gpio_low'); time.sleep(0.02); setattr(scope.io, NRST, 'high_z'); time.sleep(SETTLE)
    ser.timeout = 0.05
    for attempt in range(4):
        ser.reset_input_buffer(); ser.write(b'\x7f'); r = ser.read(8)
        if 0x79 in r: return True
        time.sleep(0.05)
    return False

# ---- the chip's transmit line on the logic analyzer (D1 = PA9 -> FTDI RX) -----------------------------------
def la_start(tag):
    """Start a capture of D1 that begins on the NEXT start bit the chip sends. Returns the process (.la_path, .la_fh)."""
    path = 'glitch-results/bl_tx_%s_%s.csv' % (STAMP, tag)
    f = open(path, 'w')
    p = subprocess.Popen(['sigrok-cli', '--driver', 'fx2lafw', '--config', 'samplerate=%d' % LA_SR, '--channels', 'D1',
                          '--triggers', 'D1=f', '--samples', str(LA_SAMPLES), '-O', 'csv'], stdout=f, stderr=subprocess.PIPE)
    p.la_path = path; p.la_fh = f
    return p

def la_wait(p, timeout=10):
    """Wait for the capture; returns the level per sample (numpy int8 array) or None."""
    try:
        _, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill(); p.communicate(); return None
    p.la_fh.close()
    try:
        with open(p.la_path) as f: lines = f.read().split('\n')
    except Exception: return None
    body = [x for x in lines[4:] if x.strip() and x[:1] in '01']        # 3 comment lines + the "logic" header
    return np.array([int(x) for x in body], dtype=np.int8) if body else None

def la_decode(lv):
    """UART frames (8 data bits, even parity, 1 stop) from the level-per-sample array. The first frame of every
    bootloader reply is an ACK or a NACK, both with data bit 0 = 1, so the run of zeros that opens the capture is
    exactly one start bit = the bit time. Returns (bytes, parity-error flags, bit_us, frame spacings in bits)."""
    if lv is None or len(lv) < 100 or lv[0] != 0: return [], [], 0.0, []
    z = np.where(lv != 0)[0]
    bit = int(z[0])                                   # the start bit's length in samples
    if bit < 20: return [], [], 0.0, []
    out = []; flags = []; starts = []; s = 0; n = len(lv)
    while True:
        nz = np.where(lv[s:] == 0)[0]
        if not len(nz): break
        i = s + int(nz[0])
        if i + int(11.5 * bit) >= n: break            # the frame would run past the end of the capture
        if lv[i + bit // 2] != 0:                     # a spike, not a start bit
            s = i + 1; continue
        starts.append(i)
        vals = [int(lv[i + int((b + 1.5) * bit)]) for b in range(10)]     # 8 data bits, the parity bit, the stop bit
        data = 0
        for b in range(8): data |= vals[b] << b
        flags.append(0 if (bin(data).count('1') + vals[8]) % 2 == 0 else 1)
        out.append(data)
        s = i + int(10.5 * bit)
        while s < n and lv[s] == 0: s += 1            # past the stop bit, to the next falling edge
    sp = [round((b - a) / bit, 2) for a, b in zip(starts, starts[1:])]
    return out, flags, bit * 1e6 / LA_SR, sp

def xor(d):
    cs = 0
    for b in d: cs ^= b
    return cs

def complete_read(addr, nbytes, tag='read'):
    """The command was ACKed: address + checksum, then count + complement, then the data (no checksum byte follows:
    measured 2026-12-02 12:13 on this ROM - the count-stage ACK, count+1 data frames, then the line idle).
    The data phase is captured on the analyzer (it follows the chip's baud); the FTDI's copy is the second witness.
    Returns (data, None) for a complete read whose checksum matches; (prefix, 'PARTIAL ...') when the chip sent a
    beginning of the data and stopped (the prefix is cut at the first frame with a parity error); (None, note) when
    nothing usable came.  Every failed read leaves glitch-results/bl_partial_<stamp>_<tag>.txt and the analyzer's
    raw capture glitch-results/bl_tx_<stamp>_<tag>.csv."""
    ser.timeout = 0.4
    ab = addr.to_bytes(4, 'big')
    ser.reset_input_buffer(); ser.write(ab + bytes([ab[0] ^ ab[1] ^ ab[2] ^ ab[3]]))
    r = ser.read(8)
    if not r or r[0] != 0x79: return None, 'address stage refused (%s)' % (r.hex() if r else 'nothing')
    p = la_start(tag)                      # begins on the next start bit = the count-stage ACK
    time.sleep(LA_ARM)                     # the bootloader waits for the count pair as long as it takes (no time-out)
    ser.reset_input_buffer()
    n1 = nbytes - 1
    ser.write(bytes([n1, n1 ^ 0xFF]))
    r = ser.read(nbytes + 16)
    data, flags, bit, sp = la_decode(la_wait(p))
    if data and 1 in flags: data = data[:flags.index(1)]          # keep the part before the first bad frame
    # THIS ROM SENDS NO CHECKSUM BYTE after the data (MEASURED 2026-12-02 12:13: ACK + 256 frames, then the line idle
    # for 18 ms; and the code, 0x1FFF2006-0x1FFF201E: count+1 bytes straight from the address, then back to the loop).
    # So a complete answer is the count-stage ACK followed by exactly nbytes data frames.
    ftdi = None
    if len(r) >= nbytes + 1 and r[0] == 0x79:
        ftdi = bytes(r[1:1 + nbytes])
    if data and data[0] == 0x79:
        pay = bytes(data[1:])
        if len(pay) >= nbytes:
            if len(pay) > nbytes:
                print('    note: %d frames followed the data after the %d expected ones (first %02x)' % (len(pay) - nbytes, nbytes, pay[nbytes]), flush=True)
            print('    complete on the analyzer: %d frames = the count-stage ACK + %d data, bit %.3f us (%.0f baud), frame spacing %s bits; the FTDI got %d bytes%s' % (
                len(data), nbytes, bit, 1e6 / bit if bit else 0, sorted(set(sp)), len(r), ' and agrees' if ftdi == pay[:nbytes] else (' but DISAGREES' if ftdi else ' but no complete copy')), flush=True)
            return pay[:nbytes], None
        if len(pay) >= 8:
            return pay, 'PARTIAL: the chip sent %d of %d data bytes and stopped (analyzer, bit %.3f us, %d frames with a parity error cut off); the FTDI got %d bytes' % (
                len(pay), nbytes, bit, sum(flags), len(r))
    if ftdi:
        print('    complete on the FTDI (%d bytes); the analyzer %s' % (len(ftdi), 'saw nothing' if not data else 'saw only %d frames' % len(data)), flush=True)
        return ftdi, None
    note = 'read not completed: analyzer %s; FTDI %d bytes' % (
        ('%d frames from the count-stage ACK, bit %.3f us, first %s' % (len(data), bit, bytes(data[:8]).hex(' '))) if data else 'no frames', len(r))
    try:
        with open('glitch-results/bl_partial_%s_%s.txt' % (STAMP, tag), 'w') as f:
            f.write('address 0x%08X, %d bytes asked\nanalyzer: %s\nFTDI: %s\n' % (addr, nbytes, bytes(data).hex(), r.hex()))
    except Exception as ex: print('[!] partial file: %s %s' % (type(ex).__name__, ex), flush=True)
    return None, note

def pieces_full():
    """Saved pieces: [(address, bytes, file)] sorted by address, from every bl_read_*_<addr>.bin file."""
    out = []
    for q in glob.glob('glitch-results/bl_read_*.bin'):
        b = os.path.basename(q)[:-4]
        try: out.append((int(b[-8:], 16), open(q, 'rb').read(), q))
        except ValueError: pass
    return sorted(out)

def pieces():
    return [(a, len(d)) for a, d, q in pieces_full()]

def nxt():
    """The first address of the set that no saved piece covers."""
    pos = ADDR
    for a, n in pieces():
        if a > pos: break
        if a + n > pos: pos = a + n
    return min(pos, END)

def assembled():
    """The saved pieces joined in address order from ADDR, each overlapping the one before where it does.
    Returns (image, covered up to).  Stops at the first gap."""
    img = b''; pos = ADDR
    for a, d, q in sorted(pieces_full(), key=lambda t: (t[0], -len(t[1]))):
        if a > pos: break                       # a gap: nothing beyond it counts yet
        if a + len(d) <= pos: continue          # adds nothing
        if a < pos: img += d[pos - a:]          # the overlap is checked by seam(), not here
        else: img += d
        pos = max(pos, a + len(d))
    return img, pos

def nxt():
    """The first address of the set that no saved piece covers (END when the set is complete)."""
    return min(assembled()[1], END)

def next_target():
    """Where the next flip reads: the first uncovered address, backed up by OVERLAP bytes into the saved area."""
    p = nxt()
    return max(ADDR, p - OVERLAP) if p < END else p

def seam(addr, data):
    """Compare the part of a read that lies inside the already saved area with the saved copy."""
    img, pos = assembled()
    off = addr - ADDR
    if off < 0 or off >= len(img): return None
    k = min(len(img) - off, len(data))
    a, b = img[off:off + k], data[:k]
    diff = [j for j in range(k) if a[j] != b[j]]
    SEAMS.append((addr, k, not diff))
    print('    seam check: %d of these %d bytes were read before; %s' % (
        k, len(data), 'IDENTICAL this time' if not diff else 'DIFFERENT now at %d byte(s), the first at 0x%08X (saved %02x, now %02x)' % (
            len(diff), addr + diff[0], a[diff[0]], b[diff[0]])), flush=True)
    return not diff

def save(addr, data, shot_no, ext, rep, kind):
    fp = 'glitch-results/bl_read_%s_%08X.bin' % (time.strftime('%Y%m%d_%H%M%S'), addr)      # the time of the read: a re-read never overwrites
    with open(fp, 'wb') as f: f.write(data)
    print('[***] %s: shot %d, ext %d (%.3f us), REPEAT %d: %d bytes from 0x%08X, checksum %02x; not-FF %d; head %s -> %s' % (
        kind, shot_no, ext, ext / (CLKGEN / 1e6), rep, len(data), addr, xor(data), sum(1 for b in data if b != 0xFF), data[:16].hex(' '), fp), flush=True)

def reconnect():
    """The ChipWhisperer or the FTDI dropped off USB (2026-12-02 13:50: LIBUSB_ERROR_NO_DEVICE in the middle of a run;
    the CW was back by itself after 2 minutes).  Wait for both, set the rig up from scratch, power-cycle the target.
    Nothing is armed in between: setup() re-initialises the glitch module before any byte goes out."""
    global scope, ser
    try: ser.close()
    except Exception: pass
    try: scope.dis()
    except Exception: pass
    for attempt in range(37):                      # up to 3 minutes
        time.sleep(5)
        try:
            setup()
            ser = J.ser_open(); ser.timeout = 0.4; ser.write_timeout = 0.5
            power_cycle()                          # also re-latches the glitch drivers
            J.boot0(high=True); J.boot1(high=False)
            print('[+] rig back after %d s (try %d)' % (5 * (attempt + 1), attempt + 1), flush=True)
            return True
        except Exception as e:
            print('[.] waiting for the rig (%d s): %s' % (5 * (attempt + 1), type(e).__name__), flush=True)
    return False

def shot(ext, rep):
    scope.glitch.ext_offset = ext; scope.glitch.repeat = rep
    scope.arm(); ser.timeout = 0.4; ser.reset_input_buffer()
    ser.write(b'\x11\xee')
    r = ser.read(1); ser.timeout = 0.03; r += ser.read(31)      # the first byte, then whatever follows within 30 ms
    try: scope.capture()                  # just to close the arm (True = it timed out, i.e. no trigger)
    except Exception: pass
    try: scope.io.vglitch_reset()
    except Exception: pass
    # Only a reply that BEGINS with the ACK is a flip.  `1f 1f 11 11 79` and the like are dirty events (the command
    # was refused, something else followed); run 11 sent address stages to a bootloader that had merely NACKed
    # and let two such events "use up" a planned address.
    if r[:1] == b'\x79': return 'ACK', r
    if r: return 'nack', r
    return 'dead', r

def main():
    global ser
    setup()
    J.feed(cut=True); J.boot0(high=True); J.boot1(high=False)
    ser = J.ser_open(); ser.timeout = 0.4; ser.write_timeout = 0.5
    lo, hi = cycles(EXT_MIN), cycles(EXT_MAX)
    print('[.] stage 2: %d shots; window %.1f-%.1f us after the trigger edge = ext %d-%d cycles (%.0f ns steps); REPEAT %d-%d (%.0f-%.0f ns)' % (
        SHOTS, EXT_MIN, EXT_MAX, lo, hi, 1e9 / CLKGEN, WMIN, WMAX, WMIN * 1e9 / CLKGEN, WMAX * 1e9 / CLKGEN), flush=True)
    print('[.] %s; settle %.2f s after NRST, cooldown %.2f s after each shot; the data phase is captured on the analyzer (D1, %.0f MHz)' % (
        'NRST pulse + fresh 0x7F before EVERY shot' if RESET_EVERY else 'NO reset between shots: firing on the running session (went cold in October)', SETTLE, COOLDOWN, LA_SR / 1e6), flush=True)
    print('[.] to read: 0x%08X .. 0x%08X (%d blocks of %d). Saved so far: %d piece(s) covering 0x%08X .. 0x%08X -> next read at 0x%08X%s' % (
        ADDR, END - 1, BLOCKS, N, len(pieces_full()), ADDR, nxt() - 1, next_target(),
        ('; plan for the first flips: %s' % ', '.join('0x%08X' % a for a in PLAN)) if PLAN else ''), flush=True)
    pi = [0]; pfail = [0]
    power_cycle()
    if not sync():
        print('[!] the bootloader does not answer 0x7F at power-on (BOOT0 high and BOOT1 low at the chip?) - stopping.', flush=True)
        scope.io.target_pwr = False; scope.dis(); return
    print('[+] bootloader in sync (0x7F -> 0x79)', flush=True)
    exts = list(range(lo, hi + 1)); random.shuffle(exts)
    hot, zones = hot_list(HOT_SPEC)
    if hot:
        print('[.] hot zones (ext cycles, weight): %s; %.0f %% of the shots go there, the rest anywhere in %d-%d' % (
            ', '.join('%d-%d x%g' % z for z in zones), 100 * HOT_SHARE, lo, hi), flush=True)
    stats = {'nack': 0, 'ACK': 0, 'dead': 0}; hits = 0; data_ok = 0; t0 = time.monotonic(); passes = 0; nofresh = 0; nhot = 0
    try:
        for i in range(1, SHOTS + 1):
            try:
                if nxt() >= END and pi[0] >= len(PLAN):   # the plan runs first; only then is a covered set the end
                    print('[=] every byte of the set is read and the plan is used up - stopping', flush=True); break
                if RESET_EVERY and not fresh_sync():
                    nofresh += 1
                    print('[.] shot %d: no fresh bootloader after the NRST pulse -> full resync' % i, flush=True)
                    if not sync(fast=True): sync()
                if (i - 1) % len(exts) == 0:
                    if i > 1: passes += 1; random.shuffle(exts)
                if hot and random.random() < HOT_SHARE:
                    ext = random.choice(hot); nhot += 1
                else:
                    ext = exts[(i - 1) % len(exts)]
                rep = random.randint(WMIN, WMAX)
                v, r = shot(ext, rep)
                stats[v] += 1
                if v == 'ACK':
                    # ONE send only for the address stage (see the dirty classes in the docstring).
                    planned = pi[0] < len(PLAN)
                    target = PLAN[pi[0]] if planned else next_target()
                    data, note = complete_read(target, N, 'shot%d' % i)
                    if data:
                        hits += 1
                        if planned: pi[0] += 1; pfail[0] = 0           # a plan entry is spent only by a read that delivered data
                                                         # (run 5 lost both planned re-reads to two dirty events)
                        seam(target, data)
                        save(target, data, i, ext, rep, 'READ' if note is None else 'PARTIAL READ')
                        if note: print('    %s' % note, flush=True)
                        print('    saved up to 0x%08X of 0x%08X%s' % (nxt(), END - 1, '' if nxt() < END else ' - THE WHOLE SET IS READ'), flush=True)
                        more = 0                         # unglitched follow-on reads: does one flip open the way for the rest?
                        while more < MORE and nxt() < END:
                            more += 1
                            ser.timeout = 0.4; ser.reset_input_buffer(); ser.write(b'\x11\xee'); rr = ser.read(32)
                            if not rr or 0x79 not in rr:
                                print('    follow-on %d: the command %s without a glitch' % (more, 'REFUSED (%s)' % rr.hex() if rr else 'UNANSWERED'), flush=True); break
                            a2 = next_target()
                            d2, n2 = complete_read(a2, N, 's%d_follow%d' % (i, more))
                            if d2 is None: print('    follow-on %d: %s' % (more, n2), flush=True); break
                            seam(a2, d2)
                            save(a2, d2, i, ext, rep, 'follow-on %d' % more + ('' if n2 is None else ' (partial)'))
                            print('    saved up to 0x%08X of 0x%08X%s' % (nxt(), END - 1, '' if nxt() < END else ' - THE WHOLE SET IS READ'), flush=True)
                        data_ok += 1
                    else:
                        print('[+] ACK without data at shot %d, ext %d (%.3f us), REPEAT %d: %s (reply %s)' % (i, ext, ext / (CLKGEN / 1e6), rep, note, r.hex()), flush=True)
                        if planned:                            # a refused address must not eat every flip: skip the entry after PLAN_TRIES
                            pfail[0] += 1
                            if pfail[0] >= PLAN_TRIES:
                                print('    plan entry 0x%08X given up after %d flips without data - next entry' % (target, pfail[0]), flush=True)
                                pi[0] += 1; pfail[0] = 0
                    if data is None and STOP_BARE and r == b'\x79':   # the 2026-12-02 accident class (9 of 9 at 42 ns): do not go on with this setting
                                                     # (a clean flip's first reply is a bare 0x79 too: only when NO data followed)
                        print('[!] bare ACK then silence - an option-byte handler may have run. Ending the run here (S2_STOP_BARE=1): run opt_check.py now.', flush=True)
                        if not sync(fast=True): sync()
                        break
                    if not sync(fast=True): sync()
                elif v == 'nack' and r != b'\x1f\x1f':
                    print('[.] dirty reply %s at shot %d, ext %d (%.3f us), REPEAT %d' % (r.hex(), i, ext, ext / (CLKGEN / 1e6), rep), flush=True)
                elif v == 'dead':
                    print('[.] shot %d: no answer (ext %d, REPEAT %d) -> resync' % (i, ext, rep), flush=True)
                    if RESET_EVERY: nofresh += 1
                    if not sync(fast=True): sync()
                time.sleep(COOLDOWN)
                if i % 20 == 0:
                    el = time.monotonic() - t0
                    print('[soak] %d shots in %.1f min (%.2f/s); %s; reads with data %d; saved up to 0x%08X; seam checks %d (%d identical); passes %d; in hot zones %d; resyncs %d' % (
                        i, el / 60, i / el, stats, data_ok, nxt(), len(SEAMS), sum(1 for x in SEAMS if x[2]), passes, nhot, nofresh), flush=True)
            except Exception as e:
                print('[!] shot %d: %s: %s' % (i, type(e).__name__, str(e)[:160]), flush=True)
                print('[!] the rig dropped - trying to get it back', flush=True)
                if not reconnect():
                    print('[!] the rig did not come back within 3 minutes - stopping', flush=True); break
                if not sync():
                    print('[!] the bootloader does not answer after reconnecting - stopping', flush=True); break
                continue
    except KeyboardInterrupt:
        print('\n[.] interrupted', flush=True)
    el = time.monotonic() - t0
    print('[=] STAGE 2 ENDED: %d shots in %.1f min; %s; reads with data %d; saved up to 0x%08X of 0x%08X; seam checks %d (%d identical); resyncs %d' % (
        sum(stats.values()), el / 60, stats, data_ok, nxt(), END - 1, len(SEAMS), sum(1 for x in SEAMS if x[2]), nofresh), flush=True)
    for a, k, same in SEAMS:
        print('    seam 0x%08X: %d bytes read before, %s' % (a, k, 'identical' if same else 'DIFFERENT'), flush=True)
    print('[.] run opt_check.py now (option register after this run): about 1 unintended option-byte write in 19,200 shots on 2026-12-02', flush=True)
    J.boot0(high=True); J.boot1(high=False); J.feed(cut=True)
    try: scope.io.glitch_lp = False; scope.io.glitch_hp = False; scope.io.target_pwr = False; ser.close(); scope.dis()
    except Exception as e: print('[!] cleanup: %s %s' % (type(e).__name__, e), flush=True)

if __name__ == '__main__':
    main()
