#!/usr/bin/env python
"""test_downgrade.py - run ONLY the integrated land_rdp1 (Siglent VCAP anchor) to
confirm the downgrade lands on the new pipeline before running the whole chain.
Uses the same scope/glitch setup as fpb_jg_dump.main().
Env: EXT_MIN(19700) EXT_MAX(20500) REPEAT(11) OFF_MS(200) MAXSHOTS(1500)
"""
import os, time, chipwhisperer as cw
import fpb_jg_dump as J
os.environ.setdefault('MAXSHOTS','1500')
J.MAXSHOTS=int(os.environ['MAXSHOTS'])

def main():
    J.feed(cut=True); J.boot0(high=True)
    scope=cw.scope(); scope.clock.clkgen_freq=100e6
    for _ in range(30):
        if scope.clock.adc_locked: break
        time.sleep(0.2)
    try: scope.clock.adc_src='clkgen_x1'; scope.clock.reset_adc(); time.sleep(0.3); scope.adc.timeout=0.5
    except Exception: pass
    scope.adc.samples=24400; scope.adc.offset=0; scope.adc.basic_mode='rising_edge'; scope.adc.decimate=10
    g=scope.glitch; g.clk_src='clkgen'; g.output='enable_only'; g.trigger_src='ext_single'
    g.width=40; g.offset=-45; g.repeat=J.REPEAT
    scope.io.glitch_lp=True; scope.io.glitch_hp=False
    scope.trigger.triggers='tio3'; scope.io.tio3='high_z'
    scope.io.tio1=True; scope.io.tio2='high_z'; setattr(scope.io,J.NRST,'high_z')
    scope.io.target_pwr=True; time.sleep(0.3)
    print(f'[.] downgrade on Siglent VCAP anchor, window {J.EXT_MIN}-{J.EXT_MAX}, MAXSHOTS={J.MAXSHOTS}',flush=True)
    try:
        J.land_rdp1(scope)
        print(f'[+++] DOWNGRADE OK on new anchor, RDP=0x{J.rdp_of():02x}',flush=True)
    except SystemExit as e:
        print('[!]',e,flush=True)
    J.feed(cut=False); scope.io.target_pwr=False
    try: scope.dis()
    except Exception: pass

if __name__=='__main__':
    main()
