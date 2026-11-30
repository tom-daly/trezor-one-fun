#!/usr/bin/env python
"""retune_sweep.py - find the downgrade ext_offset on the NEW Siglent TRIG OUT
anchor (nRST-release -> TRIG OUT -> CW tio3). Reboot = nRST PULSE (the power-cycle
POR does NOT produce a triggerable edge on this rig; the nRST pulse does, 10/10).

Open question this answers: does RDP2->RDP1 downgrade on an nRST reset (vs POR)?
If RDP1 lands anywhere in the sweep -> yes, and we have the new offset.

Env: TRLV(1.5) EMIN(0) EMAX(80000) STEP(150) REPEAT(11) SHOTS(1) LOWMS(30)
Run: /home/tdaly/.cwvenv/bin/python retune_sweep.py
"""
import os, time, vxi11, chipwhisperer as cw
import fpb_jg_dump as J
NRST=J.NRST
TRLV=float(os.environ.get('TRLV',1.5)); EMIN=int(os.environ.get('EMIN',0)); EMAX=int(os.environ.get('EMAX',80000))
STEP=int(os.environ.get('STEP',150)); REPEAT=int(os.environ.get('REPEAT',11))
SHOTS=int(os.environ.get('SHOTS',1)); LOWMS=int(os.environ.get('LOWMS',30))

def main():
    J.feed(cut=True)
    s=vxi11.Instrument('10.11.13.220')
    s.write('C1:TRA ON'); s.write('C1:VDIV 1V'); s.write('C1:CPL D1M'); s.write('C1:OFST -1.65V')
    s.write('C1:TRSL POS'); s.write('TRSE EDGE,SR,C1,HT,OFF')
    s.write(f'C1:TRLV {TRLV}V'); time.sleep(0.2)
    print(f'[.] Siglent C1:TRLV? -> {s.ask("C1:TRLV?").strip()}',flush=True)
    s.write('TDIV 200US'); s.write('TRMD NORM'); time.sleep(0.3)

    scope=cw.scope(); scope.clock.clkgen_freq=100e6
    for _ in range(30):
        if scope.clock.adc_locked: break
        time.sleep(0.2)
    try: scope.clock.adc_src='clkgen_x1'; scope.clock.reset_adc(); time.sleep(0.3)
    except Exception: pass
    scope.adc.samples=24400; scope.adc.offset=0; scope.adc.basic_mode='rising_edge'; scope.adc.decimate=10; scope.adc.timeout=0.4
    g=scope.glitch; g.clk_src='clkgen'; g.output='enable_only'; g.trigger_src='ext_single'
    g.width=40; g.offset=-45; g.repeat=REPEAT
    scope.io.glitch_lp=True; scope.io.glitch_hp=False
    scope.trigger.triggers='tio3'; scope.io.tio3='high_z'
    scope.io.tio1=True; scope.io.tio2='high_z'; setattr(scope.io,NRST,'high_z')
    scope.io.target_pwr=True; time.sleep(0.3)

    def nrst_reset():
        setattr(scope.io,NRST,'gpio_low'); time.sleep(LOWMS/1000.)
        setattr(scope.io,NRST,'high_z')

    # fail-fast: does the anchor fire on an nRST pulse?
    hit=0
    for _ in range(6):
        s.write('TRMD SINGLE'); time.sleep(0.05); nrst_reset(); time.sleep(0.25)
        if s.ask('TRMD?').strip().endswith('STOP'): hit+=1
    print(f'[.] anchor check: Siglent triggered {hit}/6 on nRST pulse',flush=True)
    if hit==0:
        print('[!] anchor not firing - abort (check CH1 on nRST, TRLV, TRIG OUT->tio3)'); return
    s.write('TRMD NORM'); time.sleep(0.2)

    exts=list(range(EMIN,EMAX+1,STEP)); ntrig=0; landed=False
    print(f'[.] sweep ext {EMIN}..{EMAX} step {STEP} ({len(exts)} pts) x{SHOTS}  REPEAT={REPEAT}',flush=True)
    for i,ext in enumerate(exts,1):
        for _sh in range(SHOTS):
            g.ext_offset=ext; scope.arm(); nrst_reset()
            try:
                if not scope.capture(): ntrig+=1
            except Exception: pass
            time.sleep(0.03)
            if J.swd_try() is not None:
                try: rdp=J.rdp_of()
                except Exception: rdp=None
                if rdp==0xff:
                    print(f'[+++] RDP1 LANDED ext={ext} ({ext/100:.1f}us after nRST@{TRLV}V)  trig={ntrig}',flush=True)
                    landed=True; break
        if landed: break
        if i%40==0: print(f'    ...{i}/{len(exts)} ext={ext}  trig={ntrig}',flush=True)
    if not landed:
        print(f'[=] no RDP1 across {EMIN}..{EMAX} (trig={ntrig}). nRST-reset may not reload OBL, or window is elsewhere.',flush=True)
    J.feed(cut=False)
    scope.io.target_pwr=False
    try: scope.dis()
    except Exception: pass

if __name__=='__main__':
    main()
