#!/usr/bin/env python
"""flash_call.py - read the chip's flash with the chip's OWN copy routine, run from a small SRAM program with the
debugger fully disconnected. No glitch, no write to flash or the option bytes.

WHY THIS SHAPE (2026-12-01 23:00-23:20, all measured on the test chip's present state: debug port open at power-on):
  * the debugger's own reads of flash, system memory, OTP and the option bytes are refused;
  * code in SRAM cannot read them either, with the debugger attached or fully disconnected, in either boot row;
  * with the debugger attached - even only enabled, even only powered up - the CPU's own fetches from flash
    return all ones; so a routine cannot be single-stepped or run "under" the debugger;
  * with the debugger off, code that lives in flash reads flash, as the firmware always does.
  So: flashstub.S (storage-sim/flashstub) runs from SRAM and CALLS the firmware's memcpy once per job:
  0x080542B4 in the official Trezor One firmware 1.13.1 (storage-sim/trezor-1.13.1.bin, image at 0x08010000
  behind a 0x400-byte header): r0 = destination, r1 = source, r2 = bytes. Found in the disassembly by its shape
  (mov ip, r0; orr.w r3, r1, r0; ands.w r3, r3, #3; bne; subs r2, #64; bcc; unrolled ldr/str), 129 call sites.

THE RUN (run_jobs): the debugger loads the stub, a job table and the two-vector remap, then DISCONNECTS; an NRST
pulse from the glitcher starts the stub; the debugger reconnects and reads the buffers.
  flashstub memory: 0x20000000 vectors, 0x20000C00 the remap table {SP, start+1}, 0x20000C08 code,
  0x20001000 job table {src, dst, len} ended by len = 0, 0x20001800 MARK (0xD15EA5ED = every job tried),
  0x20002000-0x2001EFFF buffers. A job that faults gets 0xBAD0BAD0 in its dst word.

    import flash_call as C
    r = G.Rig(); r.open()                 # then a clean power-on with BOOT0 high, as for any land
    C.load_and_run(r, [(0x08008000, 0x20002000, 256), (0x1FFF7A10, 0x20002100, 12)])
"""
import os, time, struct
import fpb_jg_dump as J
import romstub_run as R

HERE = os.path.dirname(os.path.abspath(__file__))
STUB = os.path.join(HERE, 'flashstub', 'flashstub.bin')
FW = os.path.join(HERE, 'trezor-1.13.1.bin')
FW_ADDR, FW_HDR = 0x08010000, 0x400
MEMCPY = 0x080542B4
STUB_ADDR, JOBS, STATUS, MARK = 0x20000000, 0x20000800, 0x20000600, 0x200005F0     # 2026-12-02 00:55: moved below 0x20001000
BUF0, BUF_END = 0x20002000, 0x2001F000
REMAP = 0x20000C00
FP_CTRL, FP_REMAP, FP_COMP0, FP_COMP1 = 0xE0002000, 0xE0002004, 0xE0002008, 0xE000200C
MEMSET = 0x080530D4
RETURNED, FAULTED, DONE = 0xD0D0D0D0, 0xBAD0BAD0, 0xD15EA5ED
PATTERN = 0xCC

def put(addr, data):
    J._dev.write_mem(addr, data)

def get(addr, n):
    return bytes(J._dev.read_mem(addr, n))

def fw_bytes(addr, n):
    """What the firmware image file says is at flash address `addr' (None when it is outside the image)."""
    off = addr - FW_ADDR
    if off < 0 or off + n > os.path.getsize(FW):
        return None
    with open(FW, 'rb') as f:
        f.seek(off)
        return f.read(n)

def load_and_run(r, jobs, row='FLASH', wait=0.6, clear=None):
    """jobs: [(function, a0, a1, a2[, stack pointer]), ...]; the function address plain (Thumb bit added here);
    a 5th word, when non-zero, becomes the stack pointer for that call.
    row = 'FLASH' (BOOT0 low: the reset vectors come through the remap) or 'SRAM' (BOOT0 high).
    Returns {'status': [...per job...], 'mark': ..., 'read': (addr, n) -> bytes or None}."""
    d = J._dev
    put(STUB_ADDR, open(STUB, 'rb').read())
    table = b''.join(struct.pack('<IIIII', f | 1, a, b, c, sp) for f, a, b, c, *rest in jobs for sp in rest[:1] or [0]) + struct.pack('<IIIII', 0, 0, 0, 0, 0)
    put(JOBS, table)
    put(STATUS, bytes(4 * len(jobs)))
    d.set_mem32(MARK, 0)
    if clear: put(clear[0], bytes([PATTERN]) * clear[1])         # so that stale SRAM is never mistaken for a copy
    d.set_mem32(FP_REMAP, REMAP - 0x20000000)      # FP_REMAP holds the byte offset in SRAM
    d.set_mem32(FP_COMP0, 0x00000001)              # address 0x00000000: the stack pointer
    d.set_mem32(FP_COMP1, 0x00000005)              # address 0x00000004: the program counter
    d.set_mem32(FP_CTRL, 3)
    fpb = (d.get_mem32(FP_CTRL), d.get_mem32(FP_REMAP), d.get_mem32(FP_COMP0), d.get_mem32(FP_COMP1))
    r.boot0(high=(row == 'SRAM'))
    if not r.clear_debugen():
        raise RuntimeError('could not clear the debugger-enable bit')
    r.release()                                    # fully disconnected: the debug port is powered down
    time.sleep(0.2)
    r.nrst()                                       # NRST low 50 ms from the glitcher
    time.sleep(wait)
    if not R.swd_attach():
        raise RuntimeError('SWD does not reconnect after the run')
    d = J._dev
    st = list(struct.unpack('<%dI' % len(jobs), get(STATUS, 4 * len(jobs))))
    out = {'fpb': fpb, 'status': st, 'mark': d.get_mem32(MARK), 'read': {}}
    def read(addr, n):
        data = get(addr, n)
        return None if data == bytes([PATTERN]) * n else data
    out['read'] = read
    r.boot0(high=True)
    return out

def verdict(word):
    return 'RETURNED' if word == RETURNED else ('FAULTED' if word == FAULTED else 'not reached (0x%08x)' % word)

if __name__ == '__main__':
    import jg_3b_run as G
    r = G.Rig(); r.open()
    r.boot0(high=True); r.power(False); time.sleep(0.5); r.power(True); time.sleep(0.06)
    assert r.swd_poll(), 'SWD does not attach on a clean power-on'
    row = os.environ.get('ROW', 'FLASH')
    jobs = [(MEMSET, 0x20002200, 0x5A, 64),                 # 1: a routine of the firmware that only writes SRAM
            (MEMCPY, 0x20002300, 0x20002200, 32),           # 2: the firmware's memcpy, SRAM -> SRAM
            (MEMCPY, 0x20002320, FW_ADDR + FW_HDR, 16)]     # 3: memcpy from FLASH (the firmware's vector table)
    print('[.] %s-boot row, debugger disconnected during the run. Jobs: 1 memset of 64 SRAM bytes; 2 memcpy SRAM->SRAM 32 B; 3 memcpy flash 0x%08X -> SRAM, 16 B' % (row, FW_ADDR + FW_HDR), flush=True)
    out = load_and_run(r, jobs, row=row)
    print('[.] statuses: %s;  MARK 0x%08x (%s);  FPB as left: %s' % (' | '.join('%d %s' % (i + 1, verdict(w)) for i, w in enumerate(out['status'])), out['mark'], 'end of the table reached' if out['mark'] == DONE else 'end of the table NOT reached', ' '.join('0x%08x' % x for x in out['fpb'])), flush=True)
    b1 = out['read'](0x20002200, 64); b2 = out['read'](0x20002300, 32); b3 = out['read'](0x20002320, 16)
    print('    buffer 1 (memset): %s' % ('all 0x5A' if b1 == b'\x5a' * 64 else 'NOT filled: %s' % (b1[:16].hex(' ') if b1 else 'still the pattern')), flush=True)
    print('    buffer 2 (memcpy SRAM->SRAM): %s' % ('all 0x5A' if b2 == b'\x5a' * 32 else 'NOT copied: %s' % (b2[:16].hex(' ') if b2 else 'still the pattern')), flush=True)
    if b3 is None:
        print('    buffer 3 (memcpy from flash): still the pattern' + ('  -> the flash read did not happen' if out['status'][2] == RETURNED else ''), flush=True)
    else:
        ref = fw_bytes(FW_ADDR + FW_HDR, 16)
        print('    buffer 3 (memcpy from flash): %s  %s' % (b3.hex(' '), '= THE FIRMWARE FILE' if b3 == ref else '!= the firmware file, which says ' + ref.hex(' ')), flush=True)
    r.power(False); r.close()
