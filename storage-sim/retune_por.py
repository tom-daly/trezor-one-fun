#!/usr/bin/env python
"""retune_por.py - re-tune the downgrade ext_offset on the VCAP-rise anchor,
with a REAL power-cycle POR (the only reboot that reloads option bytes).

CH1=VCAP trigger @ TRLV (0.6V rising) -> TRIG OUT -> CW tio3. Reboot = target_pwr
off/on (feed CUT). Siglent SINGLE re-armed each shot so TRIG OUT fires per POR.
Expected window ~19200 (VCAP-rise anchor == the old "192us").

Env: TRLV(0.6) EMIN(14000) EMAX(26000) STEP(100) REPEAT(11) SHOTS(2) OFFMS(150)
Run: /home/tdaly/.cwvenv/bin/python retune_por.py
"""
import os, time, vxi11, chipwhisperer as cw
import fpb_jg_dump as J
NRST=J.NRST
TRLV=float(os.environ.get('TRLV',0.6)); EMIN=int(os.environ.get('EMIN',14000)); EMAX=int(os.environ.get('EMAX',26000))
STEP=int(os.environ.get('STEP',100)); REPEAT=int(os.environ.get('REPEAT',11))
SHOTS=int(os.environ.get('SHOTS',2)); OFFMS=int(os.environ.get('OFFMS',150))

def main():
    J.feed(cut=True)
    s=vxi11.Instrument('10.11.13.220')
    s.write('C1:TRA ON'); s.write('C1:VDIV 500MV'); s.write('C1:CPL D1M'); s.write('C1:OFST -1V')
    s.write('C1:TRSL POS'); s.write('TRSE EDGE,SR,C1,HT,OFF'); s.write(f'C1:TRLV {TRLV}V'); time.sleep(0.2)
    print(f'[.] C1:TRLV? -> {s.ask("C1:TRLV?").strip()}',flush=True)
    s.write('TDIV 200US'); s.write('TRMD SINGLE'); time.sleep(0.3)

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

    exts=list(range(EMIN,EMAX+1,STEP)); ntrig=0; landed=False
    print(f'[.] POR sweep ext {EMIN}..{EMAX} step {STEP} ({len(exts)} pts) x{SHOTS}  REPEAT={REPEAT}',flush=True)
    for i,ext in enumerate(exts,1):
        for _sh in range(SHOTS):
            s.write('TRMD SINGLE'); time.sleep(0.09)      # re-arm Siglent so TRIG OUT fires
            g.ext_offset=ext; scope.arm()                 # arm CW (waits on tio3=TRIG OUT)
            setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False; time.sleep(OFFMS/1000.)
            scope.io.target_pwr=True                      # POR -> VCAP rises -> Siglent -> TRIG OUT -> glitch
            try:
                if not scope.capture(): ntrig+=1
            except Exception: pass
            time.sleep(0.03)
            if J.swd_try() is not None:
                try: rdp=J.rdp_of()
                except Exception: rdp=None
                if rdp==0xff:
                    print(f'[+++] RDP1 LANDED ext={ext} ({ext/100:.1f}us after VCAP@{TRLV}V)  trig={ntrig}',flush=True)
                    landed=True; break
        if landed: break
        if i%20==0: print(f'    ...{i}/{len(exts)} ext={ext}  trig={ntrig}',flush=True)
    if not landed:
        print(f'[=] no RDP1 across {EMIN}..{EMAX} (trig={ntrig}).',flush=True)
    J.feed(cut=False); scope.io.target_pwr=False
    try: scope.dis()
    except Exception: pass

if __name__=='__main__':
    main()
