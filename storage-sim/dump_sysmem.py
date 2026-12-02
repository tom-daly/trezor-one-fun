#!/usr/bin/env python
"""dump_sysmem.py - identify the socketed STM32 over SWD and dump its system-memory
bootloader ROM (0x1FFF0000). READ-ONLY, non-destructive: no writes, no reset, no erase.

Steps:
  1. Open SWD (ST-Link). If it won't open -> likely RDP2 (DP fused) or no chip/power.
  2. Read IDCODE + DEV_ID + RDP level (OPTCR[15:8]).
  3. If open, read system memory 0x1FFF0000..0x1FFF77FF (30 KB, F2 window) in chunks,
     stopping cleanly on the first access fault. Save the binary + print bootloader ID
     (last 2 bytes of system memory).

Run: /home/tdaly/.cwvenv/bin/python storage-sim/dump_sysmem.py
"""
import os, sys, time, swd

OPTCR   = 0x40023C14          # FLASH_OPTCR (F2): RDP byte in bits [15:8]
DBGMCU  = 0xE0042000          # DBGMCU_IDCODE: DEV_ID in [11:0], REV_ID in [31:16]
SYSBASE = 0x1FFF0000
SYSLEN  = 0x7800              # 30 KB, AN2606 F2 system-memory window (0x1FFF0000-0x1FFF77FF)
CHUNK   = 0x400              # 1 KB reads; stop on first fault
OUT     = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       'glitch-results', 'sysmem_1FFF0000.bin')

RDP_NAME = {0xAA: 'RDP0 (0xAA, no protection)',
            0xCC: 'RDP2 (0xCC, locked)'}
def rdp_str(v):
    return RDP_NAME.get(v, f'RDP1 (0x{v:02X}, any non-AA/non-CC)')

def main():
    print('[.] opening SWD (ST-Link)...', flush=True)
    try:
        d = swd.Swd()
    except Exception as e:
        print(f'[!] SWD did NOT open: {type(e).__name__}: {e}')
        print('    => chip may be RDP2 (debug port fused off), unpowered, or not seated.')
        print('    => a stock chip at RDP0/RDP1 should open. Check power/seating and retry.')
        return 2

    try:
        idcode = d.get_idcode()
        print(f'[+] SWD OPEN. IDCODE = 0x{idcode:08X}')
    except Exception as e:
        print(f'[!] connected but IDCODE read failed: {e}')

    try:
        dbg = d.get_mem32(DBGMCU)
        dev_id = dbg & 0xFFF; rev_id = (dbg >> 16) & 0xFFFF
        part = {0x411: 'STM32F2xx (DEV_ID 0x411)', 0x413: 'STM32F40x/41x (0x413)'}.get(dev_id, f'DEV_ID 0x{dev_id:03X}')
        print(f'[+] DBGMCU_IDCODE = 0x{dbg:08X}  -> {part}  REV_ID=0x{rev_id:04X}')
    except Exception as e:
        print(f'[!] DBGMCU read failed: {e}')

    try:
        optcr = d.get_mem32(OPTCR); rdp = (optcr >> 8) & 0xFF
        print(f'[+] FLASH_OPTCR = 0x{optcr:08X}  -> {rdp_str(rdp)}')
    except Exception as e:
        print(f'[!] OPTCR read failed (chip may be RDP2): {e}'); rdp = None

    print(f'[.] dumping system memory 0x{SYSBASE:08X}..0x{SYSBASE+SYSLEN-1:08X} ({SYSLEN} bytes)...', flush=True)
    data = bytearray()
    for off in range(0, SYSLEN, CHUNK):
        a = SYSBASE + off
        try:
            data += bytes(d.read_mem(a, CHUNK))
        except Exception as e:
            print(f'[!] read fault at 0x{a:08X} (+0x{off:X}): {type(e).__name__}: {e}')
            print(f'    stopping; got 0x{len(data):X} bytes before the fault.')
            break

    if not data:
        print('[!] NOTHING read back from system memory.')
        print('    (If RDP2, SWD would not have opened at all; if it opened but this is')
        print('     empty/faults immediately, the ROM is access-controlled on this part.)')
        return 1

    # analyse
    nonff = sum(1 for b in data if b != 0xFF)
    print(f'[+] read 0x{len(data):X} bytes; {nonff} non-0xFF ({100*nonff//len(data)}%).')
    if nonff == 0:
        print('    => all 0xFF: ROM not exposed here (e.g. BFB2 remap / access-controlled). '
              'Not a usable dump.')
    else:
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        with open(OUT, 'wb') as f:
            f.write(data)
        print(f'[+] saved -> {OUT}')
        sp = int.from_bytes(data[0:4], 'little'); rv = int.from_bytes(data[4:8], 'little')
        print(f'    vector[0] SP=0x{sp:08X}  vector[1] reset=0x{rv:08X}')
        if len(data) >= SYSLEN:
            blid = data[SYSLEN-2:SYSLEN]
            print(f'    bootloader ID (last 2 bytes @0x{SYSBASE+SYSLEN-2:08X}) = 0x{blid[0]:02X}{blid[1]:02X}')
    return 0

if __name__ == '__main__':
    sys.exit(main())
