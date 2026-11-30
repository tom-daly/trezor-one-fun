#!/usr/bin/env python
"""vcapdip_bringup.py - can the Siglent trigger on the ~48mV VCAP reboot-dip?
feed HELD, blip, trigger CH1 VCAP FALLING at TRLV (just below the ~1.18V flat).
If it triggers consistently AND at a repeatable time, the dip is a usable tight
anchor right at the OBL. NO crowbar.

Env: TRLV(1.16) N(12) BLIP_MS(5)
"""
import os, time, vxi11, numpy as np, chipwhisperer as cw
import fpb_jg_dump as J
NRST=J.NRST; TRLV=float(os.environ.get('TRLV',1.16)); N=int(os.environ.get('N',12))
BLIP=float(os.environ.get('BLIP_MS',5))/1000.
PNG='/home/tdaly/trezor-btc/storage-sim/glitch-results/2026-11-30_vcapdip.png'

def main():
    s=vxi11.Instrument('10.11.13.220')
    s.write('C1:TRA ON'); s.write('C1:VDIV 20MV'); s.write('C1:CPL D1M'); s.write('C1:OFST -1.15V')  # zoom VCAP
    s.write('C2:TRA ON'); s.write('C2:VDIV 1V');   s.write('C2:CPL D1M'); s.write('C2:OFST -1.65V')
    s.write('C1:TRSL NEG'); s.write('TRSE EDGE,SR,C1,LT,OFF')   # FALLING on C1 (dip)
    s.write(f'C1:TRLV {TRLV}V'); s.write('TDIV 100US'); time.sleep(0.2)
    got=s.ask('C1:TRLV?').strip()
    print(f'[.] C1:TRLV? -> {got}  TRSE -> {s.ask("TRSE?").strip()}',flush=True)
    scope=cw.scope(); scope.io.tio3='high_z'; setattr(scope.io,NRST,'high_z')
    J.feed(cut=False)                  # HELD
    scope.io.target_pwr=True; time.sleep(0.4)
    hit=0
    for i in range(N):
        # arm DURING the stable VDD-off window so the LDO->feed handoff dip is already
        # past and the REBOOT dip (on VDD-return, at the OBL) is the first falling edge.
        setattr(scope.io,NRST,'high_z')
        scope.io.target_pwr=False; time.sleep(0.05)       # blip start; handoff dip passes
        s.write('TRMD SINGLE'); time.sleep(0.1)            # arm now (VDD still off, feed holds VCAP)
        scope.io.target_pwr=True                           # reboot -> reboot dip -> trigger
        time.sleep(0.35)
        if s.ask('TRMD?').strip().endswith('STOP'): hit+=1
    print(f'[=] Siglent triggered on VCAP-dip: {hit}/{N}',flush=True)
    # screenshot the last catch so we can SEE what it locked onto
    try:
        raw=s.ask_raw(b'SCDP'); open(PNG.replace('.png','.bmp'),'wb').write(raw)
        from PIL import Image; Image.open(PNG.replace('.png','.bmp')).convert('RGB').save(PNG); print('[+]',PNG,flush=True)
    except Exception as e: print('[!] scdp',e)
    if hit>=N*0.7: print('[+] dip is a usable trigger -> proceed to VCAP-dip hammer',flush=True)
    else: print('[-] dip too weak/noisy to trigger reliably -> skip exp1, focus on nRST exhaust',flush=True)
    scope.io.target_pwr=False
    try: scope.dis()
    except Exception: pass

if __name__=='__main__':
    main()
