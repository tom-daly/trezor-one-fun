#!/usr/bin/env python
"""fpb_diag_softreset.py - diagnose WHY stage2 is silent on the BOOT0-low NRST.
Land RDP1 -> load payload -> stage1 arms FPB -> BOOT0-low NRST -> instead of UART,
re-attach SWD (allowed at RDP1), halt, read PC. PC location tells us what ran:
  0x0800xxxx = salt-firmware (FPB remap MISSED in flash-boot)   <- suspect #2
  0x2000xxxx = stage2 ran but hung / UART failed                <- suspect #3a
  SWD dead   = core crashed                                     <- suspect #3b
"""
import os, time, struct
import chipwhisperer as cw
import fpb_jg_dump as F
from fpb_jg_dump import (PAYLOAD, SRAM, FP_CTRL, NRST, land_rdp1,
                         swd_open, swd_release, rdp_of, sysreset)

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
    payload=open(PAYLOAD,'rb').read()
    scope=cw.scope(); configure(scope)
    print('[.] land RDP1 ...',flush=True); land_rdp1(scope)
    for i in range(0,len(payload),4):
        F._dev.set_mem32(SRAM+i, struct.unpack('<I', payload[i:i+4].ljust(4,b'\0'))[0])
    print('[+] payload loaded',flush=True)
    scope.io.tio1=True; time.sleep(0.01)
    sysreset(); swd_open(); time.sleep(0.1)
    fpc=F._dev.get_mem32(FP_CTRL)
    fcomp0=F._dev.get_mem32(0xE0002008); fremap=F._dev.get_mem32(0xE0002004)
    print(f'[+] stage1: FP_CTRL=0x{fpc:08x}(EN={fpc&1}) FP_COMP0=0x{fcomp0:08x} FP_REMAP=0x{fremap:08x} RDP=0x{rdp_of():02x}',flush=True)
    # SOFT reset with BOOT0=0 -> flash-boot. Keep SWD (sysreset needs _dev).
    print('[.] SOFT RESET (SYSRESETREQ), BOOT0=0 -> flash-boot ...',flush=True)
    scope.io.tio1=False; time.sleep(0.02)
    sysreset()   # SOFT reset instead of pin NRST (uses _dev, still attached)
    time.sleep(0.3)
    # re-attach SWD and HALT to read PC
    try:
        swd_open()
    except SystemExit:
        print('[!] SWD DEAD after flash-boot NRST -> core crashed (suspect #3b)',flush=True)
        scope.io.tio1=True; return
    F._dev.set_mem32(DHCSR, 0xA05F0003)   # C_HALT | C_DEBUGEN
    time.sleep(0.05)
    dhcsr=F._dev.get_mem32(DHCSR)
    pc=rdreg(15); sp=rdreg(13); lr=rdreg(14)
    print(f'[+] post-flash-boot: DHCSR=0x{dhcsr:08x}  PC=0x{pc:08x}  SP=0x{sp:08x}  LR=0x{lr:08x}',flush=True)
    region = ('FLASH/salt-fw -> FPB REMAP MISSED (suspect #2)' if 0x08000000<=pc<0x08100000 else
              'SRAM/stage2 ran but hung/UART failed (suspect #3a)' if 0x20000000<=pc<0x20020000 else
              'bootloader/system' if 0x1FFF0000<=pc<0x20000000 else
              f'elsewhere 0x{pc:08x}')
    print(f'[=] VERDICT: PC in {region}',flush=True)
    scope.io.tio1=True
    print('[.] done.',flush=True)

if __name__=='__main__':
    main()
