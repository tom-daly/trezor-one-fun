#!/usr/bin/env python
"""boot_pin_check.py - READ-ONLY: do the Pico's BOOT0 / BOOT1 lines reach THE CHIP IN THE SOCKET?

For each of the three boot rows: command the Pico (its ack is verified by J.boot0 / J.boot1), power on,
attach the debugger, read the chip's own boot-row register (MEMMODE, 0x40013800: 0 flash, 1 system
memory, 3 SRAM) and pin 28 (PB2 as an input).  Then the functional proof for the row that matters: a
fresh power-on with BOOT0 high and BOOT1 low and NO debugger - the chip's own bootloader answers
0x7F -> 0x79, which is possible only with BOOT0 high AND BOOT1 low at the chip.  No glitch, no write.
At RDP level 0 (chip 4, 2026-12-02) the debugger attaches in every row; at level 1 it did too.

Run (from storage-sim):  ./livewrap.sh glitch-results/<date>_boot_pin_check.log /home/tdaly/.cwvenv/bin/python -u boot_pin_check.py
End state: target off, BOOT0 high, BOOT1 low.
"""
import time
import fpb_jg_dump as J
import romstub_run as R
import jg_3b_run as G
import bl_entry_test as B

def main():
    r = G.Rig(); r.open(); ser = r.ser
    print('[.] three boot rows, each read over SWD after its own power-on:', flush=True)
    for b0, b1, want, name in ((True, False, 1, 'system memory = the bootloader'), (False, False, 0, 'flash'), (True, True, 3, 'SRAM')):
        J.boot0(high=b0); J.boot1(high=b1)
        r.power(False); time.sleep(0.5); r.power(True); time.sleep(0.12)
        if not R.swd_attach():
            print('[!] BOOT0 %d / BOOT1 %d: SWD does not attach at power-on - row not read' % (b0, b1), flush=True); continue
        d = J._dev
        try:
            d.set_mem32(0x40023830, d.get_mem32(0x40023830) | 3); d.set_mem32(0x40023844, d.get_mem32(0x40023844) | 0x4001); time.sleep(0.01)
        except Exception as e:
            print('[.] clock enables: %s %s' % (type(e).__name__, e), flush=True)
        row = d.get_mem32(0x40013800) & 3; pb2 = d.get_mem32(0x40020410) >> 2 & 1
        good = (row == want and pb2 == int(b1))
        print('[%s] BOOT0 %d / BOOT1 %d -> expected the %s row: the chip reports row %s, pin 28 reads %d  => %s' % (
            '+' if good else '!', b0, b1, name, {0: '0 (flash)', 1: '1 (SYSTEM MEMORY)', 3: '3 (SRAM)'}.get(row, row), pb2,
            'both lines reach the chip' if good else 'NOT what was commanded'), flush=True)
    print('[.] functional proof, no debugger: fresh power-on with BOOT0 high and BOOT1 low', flush=True)
    J.boot0(high=True); J.boot1(high=False)
    ser.timeout = 0.01; ser.reset_input_buffer()
    r.power(False); time.sleep(0.5); r.power(True); t0 = time.monotonic(); time.sleep(0.2)
    first = ser.read(512)
    print('[.] unsolicited bytes in the first 200 ms: %r' % first, flush=True)
    ok, rx, n = B.bl_sync(ser, tries=6, wait=0.2)
    print('[%s] THE CHIP\'S OWN BOOTLOADER ANSWERS 0x7F: %s  (rx %s; %d tries, %.0f ms after power-on)' % (
        '+' if ok else '!', 'YES - 0x79' if ok else 'no', rx.hex(), n, 1000 * (time.monotonic() - t0)), flush=True)
    if ok:
        print('--- read-only commands, no glitch: Get, Get ID, Get Version & RDP status, Read Memory of 4 bytes ---', flush=True)
        try:
            B.bl_report(ser)
        except Exception as e:
            print('[!] bootloader commands: %s: %s' % (type(e).__name__, e), flush=True)
    r.power(False); r.close()

if __name__ == '__main__':
    main()
