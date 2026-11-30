#!/usr/bin/env python
"""vcap_anchor_check.py - confirm the VCAP-rise anchor on a REAL power-cycle POR.
NO crowbar. CH1=VCAP (glitch SMA node), CH2=nRST.

  A. does target_pwr off/on actually ramp VCAP 0->1.2V?  (screenshot + PAVA)
  B. does the Siglent TRIGGER on VCAP-rise @0.6V?         (SINGLE->STOP)
  C. does TRIG OUT reach CW tio3?  + no-POR control
"""
import time, vxi11, chipwhisperer as cw
import fpb_jg_dump as J
NRST=J.NRST
PNG='/home/tdaly/trezor-btc/storage-sim/glitch-results/2026-11-29_vcap_por.png'

def main():
    J.feed(cut=True)
    s=vxi11.Instrument('10.11.13.220')
    s.write('C1:TRA ON'); s.write('C1:VDIV 500MV'); s.write('C1:CPL D1M'); s.write('C1:OFST -1V')
    s.write('C2:TRA ON'); s.write('C2:VDIV 1V');    s.write('C2:CPL D1M'); s.write('C2:OFST -1.65V')
    s.write('C1:TRSL POS'); s.write('TRSE EDGE,SR,C1,HT,OFF'); s.write('C1:TRLV 0.6V')
    s.write('TDIV 200US'); time.sleep(0.2)
    print('[.] C1:TRLV?', s.ask('C1:TRLV?').strip(), '| TRSE', s.ask('TRSE?').strip(), flush=True)

    scope=cw.scope(); scope.io.tio3='high_z'; setattr(scope.io,NRST,'high_z')
    scope.io.target_pwr=True; time.sleep(0.4)
    def por(off_ms=150):
        setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False; time.sleep(off_ms/1000.)
        scope.io.target_pwr=True

    # A. AUTO: see VCAP ramp + screenshot
    s.write('TRMD SINGLE'); time.sleep(0.3)
    por(); time.sleep(0.4)
    print('[A] TRMD?', s.ask('TRMD?').strip(), flush=True)
    for ch in ('C1','C2'):
        mn=s.ask(f'{ch}:PAVA? MIN').split(',')[-1].strip(); mx=s.ask(f'{ch}:PAVA? MAX').split(',')[-1].strip()
        print(f'    {ch}: MIN={mn} MAX={mx}', flush=True)
    try:
        raw=s.ask_raw(b'SCDP'); open(PNG.replace('.png','.bmp'),'wb').write(raw)
        from PIL import Image; Image.open(PNG.replace('.png','.bmp')).convert('RGB').save(PNG); print('[+]',PNG,flush=True)
    except Exception as e: print('[!] scdp',e)

    # B. Siglent triggers on VCAP-rise?
    bhit=0; N=8
    for _ in range(N):
        s.write('TRMD SINGLE'); time.sleep(0.1); por(); time.sleep(0.35)
        if s.ask('TRMD?').strip().endswith('STOP'): bhit+=1
    print(f'[B] Siglent triggered on VCAP-rise: {bhit}/{N}', flush=True)

    # C. TRIG OUT -> tio3 ? + control (no POR)
    g=scope.glitch; g.clk_src='clkgen'; g.trigger_src='manual'
    scope.clock.clkgen_freq=100e6; time.sleep(0.5)
    scope.adc.samples=5000; scope.adc.decimate=1; scope.adc.timeout=0.5
    scope.trigger.triggers='tio3'; scope.adc.basic_mode='rising_edge'
    ctrl=0
    for _ in range(5):
        s.write('TRMD SINGLE'); time.sleep(0.05); scope.arm(); time.sleep(0.3)
        try: ctrl += 0 if scope.capture() else 1
        except Exception: pass
    hit=0
    for _ in range(N):
        s.write('TRMD SINGLE'); time.sleep(0.05); scope.arm(); por(); time.sleep(0.1)
        try: hit += 0 if scope.capture() else 1
        except Exception: pass
    print(f'[C] CW tio3: POR={hit}/{N}  control(no-POR)={ctrl}/5', flush=True)

    setattr(scope.io,NRST,'high_z')
    try: scope.dis()
    except Exception: pass

if __name__=='__main__':
    main()
