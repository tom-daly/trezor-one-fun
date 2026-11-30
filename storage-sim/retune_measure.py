#!/usr/bin/env python
"""retune_measure.py - capture ONE clean POR triggered on the new nRST-release
anchor, so we can read where VCAP comes up (=> the option-byte-load bracket)
relative to t0. NO glitch fired. feed CUT = clean POR.

CH1 = nRST (trigger, rising 1.5V).  CH2 = VCAP (if wired).
Screenshot -> glitch-results/2026-11-29_retune_por.png
"""
import time, vxi11, chipwhisperer as cw
import fpb_jg_dump as J
NRST=J.NRST
PNG='/home/tdaly/trezor-btc/storage-sim/glitch-results/2026-11-29_retune_por.png'

def main():
    J.feed(cut=True)                      # clean POR
    s=vxi11.Instrument('10.11.13.220')
    s.write('C1:TRA ON'); s.write('C1:VDIV 1V');   s.write('C1:CPL D1M'); s.write('C1:OFST -1.65V')
    s.write('C2:TRA ON'); s.write('C2:VDIV 500MV');s.write('C2:CPL D1M'); s.write('C2:OFST -1V')
    s.write('C1:TRSL POS'); s.write('TRSE EDGE,SR,C1,HT,OFF'); s.write('C1:TRLV 1.5V')
    s.write('TDIV 200US')                 # 2.8ms window - whole POR
    # trigger near left so we see t0..+2.8ms  (TRDL moves trigger; positive = pre-trigger left)
    try: s.write('TRDL -1.2MS')
    except Exception: pass
    s.write('TRMD SINGLE'); time.sleep(0.4)

    scope=cw.scope()                      # just to own target_pwr / NRST lines
    scope.io.target_pwr=True; time.sleep(0.2)
    # clean POR: power off (feed cut -> VCAP drops), then on -> nRST rises -> trigger
    scope.io.target_pwr=False; time.sleep(0.2)
    scope.io.target_pwr=True
    time.sleep(0.6)
    print('[.] TRMD?', s.ask('TRMD?').strip())
    for ch in ('C1','C2'):
        try:
            mn=s.ask(f'{ch}:PAVA? MIN').split(',')[-1].strip()
            mx=s.ask(f'{ch}:PAVA? MAX').split(',')[-1].strip()
            print(f'[=] {ch}: MIN={mn} MAX={mx}')
        except Exception as e: print(f'[!] {ch} pava:',e)
    try:
        raw=s.ask_raw(b'SCDP'); open(PNG.replace('.png','.bmp'),'wb').write(raw)
        from PIL import Image; Image.open(PNG.replace('.png','.bmp')).convert('RGB').save(PNG)
        print('[+] screenshot',PNG)
    except Exception as e: print('[!] scdp:',e)
    try: scope.dis()
    except Exception: pass

if __name__=='__main__':
    main()
