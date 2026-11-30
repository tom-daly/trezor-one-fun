#!/usr/bin/env python
"""fpb_diag_bareflash.py - is salt-firmware resident at 0x08000000?
Land RDP1 (transient) -> BOOT0-low NRST with NO FPB armed -> attach SWD, halt, read PC.
  PC in 0x0800xxxx  -> salt-firmware IS resident and runs in flash-boot (good).
                       Then the stage2 failure = FPB reset-remap not honored here.
  PC = 0xFFFFFFFE    -> flash-boot reset vector is empty/0xFF -> need to reflash fw.
"""
import os, time
import chipwhisperer as cw
import fpb_jg_dump as F
from fpb_jg_dump import NRST, land_rdp1, swd_open, rdp_of

DHCSR=0xE000EDF0; DCRSR=0xE000EDF4; DCRDR=0xE000EDF8

def configure(scope):
    scope.clock.clkgen_freq=100e6
    for _ in range(30):
        if scope.clock.adc_locked: break
        time.sleep(0.2)
    try: scope.clock.adc_src='clkgen_x1'; scope.clock.reset_adc(); time.sleep(0.3); scope.adc.timeout=0.5
    except Exception: pass
    scope.adc.samples=24400; scope.adc.offset=0; scope.adc.basic_mode='rising_edge'; scope.adc.decimate=10
    g=scope.glitch; g.clk_src='clkgen'; g.output='enable_only'; g.trigger_src='ext_single'
    g.width=40; g.offset=-45; g.repeat=F.REPEAT
    scope.io.glitch_lp=True; scope.io.glitch_hp=False
    scope.trigger.triggers='tio3'; scope.io.tio3='high_z'
    scope.io.tio1=True; scope.io.tio2='high_z'; setattr(scope.io,NRST,'high_z')
    scope.io.target_pwr=True; time.sleep(0.3)

def rdreg(n):
    F._dev.set_mem32(DCRSR, n)
    for _ in range(80):
        if F._dev.get_mem32(DHCSR) & (1<<16): break
        time.sleep(0.002)
    return F._dev.get_mem32(DCRDR)

def main():
    scope=cw.scope(); configure(scope)
    print('[.] land RDP1 ...',flush=True); land_rdp1(scope)
    print(f'[+] RDP=0x{rdp_of():02x}  (NO FPB armed, NO payload)',flush=True)
    # BOOT0-low NRST, no FPB, no power cut -> plain flash-boot of whatever is at 0x08000000
    print('[.] BOOT0-low NRST -> bare flash-boot ...',flush=True)
    scope.io.tio1=False; time.sleep(0.02)
    setattr(scope.io,NRST,'gpio_low'); time.sleep(0.05); setattr(scope.io,NRST,'high_z'); time.sleep(0.3)
    try:
        swd_open()
    except SystemExit:
        print('[!] SWD DEAD -> bare flash-boot crashed the core',flush=True); scope.io.tio1=True; return
    F._dev.set_mem32(DHCSR, 0xA05F0003); time.sleep(0.05)
    dhcsr=F._dev.get_mem32(DHCSR); pc=rdreg(15); sp=rdreg(13)
    print(f'[+] bare flash-boot: DHCSR=0x{dhcsr:08x}  PC=0x{pc:08x}  SP=0x{sp:08x}',flush=True)
    if 0x08000000<=pc<0x08100000:
        print('[=] salt-firmware RESIDENT and runs in flash-boot. stage2 fail = FPB reset-remap not honored here.',flush=True)
    elif pc in (0xFFFFFFFE,0xFFFFFFFF) or sp in (0xFFFFFFFF,0xFFFFFFFC):
        print('[=] flash-boot vector is EMPTY/0xFF -> no valid firmware at 0x08000000 -> must reflash.',flush=True)
    else:
        print(f'[=] PC elsewhere 0x{pc:08x} -- inspect.',flush=True)
    scope.io.tio1=True; print('[.] done.',flush=True)

if __name__=='__main__':
    main()
