#!/usr/bin/env python
"""opt_check.py - READ-ONLY: what the option register says now, over SWD, after a clean power-on. No glitch, no write.

WHY: stage 2 sends about one glitch per half second into the chip's bootloader.  A glitch can derail the bootloader's
command dispatch into the body of a handler that changes option bits (Readout Protect 0x82, Write Protect 0x63,
Write Unprotect 0x73) or erases (Extended Erase 0x44, Readout Unprotect 0x92).  So the option register is read
before and after a day of firing: 2026-12-02 01:36 it was 0x0FFFFFED (RDP byte 0xFF = level 1).

HOW: power on in the flash row (BOOT0 low, BOOT1 low), attach the debugger, read the option register (FLASH_OPTCR
0x40023C14), the debug register, the device ID and the boot row, then power off.  The attach closes flash and system
memory to the CPU until the next power-on, so nothing else is done in that power session.

Run (from storage-sim):  /home/tdaly/.cwvenv/bin/python -u opt_check.py
End state: target off, BOOT0 high, BOOT1 low, feed CUT.
"""
import time
import jg_3b_run as G
import romstub_run as R
import fpb_jg_dump as J

def decode(o):
    rdp = (o >> 8) & 0xFF
    return ('RDP byte 0x%02X, nWRP 0x%03X, nRST %d%d, WDG_SW %d, bits 4..0 0x%02X (OPTLOCK %d)' % (
        rdp, (~o >> 16) & 0x3FF, (o >> 7) & 1, (o >> 6) & 1, (o >> 5) & 1, o & 0x1F, o & 2 >> 1))

def main():
    r = G.Rig(); r.open()
    J.boot0(high=False); J.boot1(high=False); J.feed(cut=True)
    r.power(False); time.sleep(0.6); r.power(True); time.sleep(0.12)
    if not R.swd_attach():
        print('[!] SWD does not attach at power-on in the flash row', flush=True)
        r.power(False); r.close(); return
    d = J._dev
    try:
        d.set_mem32(0x40023830, d.get_mem32(0x40023830) | 3); d.set_mem32(0x40023844, d.get_mem32(0x40023844) | 0x4001); time.sleep(0.01)
    except Exception as e:
        print('[.] clock enables: %s %s' % (type(e).__name__, e), flush=True)
    o = d.get_mem32(G.OPTCR)
    print('[=] option register FLASH_OPTCR = 0x%08X  (%s)' % (o, decode(o)), flush=True)
    print('[=] this morning (01:36): 0x0FFFFFED  ->  %s' % ('UNCHANGED' if o == 0x0FFFFFED else 'CHANGED: 0x%08X' % (o ^ 0x0FFFFFED)), flush=True)
    for name, addr in (('DBGMCU_IDCODE', 0xE0042000), ('boot row (MEMMODE-SW0_1 at 0x40013800)', 0x40013800), ('RCC_CR', 0x40023800), ('RCC_CFGR', 0x40023808)):
        try: print('[.] %-42s 0x%08X' % (name, d.get_mem32(addr) & (3 if addr == 0x40013800 else 0xFFFFFFFF)), flush=True)
        except Exception as e: print('[.] %s: %s %s' % (name, type(e).__name__, e), flush=True)
    for name, addr in (('unique ID 0x1FFF7A10', 0x1FFF7A10), ('OTP 0x1FFF7800', 0x1FFF7800), ('option bytes 0x1FFFC000', 0x1FFFC000), ('flash 0x08008138', 0x08008138)):
        try:
            v = d.get_mem32(addr); print('[.] %-28s reads 0x%08X over SWD' % (name, v), flush=True)
            if addr == 0x08008138: print('[=] compare with the bootloader\'s read of that word: 0x%s' % ('F0000C81'), flush=True)
        except Exception as e:
            print('[.] %-28s refused to the debugger (%s)' % (name, type(e).__name__), flush=True)
            try:
                if R.swd_attach():
                    d = J._dev
            except Exception: pass
    r.power(False); r.close()
    J.boot0(high=True)

if __name__ == '__main__':
    main()
