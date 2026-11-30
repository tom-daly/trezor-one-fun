#!/usr/bin/env python
"""reglitch_scope.py - does the crowbar actually dip VCAP when the feed is HELD?
Fire the crowbar during a feed-held blip (nRST anchor), capture CH1=VCAP, read how
deep VCAP goes. Compare feed HELD vs feed CUT at the same ext.

  feed CUT  dip (downgrade works): VCAP MIN ~ -0.26V
  feed HELD dip shallow (~1.1V)  => feed too stiff for the crowbar => need series R
  feed HELD dip deep (~0V)       => crowbar works, re-glitch window is just elsewhere
"""
import os, time, vxi11, chipwhisperer as cw
import fpb_jg_dump as J
NRST=J.NRST; EXT=int(os.environ.get('EXT',20000)); N=int(os.environ.get('N',8))
PNG='/home/tdaly/trezor-btc/storage-sim/glitch-results/2026-11-30_reglitch_vcap.png'

def setup_scope():
    scope=cw.scope(); scope.clock.clkgen_freq=100e6
    for _ in range(30):
        if scope.clock.adc_locked: break
        time.sleep(0.2)
    try: scope.clock.adc_src='clkgen_x1'; scope.clock.reset_adc(); time.sleep(0.3)
    except Exception: pass
    scope.adc.samples=24400; scope.adc.offset=0; scope.adc.basic_mode='rising_edge'; scope.adc.decimate=10; scope.adc.timeout=0.4
    g=scope.glitch; g.clk_src='clkgen'; g.output='enable_only'; g.trigger_src='ext_single'
    g.width=40; g.offset=-45; g.repeat=J.REPEAT
    scope.io.glitch_lp=True; scope.io.glitch_hp=False
    scope.trigger.triggers='tio3'; scope.io.tio3='high_z'
    scope.io.tio1=True; scope.io.tio2='high_z'; setattr(scope.io,NRST,'high_z')
    scope.io.target_pwr=True; time.sleep(0.3)
    return scope,g

def run(scope,g,s,held,anchor):
    J.feed(cut=not held); J.sig_anchor(anchor)
    mins=[]
    for _ in range(N):
        J.sig_arm(); g.ext_offset=EXT; scope.arm()
        scope.io.target_pwr=False; time.sleep(0.005); scope.io.target_pwr=True
        try: scope.capture()
        except Exception: pass
        time.sleep(0.03)
        try: mins.append(float(s.ask('C1:PAVA? MIN').split(',')[-1].strip().rstrip('V')))
        except Exception: pass
    tag='HELD' if held else 'CUT'
    print(f'[=] feed {tag:4s} (anchor {anchor}) ext={EXT}: VCAP dips -> {[round(m,3) for m in mins]}  min={min(mins) if mins else None}',flush=True)
    return min(mins) if mins else None

def main():
    s=vxi11.Instrument('10.11.13.220')
    s.write('C1:TRA ON'); s.write('C1:VDIV 500MV'); s.write('C1:CPL D1M'); s.write('C1:OFST -1V')
    s.write('C2:TRA ON'); s.write('C2:VDIV 1V');    s.write('C2:CPL D1M'); s.write('C2:OFST -1.65V')
    s.write('TDIV 100US'); time.sleep(0.2)
    scope,g=setup_scope()
    print('[.] --- feed HELD (re-glitch condition), nRST anchor ---',flush=True)
    dh=run(scope,g,s,held=True,anchor='nrst')
    try:
        raw=s.ask_raw(b'SCDP'); open(PNG.replace('.png','.bmp'),'wb').write(raw)
        from PIL import Image; Image.open(PNG.replace('.png','.bmp')).convert('RGB').save(PNG); print('[+]',PNG,flush=True)
    except Exception as e: print('[!] scdp',e)
    print('[.] --- feed CUT (downgrade condition), VCAP anchor ---',flush=True)
    dc=run(scope,g,s,held=False,anchor='vcap')
    print(f'[***] feed-HELD dip min={dh}  vs  feed-CUT dip min={dc}',flush=True)
    if dh is not None and dc is not None:
        if dh > dc+0.3: print('[!!!] feed HELD dip is MUCH shallower -> feed too stiff for crowbar -> ADD SERIES R on feed',flush=True)
        else: print('[+] feed-held crowbar dips VCAP fine -> re-glitch window is just elsewhere (sweep wider / other blip)',flush=True)
    J.feed(cut=False); scope.io.target_pwr=False
    try: scope.dis()
    except Exception: pass

if __name__=='__main__':
    main()
