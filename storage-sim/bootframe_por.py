#!/usr/bin/env python
"""bootframe_por.py - MEASUREMENT ONLY (no glitch is fired): where is nRST while the core comes up?

Feed CUT, real power-cycle POR - the frame the downgrade lands in (RDP1 at VCAP-rise + ~202us).
Siglent triggers on CH1 = VCAP rising @0.6V (the proven downgrade anchor, t=0); CH2 = nRST is
recorded. For N power cycles, relative to t=0, print:
  - VCAP level before / after and its own 0.6V crossing   (sanity: CH1 really sits on VCAP)
  - nRST level before the trigger, its ramp start, first crossing of 0.2 / 0.5 / 1.0 / 1.5V
WHY: if nRST reaches 1.5V only AFTER +202us, then an anchor on nRST@1.5V sits behind its own
target and ext_offset >= 0 can never reach the option-byte load.

Env: N(6) OFFMS(250)
Run: /home/tdaly/.cwvenv/bin/python bootframe_por.py
"""
import os, time, vxi11, numpy as np, chipwhisperer as cw
import fpb_jg_dump as J
NRST=J.NRST
N=int(os.environ.get('N',6)); OFFMS=int(os.environ.get('OFFMS',250))
TDIV=100e-6; DIVS=14.0; LEVELS=(0.2,0.5,1.0,1.5)
TAG=os.path.join(J.HERE,'glitch-results','2026-11-30_bootframe_por')
FMT=lambda x: 'n/a' if x is None else f'{x:+.0f}us'

def wf(s,ch,vdiv,off):
    # house DAT2 decode (same scales as jitter_measure.py / capture_por.py)
    raw=s.ask_raw(f'{ch}:WF? DAT2'.encode()); i=raw.find(b'#')
    L=int(chr(raw[i+1])); n=int(raw[i+2:i+2+L])
    d=raw[i+2+L:i+2+L+n]
    return np.frombuffer(d,dtype=np.int8).astype(float)*(vdiv/25.0)-off

def first_above(t,y,lv,t0):
    idx=np.where((t[:-1]>=t0)&(y[:-1]<lv)&(y[1:]>=lv))[0]
    return float(t[idx[0]]*1e6) if len(idx) else None

def screenshot(s,path):
    raw=s.ask_raw(b'SCDP'); open(path+'.bmp','wb').write(raw)
    from PIL import Image; Image.open(path+'.bmp').convert('RGB').save(path+'.png')
    return path+'.png'

def main():
    s=vxi11.Instrument(J.SIG_IP)
    # one VXI-11 link only; same vertical scales as the house scripts
    s.write('C1:TRA ON'); s.write('C1:VDIV 500MV'); s.write('C1:CPL D1M'); s.write('C1:OFST -1V')    # VCAP
    s.write('C2:TRA ON'); s.write('C2:VDIV 1V');    s.write('C2:CPL D1M'); s.write('C2:OFST -1.65V')  # nRST
    s.write('C1:TRSL POS'); s.write('TRSE EDGE,SR,C1,HT,OFF'); s.write('C1:TRLV 0.6V')  # TRSL before TRSE
    s.write('TDIV 100US')
    try: s.write('TRDL 0')                 # trigger point at record centre (house convention)
    except Exception: pass
    time.sleep(0.3)
    for q in ('C1:TRLV?','TRSE?','TDIV?','TRDL?','C1:OFST?','C2:OFST?'):
        print(f'[.] {q} -> {s.ask(q).strip()}',flush=True)
    got=s.ask('C1:TRLV?').strip()
    if '6.00E-01' not in got: raise SystemExit(f'[!] C1:TRLV readback {got} != 0.6V, abort')
    scope=cw.scope(); setattr(scope.io,NRST,'high_z'); scope.io.tio3='high_z'
    scope.io.tio1=True; scope.io.tio2='high_z'
    J.feed(cut=True); J.boot0(high=True)
    setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False; time.sleep(OFFMS/1000.)
    print(f'[.] feed CUT, BOOT0 high, {N} power cycles (off {OFFMS}ms); NO glitch armed',flush=True)
    rows=[]; ntrig=0
    for k in range(N):
        s.write('TRMD SINGLE'); time.sleep(0.1)          # armed AFTER the CW session is up
        scope.io.target_pwr=True; time.sleep(0.4)
        if not s.ask('TRMD?').strip().endswith('STOP'):
            print(f'  cyc {k}: scope did not trigger',flush=True)
        else:
            ntrig+=1
            c1=wf(s,'C1',0.5,-1.0); c2=wf(s,'C2',1.0,-1.65); n=min(len(c1),len(c2))
            c1=c1[:n]; c2=c2[:n]; t=(np.arange(n)-n/2)*(TDIV*DIVS/n)     # t=0 at record centre
            pre=t<-50e-6; post=t>400e-6
            v_b=float(np.median(c1[pre])); v_a=float(np.median(c1[post]))
            r_b=float(np.median(c2[pre])); r_a=float(np.median(c2[post]))
            tv=first_above(t,c1,0.6,-700e-6)                # us, relative to record centre
            if tv is None:
                print(f'  cyc {k}: VCAP never crosses 0.6V (before={v_b:.2f}V after={v_a:.2f}V) - is CH1 on VCAP?',flush=True)
            else:
                t0=tv*1e-6
                tr=first_above(t,c2,r_b+0.1,float(t.min())); lv={L:first_above(t,c2,L,float(t.min())) for L in LEVELS}
                rel=lambda x: None if x is None else x-tv
                r=rel(tr); cols=tuple(rel(lv[L]) for L in LEVELS); rows.append((tv,r)+cols)
                print(f'  cyc {k}: VCAP {v_b:.2f}->{v_a:.2f}V | nRST {r_b:.2f}->{r_a:.2f}V | VCAP@0.6V at t={tv:+.0f}us | '
                      f'nRST after VCAP-rise: start {FMT(r)}  ' + '  '.join(f'{L}V {FMT(c)}' for L,c in zip(LEVELS,cols)),flush=True)
        setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False; time.sleep(OFFMS/1000.)
    if len(rows)>=2:
        a=np.array(rows,dtype=float)
        names=('VCAP@0.6V vs centre','nRST ramp start')+tuple(f'nRST@{L}V' for L in LEVELS)
        for i,nm in enumerate(names):
            col=a[:,i]; col=col[~np.isnan(col)]
            if len(col): print(f'[=] {nm:22s} n={len(col)} mean={col.mean():+.0f}us std={col.std():.1f}us spread={col.max()-col.min():.0f}us',flush=True)
    print(f'[.] triggered {ntrig}/{N}; reference: downgrade lands at VCAP@0.6V + ~202us',flush=True)
    try: print('[+] screenshot', screenshot(s,TAG),flush=True)
    except Exception as e: print('[!] screenshot failed:',type(e).__name__,e,flush=True)
    # leave: target powered, feed CUT, BOOT0 high, no glitch armed
    setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=True; time.sleep(0.2)
    try: scope.dis()
    except Exception: pass

if __name__=='__main__':
    main()
