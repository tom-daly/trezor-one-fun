#!/usr/bin/env python
"""dip_shape.py - MEASUREMENT of the glitch itself on THIS chip: what one crowbar pulse does to the core rail (VCAP),
per REPEAT. It prints numbers and saves a screenshot per REPEAT; it judges nothing.

WHY (2026-12-01): every land so far has the same shape - option register 0xFF, flash / system memory / UID dead to
every reader - and the ST bootloader therefore cannot run in it. Whether that comes from the pulse being a
brown-out of the core rather than a notch is NOT known for this rig; the dip-depth table in FINDINGS (2026-11-11/13)
was taken on the practice-chip rig. This measures the notch here: depth, how long the rail stays down, how long
until it is back.

HOW: the Siglent stays anchored on VCAP rising through 0.6 V (TRIG OUT -> tio3, as in every run), with a small
horizontal delay (none: a positive TRDL made this scope stop at once on an empty record, 12:44 and 12:46), so the record is
+-7 divisions about the edge and the glitch must fall inside it. The glitch is fired EXT (default 150 = 1.5 us) after
that edge: the rail is up (MEASURED 12:45 on this chip: 1.0 V at +230 ns, 1.10 V at +426 ns, 1.15 V at +570 ns,
overshoot to 1.24 V), the chip is still held in reset (nRST is low until ~+200 us), so nothing is booted or changed.
CH1 on VCAP is the one probe allowed on the crowbar node (CLAUDE.md scope rule). No SWD, no UART.

Env: REPS(11,4,2,1) EXT(150) N(4) TDIV_NS(1000)
Run (from storage-sim):  /home/tdaly/.cwvenv/bin/python -u dip_shape.py
End state: BOOT0 high, feed CUT, target off, crowbar off, the Siglent back on the usual VCAP@0.6 V anchor.
"""
import os, time, vxi11, numpy as np, chipwhisperer as cw
import fpb_jg_dump as J
NRST=J.NRST
REPS=[int(x) for x in os.environ.get('REPS','11,4,2,1').split(',') if x.strip()]
EXT=int(os.environ.get('EXT','150')); N=int(os.environ.get('N','4')); TDIV=float(os.environ.get('TDIV_NS','1000'))*1e-9   # MEASURED 12:45: the rail is at ~1.15 V from +570 ns on; the scope gives 2 ns per point at 50 ns..1 us per div
DIVS=14.0; VDIV=0.5; OFST=-1.0
TAG=os.path.join(J.HERE,'glitch-results',time.strftime('%Y-%m-%d_%H%M%S')+'_dip')

def wf(s,ch):
    raw=s.ask_raw(f'{ch}:WF? DAT2'.encode()); i=raw.find(b'#')
    L=int(chr(raw[i+1])); n=int(raw[i+2:i+2+L])
    return np.frombuffer(raw[i+2+L:i+2+L+n],dtype=np.int8).astype(float)*(VDIV/25.0)-OFST

def analyse(t,y,t_g):
    """y in volts, t in seconds from the 0.6 V edge, t_g = when the glitch is fired. Before the edge the rail is at 0 V
    (the target was off) and it rises in ~0.6 us, so the idle level is taken just before the glitch."""
    m=(t>=t_g-0.5e-6)&(t<=t_g-0.1e-6); v_before=float(np.median(y[m])) if m.any() else float('nan')
    k=int(np.where(t>=t_g-0.5e-6)[0][0]); t=t[k:]; y=y[k:]
    i_min=int(np.argmin(y)); v_min=float(y[i_min]); t_min=float(t[i_min])
    out=dict(v_before=v_before,v_max=float(y.max()),v_min=v_min,t_min=t_min,t_end=float(t[-1]))
    low=np.where(y<0.9)[0]
    if len(low):
        i0,i1=int(low[0]),int(low[-1]); out.update(t_low0=float(t[i0]),t_low1=float(t[i1]),low_for=float(t[i1]-t[i0]))
        for lv in (1.0,1.10):
            a=np.where(y[i_min:]>=lv)[0]
            out[f'back_{lv:.2f}']=float(t[i_min:][a[0]]-t_min) if len(a) else None
        m2=(t>=t_min+0.4e-6)&(t<=t_min+0.6e-6); out['v_after']=float(np.median(y[m2])) if m2.any() else None
    return out

def main():
    scope=cw.scope(); scope.clock.clkgen_freq=100e6                 # the CW first, then the scope link
    for _ in range(30):
        if scope.clock.adc_locked: break
        time.sleep(0.2)
    try: scope.clock.adc_src='clkgen_x1'; scope.clock.reset_adc(); time.sleep(0.3)
    except Exception: pass
    scope.adc.samples=24400; scope.adc.offset=0; scope.adc.basic_mode='rising_edge'; scope.adc.decimate=10; scope.adc.timeout=0.5
    g=scope.glitch; g.clk_src='clkgen'; g.output='enable_only'; g.trigger_src='ext_single'
    g.width=40; g.offset=-45
    scope.io.glitch_lp=True; scope.io.glitch_hp=False
    scope.trigger.triggers='tio3'; scope.io.tio3='high_z'
    scope.io.tio1='high_z'; scope.io.tio2='high_z'; setattr(scope.io,NRST,'high_z')
    J.feed(cut=True); J.boot0(high=True)
    s=J._sigdev()                                              # ONE VXI-11 link: the rig library's
    setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False; time.sleep(0.3)
    print(f'[.] dip_shape: REPEAT {REPS}, glitch {EXT*10} ns after the core rail crosses 0.6 V, {N} power cycles each, no SWD, no UART.'
          f' TDIV {TDIV*1e9:.0f} ns, C1 500 mV/div, trigger at the record centre.',flush=True)
    try:
        for rep in REPS:
            rows=[]
            for k in range(N):
                # exactly the order that worked in the step-by-step check of 12:51
                setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False; time.sleep(0.3)
                s.write(f'TDIV {TDIV*1e9:.0f}NS'); s.write('TRDL 0'); J.sig_anchor('vcap'); s.write(f'TDIV {TDIV*1e9:.0f}NS'); s.write('TRDL 0'); time.sleep(0.3)
                s.write('TRMD SINGLE'); time.sleep(0.15)
                g.repeat=rep; g.ext_offset=EXT; scope.arm(); scope.io.target_pwr=True
                r=scope.capture()                              # False = the CW saw the anchor
                time.sleep(0.4)
                st=s.ask('TRMD?').strip()
                if not st.endswith('STOP'):
                    print(f'  R{rep} shot {k+1}: the scope did not trigger (TRMD {st}); capture() returned {r}',flush=True); continue
                y=wf(s,'C1'); n=len(y); dt=TDIV*DIVS/n; t=(np.arange(n)-n/2)*dt   # t = 0 at the 0.6 V edge
                res=analyse(t,y,EXT*10e-9); rows.append(res)
                print(f'  R{rep:<2d} shot {k+1}: CW saw the anchor: {not r}; rail before the glitch {res["v_before"]:.2f} V, at most {res["v_max"]:.2f} V;'
                      f'  MINIMUM {res["v_min"]:+.2f} V at {res["t_min"]*1e6:.3f} us (the glitch was due at {EXT*10e-9*1e6:.2f} us);'
                      f'  below 0.9 V for {res.get("low_for",float("nan"))*1e9:.0f} ns' + ''.join(f';  back above {lv}: '+('never in the record' if res.get(f"back_{lv:.2f}") is None else f'{res[f"back_{lv:.2f}"]*1e9:.0f} ns after the minimum') for lv in (1.0,1.10))
                      + f';  {res.get("v_after",float("nan")):.2f} V 0.4-0.6 us after the minimum   ({n} points, {dt*1e9:.1f} ns apart)',flush=True)
            if rows:
                print(f'[=] REPEAT {rep} ({rep*10} ns): minimum {min(x["v_min"] for x in rows):+.2f}..{max(x["v_min"] for x in rows):+.2f} V; below 0.9 V for '
                      + '/'.join(f'{x["low_for"]*1e9:.0f}' for x in rows) + ' ns; back above 1.0 V after '
                      + '/'.join('never' if x.get("back_1.00") is None else f'{x["back_1.00"]*1e9:.0f}' for x in rows) + ' ns',flush=True)
            try:
                raw=s.ask_raw(b'SCDP'); p=TAG+f'_R{rep}'; open(p+'.bmp','wb').write(raw)
                from PIL import Image; Image.open(p+'.bmp').convert('RGB').save(p+'.png'); print(f'    screenshot {p}.png',flush=True)
            except Exception as e: print(f'    [!] screenshot: {type(e).__name__} {e}',flush=True)
    finally:
        try:
            J.boot0(high=True); J.feed(cut=True); scope.io.target_pwr=False
            scope.io.glitch_lp=False; scope.io.glitch_hp=False
        except Exception as e: print(f'[!] cleanup: {type(e).__name__} {e}',flush=True)
        try:
            s.write('TDIV 200US'); s.write('TRDL 0')
        except Exception as e: print(f'[!] scope timebase: {type(e).__name__} {e}',flush=True)
        try: scope.dis()
        except Exception: pass

if __name__=='__main__':
    main()
