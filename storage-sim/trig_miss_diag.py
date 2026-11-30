#!/usr/bin/env python
"""trig_miss_diag.py - MEASUREMENT ONLY (no glitch armed): why does an nRST-anchored trigger miss ~1/3 of shots?

Seen 2026-11-30 (reglitch_early.py MODE=por, anchor nRST@0.5V): the CW saw a trigger on only 548/822
power cycles, misses spaced 2-5 shots apart (too regular for chance). The VCAP-anchored downgrade
(land_rdp1) triggers 100%. Two candidate causes, separated here with the SAME trigger level:
  ARMFIRST=1  order of reglitch_early / retune_reglitch: TRMD SINGLE while nRST is still HIGH, then
              power off 200ms, then on.
  ARMFIRST=0  order of land_rdp1 / bootframe_por: power off first, TRMD SINGLE while nRST is LOW, then on.
Per cycle (feed CUT, full power cycle): did the SCOPE trigger (TRMD? == STOP), and where nRST crosses
LVL and VCAP crosses 0.6V sit in the record relative to the trigger point (record centre). A trigger
at the right moment shows both just BEFORE the centre.

Env: N(30) LVL(0.5) ARMFIRST(1)
Run: /home/tdaly/.cwvenv/bin/python trig_miss_diag.py
"""
import os, time, vxi11, numpy as np, chipwhisperer as cw
import fpb_jg_dump as J
NRST=J.NRST
N=int(os.environ.get('N',30)); LVL=float(os.environ.get('LVL','0.5')); ARMFIRST=int(os.environ.get('ARMFIRST','1'))
TDIV=100e-6; DIVS=14.0

def wf(s,ch,vdiv,off):
    raw=s.ask_raw(f'{ch}:WF? DAT2'.encode()); i=raw.find(b'#')
    L=int(chr(raw[i+1])); n=int(raw[i+2:i+2+L])
    return np.frombuffer(raw[i+2+L:i+2+L+n],dtype=np.int8).astype(float)*(vdiv/25.0)-off
def first_above(t,y,lv):
    idx=np.where((y[:-1]<lv)&(y[1:]>=lv))[0]
    return float(t[idx[0]]*1e6) if len(idx) else None

def main():
    s=vxi11.Instrument(J.SIG_IP)
    s.write('C1:TRA ON'); s.write('C1:VDIV 500MV'); s.write('C1:CPL D1M'); s.write('C1:OFST -1V')
    s.write('C2:TRA ON'); s.write('C2:VDIV 1V');    s.write('C2:CPL D1M'); s.write('C2:OFST -1.65V')
    s.write('C2:TRSL POS'); s.write('TRSE EDGE,SR,C2,HT,OFF'); s.write(f'C2:TRLV {LVL}V')
    s.write('TDIV 100US')
    try: s.write('TRDL 0')
    except Exception: pass
    time.sleep(0.3)
    got=s.ask('C2:TRLV?').strip()
    if LVL not in [round(float(x.rstrip('V')),2) for x in got.split()[1:]]: raise SystemExit(f'[!] C2:TRLV readback {got}, abort')
    print(f'[.] ARMFIRST={ARMFIRST}  trigger C2 (nRST) rising @ {got}  N={N}; NO glitch armed',flush=True)
    scope=cw.scope(); setattr(scope.io,NRST,'high_z'); scope.io.tio3='high_z'
    J.feed(cut=True); J.boot0(high=True)
    scope.io.target_pwr=True; time.sleep(0.4)
    pat=''; rows=[]
    for k in range(N):
        if ARMFIRST:
            s.write('TRMD SINGLE'); time.sleep(0.09)
            setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False; time.sleep(0.2)
        else:
            setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False; time.sleep(0.2)
            s.write('TRMD SINGLE'); time.sleep(0.1)
        scope.io.target_pwr=True; time.sleep(0.4)
        stop=s.ask('TRMD?').strip().endswith('STOP'); pat+='.' if stop else 'x'
        if stop:
            c1=wf(s,'C1',0.5,-1.0); c2=wf(s,'C2',1.0,-1.65); n=min(len(c1),len(c2))
            t=(np.arange(n)-n/2)*(TDIV*DIVS/n)
            rows.append((first_above(t,c2[:n],LVL),first_above(t,c1[:n],0.6),float(c2[:n].max()),float(c1[:n].max())))
    a=np.array(rows,dtype=float)
    print(f'[=] scope triggered {pat.count(".")}/{N}   pattern[{pat}]',flush=True)
    if len(a):
        for i,nm in enumerate(('nRST@LVL vs trigger point','VCAP@0.6V vs trigger point','nRST max in record','VCAP max in record')):
            c=a[:,i]; c=c[~np.isnan(c)]
            print(f'    {nm:28s} n={len(c)} mean={c.mean():+.1f} std={c.std():.1f} min={c.min():+.1f} max={c.max():+.1f}',flush=True)
        off=[r for r in rows if not (-25<=r[0]<=5)]
        print(f'    records with nRST@LVL NOT within [-25,+5]us of the trigger point: {len(off)}  {off[:5]}',flush=True)
    J.feed(cut=True); scope.io.target_pwr=False
    try: scope.dis()
    except Exception: pass

if __name__=='__main__':
    main()
