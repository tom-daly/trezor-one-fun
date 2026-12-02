#!/usr/bin/env python
"""bl_plain.py - power the chip on with BOOT0 high and BOOT1 low, NO debugger, and talk to its OWN bootloader.
Read-only commands only: Get, Get ID, Get Version & Read Protection status, Read Memory of 4 bytes. No glitch.
Run (from storage-sim):  ./livewrap.sh glitch-results/<date>_bl_plain.log /home/tdaly/.cwvenv/bin/python -u bl_plain.py
"""
import os, time
import fpb_jg_dump as J
import romstub_run as R
import jg_3b_run as G
import bl_entry_test as B

def main():
    r = G.Rig(); r.open(); ser = r.ser
    J.boot1(high=False)
    for attempt in range(1, 4):
        ser.timeout = 0.01; ser.reset_input_buffer()
        r.power(False); time.sleep(0.5); r.power(True); t0 = time.monotonic()
        time.sleep(0.2)
        first = ser.read(512)
        print('[.] attempt %d: power on, BOOT0 high (Pico), BOOT1 low; no debugger. Unsolicited bytes in the first 200 ms: %r' % (attempt, first), flush=True)
        ok, rx, n = B.bl_sync(ser, tries = 6, wait = 0.2)
        print('[%s] THE CHIP\'S OWN BOOTLOADER ANSWERS 0x7F: %s  (rx %s; %d tries, %.0f ms after power-on)' % ('+' if ok else '!', 'YES - 0x79' if ok else 'no', rx.hex(), n, 1000 * (time.monotonic() - t0)), flush=True)
        if ok:
            print('--- read-only commands, no glitch: Get, Get ID, Get Version & RDP status, Read Memory of 4 bytes ---', flush=True)
            try:
                B.bl_report(ser)
            except Exception as e:
                print('[!] bootloader commands: %s: %s' % (type(e).__name__, e), flush=True)
            att = R.swd_attach()                 # only after the UART work: this attach closes system memory to the CPU
            if att:
                d = J._dev
                d.set_mem32(0x40023830, d.get_mem32(0x40023830) | 3); d.set_mem32(0x40023844, d.get_mem32(0x40023844) | 0x4001); time.sleep(0.01)
                print('[.] over SWD afterwards: boot row %s; option register 0x%08x; USART1 CR1 0x%08x BRR 0x%08x; RCC_CR 0x%08x' % (
                    {0: '0 (flash)', 1: '1 (SYSTEM MEMORY)', 3: '3 (SRAM)'}.get(d.get_mem32(0x40013800) & 3, '?'), d.get_mem32(G.OPTCR),
                    d.get_mem32(0x4001100C), d.get_mem32(0x40011008), d.get_mem32(G.RCC_CR)), flush=True)
            break
        att = R.swd_attach()
        if att:
            d = J._dev; d.set_mem32(0x40023830, d.get_mem32(0x40023830) | 3); d.set_mem32(0x40023844, d.get_mem32(0x40023844) | 0x4001); time.sleep(0.01)
            print('    over SWD: boot row %d; pin 28 %d; RCC_CFGR 0x%08x; USART1 CR1 0x%08x' % (d.get_mem32(0x40013800) & 3, d.get_mem32(0x40020410) >> 2 & 1, d.get_mem32(G.RCC_CFGR), d.get_mem32(0x4001100C)), flush=True)
    r.power(False); r.close()

if __name__ == '__main__':
    main()
