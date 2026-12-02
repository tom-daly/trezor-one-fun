#!/usr/bin/env python
"""boot_profile.py - MEASUREMENT ONLY, no glitch: when does the chip start executing after power-on,
in the same time frame the downgrade glitch is timed in?

WHY (the question of 2026-12-01: "we get SWD but not UART - why?"): every published recipe times its
glitch from the START OF BOOTROM EXECUTION and fires 170-200 us later:
  Kraken       ~170 us into BootROM execution -> JTAG/SWD re-enabled;  ~180 us -> the BootROM bootloader
  VoidStar     194-197.5 us after the reset line rises (their CW triggers on the reset line itself)
  mkesenheimer ~176 us (SWD) / "10 us later, ~180 us" (bootloader) after V_CAP rises
In our rig the reset line is still rising when our landing glitch fires. MEASURED on the target
chip 2026-11-30 (bootframe_por.py, 6/6 triggers): core rail snaps up at t=0, nRST reaches
0.5 / 1.0 / 1.5 V at +59 / +133 / +235 us, and the downgrade lands at +201..202 us.
Where the chip actually starts executing in this frame has never been measured on this chip.
This script measures it the way Kraken describes: "measuring the power consumption of the device
and [the] time that it takes for an initial rise in power consumption".

WHAT IT DOES: N clean power cycles (feed CUT, BOOT0 high, nothing armed, both crowbar MOSFETs off),
each captured on the CW-Lite's own current trace (its ADC), triggered by the SAME Siglent VCAP@0.6 V
edge the glitch's ext_offset is counted from. Prints the averaged trace in 10 us bins (100 us bins
beyond 1 ms), the first step that stands out of the noise and the largest step; writes the average
to glitch-results/boot_profile_<time>.csv. No SWD, no UART, no glitch, no BOOT0 change.

Sample clock: adc_src clkgen_x1 at clkgen 100 MHz with decimate 10 -> one sample per 100 ns,
24400 samples = 2.44 ms. If the trace turns out to be 610 us long instead (4x faster ADC clock),
the table still prints; the end-of-trace time printed below shows which it is.

Env: N(16) BOOT0(1)
Run (from storage-sim):  /home/tdaly/.cwvenv/bin/python -u boot_profile.py
End state: as found by it except BOOT0 (left at the BOOT0 setting above), feed CUT, target off.
"""
import os, time, signal, numpy as np, chipwhisperer as cw
import fpb_jg_dump as J
try: signal.signal(signal.SIGINT,signal.default_int_handler)   # a background launch inherits 'ignore' for SIGINT; restore it
except Exception: pass
N=int(os.environ.get('N','16')); BOOT0=os.environ.get('BOOT0','1')=='1'
NRST=J.NRST

def bins_and_steps(m,sem,dt):
    """10 us bins to 1 ms, then 100 us bins. Returns [(t_us, mean, sem)], first standout step, largest step."""
    edges=list(range(0,1001,10))+list(range(1100,2451,100))
    out=[]
    for a,b in zip(edges,edges[1:]):
        i0,i1=int(round(a*1e-6/dt)),min(int(round(b*1e-6/dt)),m.size)
        if i0>=m.size: break
        out.append((a,float(m[i0:i1].mean()),float(np.sqrt((sem[i0:i1]**2).mean())),i1-i0))
    step=[out[k+1][1]-out[k][1] for k in range(len(out)-1)]
    noise=[max(out[k+1][2],out[k][2],1e-9) for k in range(len(out)-1)]
    spread=max(o[1] for o in out)-min(o[1] for o in out)
    first=None
    for k in range(len(step)):
        if abs(step[k])>8*noise[k] and abs(step[k])>0.05*spread: first=out[k+1][0]; break
    big=int(np.argmax(np.abs(step))) if step else None
    return out,first,(None if big is None else (out[big+1][0],step[big],noise[big]))

def main():
    scope=cw.scope(); scope.clock.clkgen_freq=100e6                 # clkgen FIRST
    for _ in range(30):
        if scope.clock.adc_locked: break
        time.sleep(0.2)
    try: scope.clock.adc_src='clkgen_x1'; scope.clock.reset_adc(); time.sleep(0.3)
    except Exception: pass
    scope.adc.samples=24400; scope.adc.offset=0; scope.adc.basic_mode='rising_edge'; scope.adc.decimate=10; scope.adc.timeout=0.5
    scope.trigger.triggers='tio3'; scope.io.tio3='high_z'
    scope.io.tio1='high_z'; scope.io.tio2='high_z'; setattr(scope.io,NRST,'high_z')
    scope.io.glitch_lp=False; scope.io.glitch_hp=False                 # crowbar MOSFETs off: no pulse is possible
    J.feed(cut=True); J.boot0(high=BOOT0)
    setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False; time.sleep(0.3)
    fs=float(scope.clock.adc_freq)                                 # the device-reported ADC clock, not an assumption
    dt=scope.adc.decimate/fs
    print(f'[.] boot_profile: MEASUREMENT ONLY - {N} clean power cycles, no glitch (crowbar MOSFETs off), BOOT0 {"high" if BOOT0 else "low"}, feed CUT.',flush=True)
    print(f'[.] current trace on the CW-Lite ADC, triggered by the same Siglent VCAP@0.6 V edge the glitch is timed from;'
          f' ADC clock {fs/1e6:.2f} MHz / decimate {scope.adc.decimate} = one sample per {dt*1e9:.0f} ns,'
          f' {scope.adc.samples} samples = {scope.adc.samples*dt*1e3:.2f} ms;  gain {getattr(scope.gain,"db","?")} dB',flush=True)
    J.sig_anchor('vcap')
    traces=[]; nmiss=0
    try:
        for i in range(N):
            setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False; time.sleep(J.OFF_MS/1000.)
            J.sig_arm(); scope.io.target_pwr=True
            try:
                if scope.capture(): nmiss+=1; continue      # capture(): True = it timed out, no trigger (ChipWhisperer 6.0.0 docstring)
            except Exception as e:
                nmiss+=1; continue
            tr=np.asarray(scope.get_last_trace(),dtype=float)
            if tr.size<1000: print(f'[!] shot {i+1}: short trace ({tr.size} samples)',flush=True); continue
            traces.append(tr)
        if not traces: raise SystemExit(f'[!] no trace captured (trigger missing on {nmiss}/{N} power cycles)')
        n=min(t.size for t in traces); A=np.vstack([t[:n] for t in traces]); m=A.mean(0); sem=A.std(0,ddof=1)/np.sqrt(A.shape[0]) if A.shape[0]>1 else A.std(0)
        print(f'[=] {A.shape[0]} traces averaged (trigger missing on {nmiss}/{N});  trace min {m.min():.4f}  max {m.max():.4f} (ADC full scale is 0..1;'
              f' a mean at 0.0000 or 1.0000 would be saturated);  first sample {m[0]:.4f}',flush=True)
        print('[.] time = us after the core rail crosses 0.6 V (the glitch ext_offset axis / 100).  Marks measured on this chip 2026-11-30:'
              ' nRST 0.5 V +59 us, 1.0 V +133 us, 1.5 V +235 us;  the downgrade lands at +201..202 us.',flush=True)
        out,first,big=bins_and_steps(m,sem,dt)
        lo=min(o[1] for o in out); hi=max(o[1] for o in out); span=max(hi-lo,1e-9)
        print(f'    t (us)   mean    +/- noise  (0..1 ADC units; bar spans {lo:.4f} .. {hi:.4f})',flush=True)
        for t,mean_,e,nsub in out:
            bar='#'*int(round(40*(mean_-lo)/span))
            print(f'   {t:6d}  {mean_:.4f}  +/-{e:.4f}  |{bar:<40}|',flush=True)
        print(f'[=] first step out of the noise: {"at +%.0f us" % first if first is not None else "none found"};'
              f'  largest step: {"at +%.0f us (%+.4f, noise %.4f)" % big if big else "none"}  <- read these with the table, they are not a verdict.',flush=True)
        stamp=time.strftime('%H%M%S')
        try:
            os.makedirs('glitch-results',exist_ok=True)
            f=f'glitch-results/boot_profile_{stamp}.csv'
            np.savetxt(f,np.column_stack([np.arange(n)*dt*1e6,m,sem]),delimiter=',',header='t_us,adc_mean,adc_sem',comments='',fmt='%.2f')
            print(f'[=] averaged trace written to {f}',flush=True)
        except Exception as e: print(f'[!] could not write the trace: {type(e).__name__} {e}',flush=True)
    finally:
        try:    # leave: BOOT0 as set above, feed CUT, target off
            J.boot0(high=BOOT0); J.feed(cut=True); scope.io.target_pwr=False
        except Exception as e: print(f'[!] cleanup: {type(e).__name__} {e}',flush=True)
        try: scope.dis()
        except Exception: pass

if __name__=='__main__':
    main()
