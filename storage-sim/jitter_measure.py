#!/usr/bin/env python
"""jitter_measure.py - quantify the nRST anchor jitter the re-glitch actually sees.

EXACT re-glitch conditions: feed HELD, 5ms power blip, Siglent armed SINGLE before
the blip (= how sig_arm works), triggering on nRST@1.5V RISING (C2) = the anchor t0.
For N blips, capture the C2(nRST) waveform and measure the delay from t0 to where
nRST crosses 2.0 / 2.3 / 3.0 V (toward reset-release, which gates the OBL the glitch
targets). The SPREAD (max-min) and std of that delay = the timing jitter between the
anchor and the glitch target.

Compare to: the downgrade lands over a ~200-ext (~2us) window on the VCAP anchor.
If the nRST jitter >> 2us, that explains the overnight no-land (anchor, not window).
If the nRST jitter << 2us, the anchor is actually tight -> the no-land was window or
crowbar-recovery, NOT jitter.

Env: N(30) BLIP_MS(5)
Run: /home/tdaly/.cwvenv/bin/python jitter_measure.py
"""
import os, time, vxi11, numpy as np, chipwhisperer as cw
import fpb_jg_dump as J
NRST=J.NRST; N=int(os.environ.get('N',40)); BLIP=float(os.environ.get('BLIP_MS',5))/1000.

def main():
    s=vxi11.Instrument('10.11.13.220')
    s.write('C1:TRA ON'); s.write('C1:VDIV 500MV'); s.write('C1:CPL D1M'); s.write('C1:OFST -1V')   # VCAP (monitor)
    s.write('C2:TRA ON'); s.write('C2:VDIV 1V');    s.write('C2:CPL D1M'); s.write('C2:OFST -1.65V') # nRST (trigger)
    s.write('C2:TRSL POS'); s.write('TRSE EDGE,SR,C2,HT,OFF'); s.write('C2:TRLV 1.5V')
    s.write('TDIV 100US')
    try: s.write('TRDL 0')                 # trigger at record center so t=0 == nRST@1.5V
    except Exception: pass
    time.sleep(0.2)
    got=s.ask('C2:TRLV?').strip()
    if '1.5' not in got: raise SystemExit(f'[!] C2:TRLV readback {got} != 1.5V, abort')
    print(f'[.] trigger nRST@1.5V (C2 rising), {N} feed-held {BLIP*1000:.0f}ms blips',flush=True)
    scope=cw.scope(); setattr(scope.io,NRST,'high_z'); scope.io.tio3='high_z'
    J.feed(cut=False)                      # HELD (exact re-glitch condition)
    scope.io.target_pwr=True; time.sleep(0.4)

    def wf(ch,vdiv,off):
        raw=s.ask_raw(f'{ch}:WF? DAT2'.encode()); i=raw.find(b'#'); L=int(chr(raw[i+1])); n=int(raw[i+2:i+2+L])
        d=raw[i+2+L:i+2+L+n]; return np.frombuffer(d,dtype=np.int8).astype(float)*(vdiv/25.0)-off

    d20=[]; d23=[]; d30=[]; got_n=0
    for k in range(N):
        setattr(scope.io,NRST,'high_z')
        s.write('TRMD SINGLE'); time.sleep(0.09)          # arm BEFORE blip = exactly sig_arm()
        scope.io.target_pwr=False; time.sleep(BLIP)
        scope.io.target_pwr=True                          # reboot -> nRST rises -> trigger (t0)
        time.sleep(0.35)
        if not s.ask('TRMD?').strip().endswith('STOP'): continue
        c2=wf('C2',1.0,-1.65); Np=len(c2); dt=(100e-6*14)/Np; t=(np.arange(Np)-Np/2)*dt
        def cross(lv):
            c=np.where((c2[:-1]<lv)&(c2[1:]>=lv))[0]
            # first POSITIVE-time crossing (after the t0=1.5V trigger at center)
            for idx in c:
                if t[idx]>=0: return t[idx]*1e6
            return None
        a,b,cc=cross(2.0),cross(2.3),cross(3.0)
        if a is not None: d20.append(a)
        if b is not None: d23.append(b)
        if cc is not None: d30.append(cc)
        got_n+=1

    def rep(a,name):
        if len(a)<3: print(f'[=] {name}: only {len(a)} samples'); return
        a=np.array(a)
        print(f'[=] {name}:  n={len(a)}  mean={a.mean():.1f}us  std={a.std():.1f}us  '
              f'spread(max-min)={a.max()-a.min():.1f}us  => jitter ~{(a.max()-a.min())*100:.0f} ext',flush=True)
    print(f'[.] captured {got_n}/{N} good triggers',flush=True)
    rep(d20,'nRST 1.5V->2.0V')
    rep(d23,'nRST 1.5V->2.3V (approx reset-release)')
    rep(d30,'nRST 1.5V->3.0V (near rail)')
    print('[.] REFERENCE: downgrade lands over ~2us (~200 ext). If spread >> 2us -> anchor IS the problem.',flush=True)
    J.feed(cut=False); scope.io.target_pwr=False
    try: scope.dis()
    except Exception: pass

if __name__=='__main__':
    main()
