#!/usr/bin/env python
"""bl_boot_test.py - the chip's OWN system bootloader at power-on. No wire on BOOT1, no glitch, no flash write.

THE SEQUENCE (2026-12-02 01:30; the measurements behind it are in FINDINGS 12-01 12:17 and 12-02 01:06):
  1. power on with BOOT0 high (BOOT1 floats high): the SRAM row, the debugger attaches;
  2. through the debug port the chip pulls ITS OWN pin 28 (PB2) low for 30 ms and lets go: the floating pin
     stays low for ~300 ms;
  3. the debugger is dropped and the target power is cut for BLIP_MS (default 5): the charge survives up to 10 ms,
     and the power cut also removes the debugger - whose presence is what closed system memory in every earlier
     bootloader-row test;
  4. power returns: BOOT0 high and BOOT1 low -> the hardware selects the system memory -> the ROM runs;
  5. 0x7F on USART1 (115200 8E1): 0x79 means the bootloader is there.
Then read-only commands only: Get, Get ID, Get Version & Read Protection status, Read Memory of 4 bytes.
The debugger is re-attached only after the UART exchange (an attach closes system memory to the CPU).

Run (from storage-sim):  ./livewrap.sh glitch-results/<date>_bl_boot.log /home/tdaly/.cwvenv/bin/python -u bl_boot_test.py
Env: BLIP_MS (5).
"""
import os, time
import fpb_jg_dump as J
import romstub_run as R
import jg_3b_run as G
import bl_entry_test as B

BLIP = float(os.environ.get('BLIP_MS', '5')) / 1000.0

def main():
    r = G.Rig(); r.open(); ser = r.ser
    J.boot1(high=False)
    print('[.] 1. power on, BOOT0 high (Pico), BOOT1 floating high' + ('' if not J.USE_FEED else ', feed CUT'), flush=True)
    r.power(False); time.sleep(0.5); r.power(True); time.sleep(0.12)
    if not R.swd_attach():
        print('[!] SWD does not attach at power-on: the chip did not come up in the land state (BOOT0 high at the chip?)', flush=True)
        r.power(False); r.close(); return
    d = J._dev
    d.set_mem32(0x40023830, d.get_mem32(0x40023830) | 3); d.set_mem32(0x40023844, d.get_mem32(0x40023844) | 0x4001); time.sleep(0.01)
    row = d.get_mem32(0x40013800) & 3
    print('[+] debugger attached; boot row %s; pin 28 reads %d' % ({0: '0 (FLASH - BOOT0 is NOT high at the chip)', 1: '1 (system memory)', 3: '3 (SRAM)'}.get(row, row), d.get_mem32(0x40020410) >> 2 & 1), flush=True)
    if row != 3:
        print('[!] BOOT0 is not high at the chip; stopping before the blip.', flush=True)
        r.power(False); r.close(); return
    print('[.] 2. the chip pulls its own pin 28 low for 30 ms, then lets go', flush=True)
    G.F.clocks_on(); G.F.pb2_out_low(); time.sleep(0.03); G.F.pb2_input()
    print('[+] pin 28 reads %d after the release' % (d.get_mem32(0x40020410) >> 2 & 1), flush=True)
    print('[.] 3. debugger dropped; target power off for %.0f ms' % (BLIP * 1000), flush=True)
    J._dev = None                                   # no USB reset, no waiting: the charge lasts ~300 ms
    ser.timeout = 0.01; ser.reset_input_buffer()
    r.power(False); time.sleep(BLIP); r.power(True); t0 = time.monotonic()
    time.sleep(0.2)
    first = ser.read(512)
    print('[.] 4. power back; unsolicited bytes on USART1 in the first 200 ms: %r' % first, flush=True)
    print('[.] 5. 0x7F on USART1', flush=True)
    ok, rx, n = B.bl_sync(ser, tries=6, wait=0.2)
    print('[%s] THE CHIP\'S OWN BOOTLOADER ANSWERS: %s  (rx %s; %d tries, %.0f ms after power-on)' % ('+' if ok else '!', 'YES - 0x79' if ok else 'no', rx.hex(), n, 1000 * (time.monotonic() - t0)), flush=True)
    if ok:
        print('--- read-only commands, no glitch: Get, Get ID, Get Version & RDP status, Read Memory of 4 bytes ---', flush=True)
        try:
            B.bl_report(ser)
        except Exception as e:
            print('[!] bootloader commands: %s: %s' % (type(e).__name__, e), flush=True)
    att = R.swd_attach()                            # only now: this attach closes system memory to the CPU
    if att:
        d = J._dev
        d.set_mem32(0x40023830, d.get_mem32(0x40023830) | 3); d.set_mem32(0x40023844, d.get_mem32(0x40023844) | 0x4001); time.sleep(0.01)
        print('[.] over SWD afterwards: boot row %s; option register 0x%08x; USART1 CR1 0x%08x BRR 0x%08x; RCC_CR 0x%08x' % (
            {0: '0 (flash)', 1: '1 (SYSTEM MEMORY)', 3: '3 (SRAM)'}.get(d.get_mem32(0x40013800) & 3, '?'), d.get_mem32(G.OPTCR),
            d.get_mem32(0x4001100C), d.get_mem32(0x40011008), d.get_mem32(G.RCC_CR)), flush=True)
    else:
        print('[.] SWD does not attach afterwards', flush=True)
    r.power(False); r.close()

if __name__ == '__main__':
    main()
