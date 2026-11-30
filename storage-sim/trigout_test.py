#!/usr/bin/env python
"""trigout_test.py - bench bring-up for the Siglent TRIG OUT -> CW tio3 anchor.
NO crowbar (glitch trigger_src='manual').

Checks, in order:
  A. Does CH1 actually see nRST swing 0->3.3V when we pulse it? (wide TDIV, AUTO)
  B. Does the Siglent TRIGGER on the nRST-release edge?  (SINGLE -> TRMD? STOP)
  C. Does the Siglent TRIG OUT reach CW tio3?  (CW capture()==False)
     + CONTROL: arm CW but DON'T pulse -> tio3 should NOT trigger (else it's floating/noise)

Wiring: Siglent CH1 -> nRST (tee on tio4 node); rear TRIG OUT -> CW tio3.
Target must be POWERED. Run: /home/tdaly/.cwvenv/bin/python trigout_test.py
"""
import time, vxi11, chipwhisperer as cw
import fpb_jg_dump as J
NRST=J.NRST

def main():
    s=vxi11.Instrument('10.11.13.220')
    scope=cw.scope(); scope.clock.clkgen_freq=100e6
    for _ in range(30):
        if scope.clock.adc_locked: break
        time.sleep(0.2)
    try: scope.clock.adc_src='clkgen_x1'; scope.clock.reset_adc(); time.sleep(0.3)
    except Exception: pass
    scope.adc.samples=5000; scope.adc.offset=0; scope.adc.decimate=1; scope.adc.timeout=0.4
    g=scope.glitch; g.clk_src='clkgen'; g.trigger_src='manual'   # NO crowbar
    scope.io.tio3='high_z'; scope.io.target_pwr=True; time.sleep(0.4)

    def pulse_nrst(low_ms=30, wait_ms=400):
        setattr(scope.io,NRST,'gpio_low'); time.sleep(low_ms/1000.)
        setattr(scope.io,NRST,'high_z');  time.sleep(wait_ms/1000.)  # RC rise ~1.5ms

    # ---- A. nRST swing, wide window, AUTO ----
    s.write('C1:TRA ON'); s.write('C1:VDIV 1V'); s.write('C1:CPL D1M'); s.write('C1:OFST -1.65V')
    s.write('C1:TRSL POS'); s.write('TRSE EDGE,SR,C1,HT,OFF')
    s.write('C1:TRLV 1.5V'); s.write('TDIV 500US'); s.write('TRMD AUTO'); time.sleep(0.6)
    pulse_nrst(); time.sleep(0.3)
    mn=s.ask('C1:PAVA? MIN').split(',')[-1].strip(); mx=s.ask('C1:PAVA? MAX').split(',')[-1].strip()
    print(f'[A] nRST on C1 (AUTO, 500us/div):  MIN={mn}  MAX={mx}   (want ~0V -> ~3.3V)')
    print(f'    C1:TRLV?={s.ask("C1:TRLV?").strip()}  TRSE?={s.ask("TRSE?").strip()}')

    # ---- B. does Siglent trigger on the edge?  SINGLE -> STOP ----
    bhit=0; N=10
    for i in range(N):
        s.write('TRMD SINGLE'); time.sleep(0.15)
        pulse_nrst(wait_ms=250); time.sleep(0.15)
        if s.ask('TRMD?').strip().endswith('STOP'): bhit+=1
    print(f'[B] Siglent triggered on nRST-release: {bhit}/{N}  (SINGLE->STOP)')

    # ---- C. does TRIG OUT reach CW tio3?  + no-pulse control ----
    for edge in ('rising_edge','falling_edge'):
        scope.trigger.triggers='tio3'; scope.adc.basic_mode=edge
        # control: arm, DON'T pulse
        ctrl=0
        for i in range(5):
            s.write('TRMD SINGLE'); time.sleep(0.05); scope.arm(); time.sleep(0.25)
            try: ctrl += 0 if scope.capture() else 1
            except Exception: pass
        # real: arm, pulse nRST (Siglent triggers -> TRIG OUT -> tio3)
        hit=0
        for i in range(N):
            s.write('TRMD SINGLE'); time.sleep(0.05); scope.arm(); pulse_nrst(wait_ms=200)
            try: hit += 0 if scope.capture() else 1
            except Exception: pass
        print(f'[C] CW tio3 edge={edge:12s}: pulsed={hit}/{N}  control(no-pulse)={ctrl}/5')

    setattr(scope.io,NRST,'high_z')
    try: scope.dis()
    except Exception: pass

if __name__=='__main__':
    main()
