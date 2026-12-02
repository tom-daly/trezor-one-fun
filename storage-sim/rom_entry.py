#!/usr/bin/env python
"""rom_entry.py - start the chip's OWN bootloader ROM from a small SRAM program. No glitch, no flash write.

WHY (2026-12-02 00:55): the system bootloader row needs BOOT1 low at the chip, which cannot be had (pin 28 is
unreachable and floats high; the debugger's charge trick costs an attach, and an attach closes system memory).
The chip's present state gives a debug port with SRAM write at every power-on, and the ROM dump
(glitch-results/sysmem_1FFF0000.bin) gives its reset handler. So: the debugger loads flashstub with ONE job -
call 0x1FFF3DE4 with the stack at 0x20001000 (the ROM's own vector[0]) - disconnects, and the glitcher's NRST
starts the stub in the SRAM row; the stub jumps into the ROM; the ROM runs its start-up as after a real boot
(IWDG on, VTOR = ROM, SRAM from 0x20002000 up cleared when protection is active, three UARTs, command loop).
If the ROM answers 0x7F with 0x79 on USART1, the bootloader is available without pin 28.

Read-only commands only: Get, Get ID, Get Version & Read Protection status, Read Memory of 4 bytes.
Run (from storage-sim):  ./livewrap.sh glitch-results/<date>_rom_entry.log /home/tdaly/.cwvenv/bin/python -u rom_entry.py
"""
import os, time, struct
import fpb_jg_dump as J
import romstub_run as R
import jg_3b_run as G
import bl_entry_test as B
import flash_call as C

ROM = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'glitch-results', 'sysmem_1FFF0000.bin')
ROM_RESET = 0x1FFF3DE4                      # vector [1] of the dump (Thumb bit off)

def main():
    r = G.Rig(); r.open(); ser = r.ser
    r.boot0(high=True); r.power(False); time.sleep(0.5); r.power(True); time.sleep(0.06)
    assert r.swd_poll(), 'SWD does not attach on a clean power-on'
    rom = open(ROM, 'rb').read()
    sp, reset = struct.unpack('<II', rom[0:8])
    print('[.] ROM dump: SP 0x%08x, reset handler 0x%08x; chip: option register 0x%08x' % (sp, reset, J._dev.get_mem32(G.OPTCR)), flush=True)
    d = J._dev
    C.put(C.STUB_ADDR, open(C.STUB, 'rb').read())
    C.put(C.JOBS, struct.pack('<IIIII', reset, 0, 0, 0, sp) + struct.pack('<IIIII', 0, 0, 0, 0, 0))
    C.put(C.STATUS, bytes(4)); d.set_mem32(C.MARK, 0)
    r.boot0(high=True)                                 # the SRAM row: the reset vectors come from SRAM directly
    if not r.clear_debugen():
        raise RuntimeError('could not clear the debugger-enable bit')
    r.release()                                        # fully disconnected before the start
    time.sleep(0.2)
    r.nrst()
    time.sleep(0.3)
    print('[.] NRST %.1f s after the disconnect; the stub should have started the ROM. Listening on USART1 (115200 8E1):' % 1.5, flush=True)
    ok, rx, n = B.bl_sync(ser, tries=6, wait=0.2)
    print('[%s] THE ROM BOOTLOADER ANSWERS: %s  (rx %s; %d tries)' % ('+' if ok else '!', 'YES - 0x79' if ok else 'no', rx.hex(), n), flush=True)
    if ok:
        print('--- read-only commands, no glitch: Get, Get ID, Get Version & RDP status, Read Memory of 4 bytes ---', flush=True)
        try:
            B.bl_report(ser)
        except Exception as e:
            print('[!] bootloader commands: %s: %s' % (type(e).__name__, e), flush=True)
    else:
        time.sleep(0.2); m = ser.read(512)
        if m: print('    unsolicited bytes on the UART: %r' % m, flush=True)
        att = R.swd_attach()
        if att:
            print('    over SWD afterwards: status 0x%08x, MARK 0x%08x, DHCSR 0x%08x, VTOR 0x%08x' % (
                J._dev.get_mem32(C.STATUS), J._dev.get_mem32(C.MARK), J._dev.get_mem32(0xE000EDF0), J._dev.get_mem32(0xE000ED08)), flush=True)
    r.boot0(high=True); r.power(False); r.close()

if __name__ == '__main__':
    main()
