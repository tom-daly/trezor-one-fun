#!/usr/bin/env python
"""chip_look.py - READ-ONLY look at the chip in the socket over SWD (an UNPROTECTED chip: RDP level 0).
No glitch, no write, no erase.  For a chip at RDP 0 nothing has to be glitched: the debugger reads
everything directly, and the bootloader would answer Read Memory without a glitch too.

WHAT IT DOES: power on in the flash row (BOOT0 low, BOOT1 low), attach the debugger, read
  - FLASH_OPTCR (the option register) and DBGMCU_IDCODE,
  - the vector table at 0x08000000 (256 B) and the firmware header at 0x08010000 (256 B),
  - the two 16 KB storage sectors 0x08008000 and 0x0800C000 (every byte; reported: magic, version,
    first item offset, how many bytes are not FF, where the not-FF bytes end),
  - OTP 0x1FFF7800..0x1FFF7A0F (528 B), UID 0x1FFF7A10 (12 B), the option bytes at 0x1FFFC000 (16 B),
and saves them under chips/<NAME>/look/.  The firmware proper is NOT read here (a separate run).

Run (from storage-sim):   NAME=chip-4 /home/tdaly/.cwvenv/bin/python -u chip_look.py
End state: target off, BOOT0 high, BOOT1 low, feed CUT.
"""
import os, sys, time, struct
import jg_3b_run as G
import romstub_run as R
import fpb_jg_dump as J

NAME = os.environ.get('NAME', 'chip-4')
OUT = os.path.join('chips', NAME, 'look')

def rd(d, addr, n):
    return bytes(d.read_mem(addr, n))

def main():
    os.makedirs(OUT, exist_ok=True)
    r = G.Rig(); r.open()
    J.boot0(high=False); J.boot1(high=False); J.feed(cut=True)
    r.power(False); time.sleep(0.6); r.power(True); time.sleep(0.12)
    if not R.swd_attach():
        print('[!] SWD does not attach at power-on: the chip is not at RDP level 0 (or not powered) - nothing read.', flush=True)
        r.power(False); r.close(); return
    d = J._dev
    try:
        d.set_mem32(0x40023830, d.get_mem32(0x40023830) | 3); d.set_mem32(0x40023844, d.get_mem32(0x40023844) | 0x4001); time.sleep(0.01)
    except Exception as e:
        print('[.] clock enables: %s %s' % (type(e).__name__, e), flush=True)
    saved = {}
    def get(name, addr, n):
        try:
            b = rd(d, addr, n)
        except Exception as e:
            print('[.] %-34s 0x%08X refused (%s)' % (name, addr, type(e).__name__), flush=True)
            try: R.swd_attach()
            except Exception: pass
            return None
        with open(os.path.join(OUT, '%s_%08X.bin' % (name, addr)), 'wb') as f: f.write(b)
        saved[name] = b
        return b
    opt = d.get_mem32(G.OPTCR)
    rdp = (opt >> 8) & 0xFF
    print('[=] FLASH_OPTCR 0x%08X: RDP byte 0x%02X -> %s; WRP bits 0x%03X (1 = that sector is write-protected); low byte 0x%02X' % (
        opt, rdp, {0xAA: 'RDP LEVEL 0 (unprotected)', 0xCC: 'RDP LEVEL 2'}.get(rdp, 'level 1'), (~opt >> 16) & 0xFFF, opt & 0xFF), flush=True)
    idc = d.get_mem32(0xE0042000)
    print('[=] DBGMCU_IDCODE 0x%08X: DEV_ID 0x%03X (0x411 = STM32F205), REV_ID 0x%04X' % (idc, idc & 0xFFF, idc >> 16), flush=True)
    vt = get('vectors', 0x08000000, 256)
    if vt is not None and vt != b'\xff' * 256:
        w = struct.unpack('<64I', vt)
        print('[.] 0x08000000: SP 0x%08X, Reset 0x%08X, NMI 0x%08X, HardFault 0x%08X, SVCall 0x%08X, SysTick 0x%08X%s' % (
            w[0], w[1], w[2], w[3], w[11], w[15], '   (= the stock Trezor One bootloader, as chip 3 had)' if (w[0], w[2], w[15]) == (0x2001FFF8, 0x08002429, 0x08002921) else ''), flush=True)
    elif vt is not None:
        print('[.] 0x08000000: blank (all FF)', flush=True)
    fw = get('fwheader', 0x08010000, 256)
    if fw is not None:
        print('[.] 0x08010000: %s%s' % (fw[:16].hex(' '), '   = blank' if fw == b'\xff' * 256 else ('   (starts "TRZR": a Trezor firmware image header)' if fw[:4] == b'TRZR' else '')), flush=True)
    for base in (0x08008000, 0x0800C000):
        b = get('storage_%06X' % base, base, 0x4000)
        if b is None: continue
        nz = [i for i, x in enumerate(b) if x != 0xFF]
        magic = b[:4]
        note = ''
        if magic == b'NRC2':
            ver = (~struct.unpack_from('<I', b, 4)[0]) & 0xFFFFFFFF
            note = ' (NORCOW, storage version %d)' % ver
        elif magic == b'NRCW':
            note = ' (NORCOW v0 header)'
        elif magic == b'\xff\xff\xff\xff':
            note = ' (blank)'
        else:
            note = ' (not a NORCOW header)'
        print('[.] 0x%08X..0x%08X: magic %r%s; first 16 bytes %s; bytes not FF: %d of 65536%s' % (
            base, base + 0x3FFF, magic, note, b[:16].hex(' '), len(nz), ('; from +0x%X to +0x%X' % (nz[0], nz[-1])) if nz else ''), flush=True)
    otp = get('otp', 0x1FFF7800, 528)
    if otp is not None:
        blocks = ['%d:%s' % (k, 'blank' if otp[k * 32:(k + 1) * 32] == b'\xff' * 32 else otp[k * 32:(k + 1) * 32].hex()) for k in range(16)]
        print('[.] OTP 0x1FFF7800 (16 x 32 B): %s' % ', '.join(blocks), flush=True)
    uid = get('uid', 0x1FFF7A10, 12)
    if uid is not None:
        print('[.] UID 0x1FFF7A10: %s  (lot %s, wafer 0x%02X, X %d Y %d)' % (uid.hex(), uid[:7].decode('latin1'), uid[7], uid[8] | ((uid[9] << 8) & 0xF00), (uid[10] | ((uid[9] << 4) & 0xF0))), flush=True)
    ob = get('optbytes', 0x1FFFC000, 16)
    if ob is not None:
        print('[.] option bytes 0x1FFFC000: %s (RDP 0x%02X / complement 0x%02X)' % (ob.hex(' '), ob[2], ob[3]), flush=True)
    print('[=] saved %d region(s) under %s' % (len(saved), OUT), flush=True)
    r.power(False); r.close()
    J.boot0(high=True)

if __name__ == '__main__':
    main()
