#!/usr/bin/env python
"""glitch2_diag_bootsrc.py - after glitch-1 lands, WHERE is the chip executing?

The milestone run landed RDP1 (SWD open) but the ST bootloader did NOT answer
0x7F on the FTDI. Two explanations, and this tells them apart in ONE landing:
  (a) bootloader IS running, FTDI TX/RX path wrong   -> PC in 0x1FFFxxxx (ROM)
  (b) chip booted FLASH not the bootloader           -> PC in 0x0800xxxx (fw!)

At RDP2 "only flash-boot" is available; our transient downgrade may open the
debug/RDP latch WITHOUT also unlocking system-memory boot, in which case BOOT0
HIGH is ignored and the chip runs flash (the Trezor firmware). We must know.

Sequence (power HELD throughout, never cycled after the land):
  1. land_rdp1 (keeps SWD _dev open on the landing shot)
  2. try UART autobaud a few times (SWD open does NOT halt the core)
  3. HALT via DHCSR, read PC/SP/LR, classify the region
  4. peek the reset vector sources: SRAM[0..1], 0x1FFF0000[0..1], 0x08000000[0..1]

Env: EXT_MIN/EXT_MAX/REPEAT/OFF_MS/MAXSHOTS (-> land_rdp1).
Run: EXT_MIN=132900 EXT_MAX=133600 REPEAT=11 /home/tdaly/.cwvenv/bin/python glitch2_diag_bootsrc.py
"""
import os, time
import chipwhisperer as cw
import fpb_jg_dump as F
from fpb_jg_dump import land_rdp1, ser_open, rdp_of

DHCSR = 0xE000EDF0; DCRSR = 0xE000EDF4; DCRDR = 0xE000EDF8
ACK, NACK = 0x79, 0x1F


def configure(scope):
    scope.clock.clkgen_freq = 100e6
    for _ in range(30):
        if scope.clock.adc_locked:
            break
        time.sleep(0.2)
    try:
        scope.clock.adc_src = 'clkgen_x1'; scope.clock.reset_adc()
        time.sleep(0.3); scope.adc.timeout = 0.5
    except Exception:
        pass
    scope.adc.samples = 24400; scope.adc.offset = 0
    scope.adc.basic_mode = 'rising_edge'; scope.adc.decimate = 10
    g = scope.glitch
    g.clk_src = 'clkgen'; g.output = 'enable_only'; g.trigger_src = 'ext_single'
    g.width = 40; g.offset = -45; g.repeat = F.REPEAT
    scope.io.glitch_lp = True; scope.io.glitch_hp = False
    scope.trigger.triggers = 'tio3'; scope.io.tio3 = 'high_z'
    scope.io.tio1 = True                      # BOOT0 HIGH (should -> bootloader)
    scope.io.tio2 = 'high_z'                  # FTDI TX (sense only)
    setattr(scope.io, F.NRST, 'high_z')
    scope.io.target_pwr = True; time.sleep(0.3)


def rdreg(n):
    F._dev.set_mem32(DCRSR, n)
    for _ in range(80):
        if F._dev.get_mem32(DHCSR) & (1 << 16):
            break
        time.sleep(0.002)
    return F._dev.get_mem32(DCRDR)


def classify(pc):
    if 0x1FFF0000 <= pc < 0x1FFF8000:
        return 'ROM SYSTEM BOOTLOADER  <-- (a) bootloader up; FTDI path is the problem'
    if 0x08000000 <= pc < 0x08100000:
        return 'FLASH / Trezor FIRMWARE  <-- (b) booted flash, NOT bootloader'
    if 0x20000000 <= pc < 0x20020000:
        return 'SRAM'
    return f'elsewhere 0x{pc:08x}'


def main():
    print('=' * 68, flush=True)
    print('glitch2_diag_bootsrc - where does the chip execute after glitch-1?', flush=True)
    print('=' * 68, flush=True)
    scope = cw.scope(); configure(scope)

    print('[.] glitch-1 -> RDP1 (keeping SWD open) ...', flush=True)
    land_rdp1(scope)
    scope.io.glitch_lp = False; scope.io.glitch_hp = False   # crowbar off
    scope.io.target_pwr = True                               # HOLD power
    print(f'[+] landed. RDP=0x{rdp_of():02x}. SWD stays attached (core NOT halted yet).',
          flush=True)

    # (2) UART while running
    print('[.] UART autobaud probe (core running, SWD attached) ...', flush=True)
    hit = None
    try:
        ser = ser_open()
        for i in range(12):
            ser.reset_input_buffer(); ser.write(b'\x7f'); ser.flush(); time.sleep(0.08)
            r = ser.read(1)
            if r:
                hit = (i, r); break
        print(f'[{"+" if hit else "!"}] UART: ' +
              (f'got {hit[1]!r} after {hit[0]} tries' if hit else 'no response (12 tries)'),
              flush=True)
    except Exception as e:
        print(f'[!] UART open/probe failed: {e!r}', flush=True)

    # (3) HALT + read PC
    print('[.] HALT via DHCSR, read PC/SP/LR ...', flush=True)
    F._dev.set_mem32(DHCSR, 0xA05F0003)       # C_HALT | C_DEBUGEN
    time.sleep(0.05)
    dhcsr = F._dev.get_mem32(DHCSR)
    pc = rdreg(15); sp = rdreg(13); lr = rdreg(14)
    print(f'[+] DHCSR=0x{dhcsr:08x}  PC=0x{pc:08x}  SP=0x{sp:08x}  LR=0x{lr:08x}', flush=True)
    print(f'[=] EXECUTION REGION: {classify(pc)}', flush=True)

    # (4) peek vector sources
    def peek(addr):
        try:
            return f'0x{F._dev.get_mem32(addr):08x}'
        except Exception as e:
            return f'<{type(e).__name__}>'
    print('[.] vector/word peeks:', flush=True)
    print(f'      SRAM   0x20000000: {peek(0x20000000)}  +4: {peek(0x20000004)}', flush=True)
    print(f'      ROM    0x1FFF0000: {peek(0x1FFF0000)}  +4: {peek(0x1FFF0004)}', flush=True)
    print(f'      FLASH  0x08000000: {peek(0x08000000)}  +4: {peek(0x08000004)}', flush=True)
    print('[.] done. (power left UP; core halted)', flush=True)


if __name__ == '__main__':
    main()
