#!/usr/bin/env python
"""swd_dump.py - READ-ONLY flash dump over SWD of an UNPROTECTED chip (RDP level 0).  No glitch, no write, no erase.

WHAT: power on, attach the debugger, read the whole main flash (0x08000000..0x08000000+SIZE, 16 KB at a time),
OTP (0x1FFF7800, 528 B), UID (0x1FFF7A10, 12 B) and the option bytes (0x1FFFC000, 16 B); save them under
chips/<NAME>/: flash_08000000_<SIZE KB>.bin, otp_1FFF7800.bin, uid_1FFF7A10.bin, optbytes_1FFFC000.bin.
Then read the storage sectors (0x08008000, 0x0800C000) a SECOND time and compare byte for byte, and print,
per flash sector, how many bytes are not FF and where they end.  sha256 of every file at the end.

Run (from storage-sim):   NAME=chip-4 ./livewrap.sh glitch-results/<date>_<name>_swd_dump.log /home/tdaly/.cwvenv/bin/python -u swd_dump.py
Env: NAME(chip-4) SIZE_KB(512: sectors 0-3 x 16 KB, sector 4 64 KB, sectors 5-7 x 128 KB = STM32F205RE)
End state: target off, BOOT0 high, BOOT1 low, feed CUT.
"""
import os, time, struct, hashlib
import jg_3b_run as G
import romstub_run as R
import fpb_jg_dump as J

NAME = os.environ.get('NAME', 'chip-4')
SIZE = int(os.environ.get('SIZE_KB', '512')) * 1024
OUT = os.path.join('chips', NAME)
FLASH = 0x08000000
SECTORS = [(0x08000000, 0x4000, '0 bootloader'), (0x08004000, 0x4000, '1 bootloader'), (0x08008000, 0x4000, '2 storage A'), (0x0800C000, 0x4000, '3 storage B'),
           (0x08010000, 0x10000, '4 firmware'), (0x08020000, 0x20000, '5 firmware'), (0x08040000, 0x20000, '6 firmware'), (0x08060000, 0x20000, '7 firmware')]

def rd(d, addr, n, what=''):
    for attempt in range(4):
        try:
            return bytes(d.read_mem(addr, n))
        except Exception as e:
            print('[.] read 0x%08X (%s) failed (%s: %s) - re-attach, try %d' % (addr, what, type(e).__name__, str(e)[:80], attempt + 1), flush=True)
            time.sleep(0.3)
            if not R.swd_attach(): time.sleep(0.5)
    raise SystemExit('[!] read 0x%08X kept failing' % addr)

def save(name, b):
    fp = os.path.join(OUT, name)
    with open(fp, 'wb') as f: f.write(b)
    return fp

def nonff(b, base):
    nz = [i for i, x in enumerate(b) if x != 0xFF]
    return len(nz), nz

def main():
    os.makedirs(OUT, exist_ok=True)
    r = G.Rig(); r.open()
    J.boot0(high=True); J.boot1(high=False); J.feed(cut=True)
    r.power(False); time.sleep(0.6); r.power(True); time.sleep(0.12)
    if not R.swd_attach():
        print('[!] SWD does not attach at power-on: the chip is not at RDP level 0 (or not powered) - nothing read.', flush=True)
        r.power(False); r.close(); return
    d = J._dev
    opt = d.get_mem32(G.OPTCR); rdp = (opt >> 8) & 0xFF
    print('[=] FLASH_OPTCR 0x%08X: RDP byte 0x%02X -> %s. DBGMCU_IDCODE 0x%08X' % (
        opt, rdp, {0xAA: 'RDP LEVEL 0 (unprotected)', 0xCC: 'RDP LEVEL 2'}.get(rdp, 'level 1'), d.get_mem32(0xE0042000)), flush=True)
    if rdp != 0xAA:
        print('[!] not level 0: this dump is only meant for an unprotected chip - stopping.', flush=True)
        r.power(False); r.close(); return
    t0 = time.monotonic(); img = b''; k = 0
    while len(img) < SIZE:
        b = rd(d, FLASH + len(img), 16384, 'flash'); img += b; k += 1
        if k % 8 == 0: print('[.] %d KB of %d KB' % (len(img) // 1024, SIZE // 1024), flush=True)
    print('[+] main flash read: %d bytes in %.1f s' % (len(img), time.monotonic() - t0), flush=True)
    fp = save('flash_08000000_%dKB.bin' % (SIZE // 1024), img)
    otp = rd(d, 0x1FFF7800, 528, 'otp'); save('otp_1FFF7800.bin', otp)
    uid = rd(d, 0x1FFF7A10, 12, 'uid'); save('uid_1FFF7A10.bin', uid)
    ob = rd(d, 0x1FFFC000, 16, 'option bytes'); save('optbytes_1FFFC000.bin', ob)
    print('[=] per sector (bytes not FF, and where they end):', flush=True)
    for a, n, name in SECTORS:
        if a + n > FLASH + len(img): continue
        b = img[a - FLASH:a - FLASH + n]; c, nz = nonff(b, a)
        print('    sector %-14s 0x%08X..0x%08X  %6d bytes not FF%s' % (name, a, a + n - 1, c, ('  (+0x%X .. +0x%X)' % (nz[0], nz[-1])) if nz else '  (blank)'), flush=True)
    print('[.] second read of the storage sectors, compared byte for byte:', flush=True)
    same = True
    for a in (0x08008000, 0x0800C000):
        b2 = rd(d, a, 0x4000, 'storage again'); b1 = img[a - FLASH:a - FLASH + 0x4000]
        ok = (b1 == b2); same &= ok
        print('    0x%08X: %s' % (a, 'IDENTICAL' if ok else 'DIFFERENT (%d bytes)' % sum(1 for x, y in zip(b1, b2) if x != y)), flush=True)
    print('[+] all files under %s' % OUT, flush=True)
    for fn in sorted(os.listdir(OUT)):
        p = os.path.join(OUT, fn)
        if os.path.isfile(p):
            print('    %-36s %8d bytes  sha256 %s' % (fn, os.path.getsize(p), hashlib.sha256(open(p, 'rb').read()).hexdigest()), flush=True)
    r.power(False); r.close()

if __name__ == '__main__':
    main()
