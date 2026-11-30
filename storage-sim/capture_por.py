#!/usr/bin/env python
"""capture_por.py - THE gating test: does the feed-HELD blip actually reset the chip?
Single feed-held 5ms blip, trigger on nRST falling (blip start). Read:
  - nRST LOW level + release edge: a chip-driven reset slams nRST to ~0 and releases
    sharply; a non-reboot shows only a weak RC sag/wiggle.
  - VCAP: does the feed hold it up (SRAM safe) through the blip.
(No VDD channel yet - CH1=VCAP, CH2=nRST. Move CH1->VDD for the definitive VDD-sag read.)
Env: BLIP_MS(5) N(3)
"""
import os, time, vxi11, numpy as np, chipwhisperer as cw
import fpb_jg_dump as J
NRST=J.NRST; BLIP=float(os.environ.get('BLIP_MS',5))/1000.; N=int(os.environ.get('N',3))
PNG='/home/tdaly/trezor-btc/storage-sim/glitch-results/2026-11-30_por_check.png'

def main():
    s=vxi11.Instrument('10.11.13.220')
    s.write('C1:TRA ON'); s.write('C1:VDIV 500MV'); s.write('C1:CPL D1M'); s.write('C1:OFST -1V')    # VCAP
    s.write('C2:TRA ON'); s.write('C2:VDIV 1V');    s.write('C2:CPL D1M'); s.write('C2:OFST -1.65V')  # nRST
    s.write('C2:TRSL NEG'); s.write('TRSE EDGE,SR,C2,LT,OFF'); s.write('C2:TRLV 2.0V')  # falling = blip start
    s.write('TDIV 1MS')
    try: s.write('TRDL 0')
    except Exception: pass
    time.sleep(0.2)
    print(f'[.] C2:TRLV? {s.ask("C2:TRLV?").strip()}  Slope {s.ask("TRSE?").strip()}',flush=True)
    scope=cw.scope(); setattr(scope.io,NRST,'high_z'); scope.io.tio3='high_z'
    J.feed(cut=False); scope.io.target_pwr=True; time.sleep(0.4)
    def wf(ch,vdiv,off):
        raw=s.ask_raw(f'{ch}:WF? DAT2'.encode()); i=raw.find(b'#'); L=int(chr(raw[i+1])); n=int(raw[i+2:i+2+L])
        d=raw[i+2+L:i+2+L+n]; return np.frombuffer(d,dtype=np.int8).astype(float)*(vdiv/25.0)-off
    for k in range(N):
        s.write('TRMD SINGLE'); time.sleep(0.15)
        setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False; time.sleep(BLIP); scope.io.target_pwr=True
        time.sleep(0.5)
        if not s.ask('TRMD?').strip().endswith('STOP'):
            print(f'  blip {k}: scope did not trigger (nRST did not fall through 2.0V!)',flush=True); continue
        c1=wf('C1',0.5,-1.0); c2=wf('C2',1.0,-1.65)
        print(f'  blip {k}: nRST min={c2.min():.2f}V max={c2.max():.2f}V | VCAP min={c1.min():.2f}V max={c1.max():.2f}V',flush=True)
    try:
        raw=s.ask_raw(b'SCDP'); open(PNG.replace('.png','.bmp'),'wb').write(raw)
        from PIL import Image; Image.open(PNG.replace('.png','.bmp')).convert('RGB').save(PNG); print('[+]',PNG,flush=True)
    except Exception as e: print('[!] scdp',e)
    print('[=] READ: nRST min near 0V + sharp release = chip reset (POR likely). nRST stays high / weak sag = NO reboot.',flush=True)
    print('[=]       VCAP staying ~1.1-1.2V = feed holds (SRAM safe).',flush=True)
    J.feed(cut=False); scope.io.target_pwr=False
    try: scope.dis()
    except Exception: pass

if __name__=='__main__':
    main()
