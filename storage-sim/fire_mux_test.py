#!/usr/bin/env python
"""fire_mux_test.py - fire the MUX glitch repeatedly so the scope can SEE the dip.

Pure glitch loop: cold power-cycle (VDD via target_pwr), arm on tio3 (VDD rise),
fire the CW output at a fixed ext. The CW glitch SMA now drives the MAX4619 SELECT
(pin 11); idle = mux passes VNORMAL(~1.19V) to VCAP, glitch = mux flips VCAP to
GND for `repeat` cycles (~`repeat`*10ns @100MHz). No SWD, no UART - this just
produces a train of VCAP dips for the oscilloscope to capture and measure.

Arm the scope SINGLE on a C1 falling edge (VCAP ~1.19V -> ~0V) BEFORE running this.

Env: FM_EXT(19000) FM_DEPTH(12) FM_SHOTS(400) FM_OFF_MS(200) FM_DELAY_MS(150)
Run: FM_EXT=19000 /home/tdaly/.cwvenv/bin/python fire_mux_test.py
"""
import os, time
import chipwhisperer as cw
from fpb_jg_dump import NRST

EXT   = int(os.environ.get('FM_EXT', 19000))
DEPTH = int(os.environ.get('FM_DEPTH', 12))
SHOTS = int(os.environ.get('FM_SHOTS', 400))
OFF   = float(os.environ.get('FM_OFF_MS', 200)) / 1000.0
DLY   = float(os.environ.get('FM_DELAY_MS', 150)) / 1000.0


def main():
    print(f'[.] fire_mux_test ext={EXT} ({EXT/100:.1f}us) depth={DEPTH} '
          f'shots={SHOTS}', flush=True)
    scope = cw.scope()
    scope.clock.clkgen_freq = 100e6
    for _ in range(30):
        if scope.clock.adc_locked:
            break
        time.sleep(0.2)
    try:
        scope.clock.adc_src = 'clkgen_x1'; scope.clock.reset_adc()
        time.sleep(0.3); scope.adc.timeout = 0.5
    except Exception:
        pass
    scope.adc.samples = 24400; scope.adc.offset = 0
    scope.adc.basic_mode = 'rising_edge'; scope.adc.decimate = 10
    g = scope.glitch
    g.clk_src = 'clkgen'; g.output = 'enable_only'; g.trigger_src = 'ext_single'
    g.width = 40; g.offset = -45; g.repeat = DEPTH; g.ext_offset = EXT
    scope.io.glitch_lp = True; scope.io.glitch_hp = False
    scope.trigger.triggers = 'tio3'; scope.io.tio3 = 'high_z'   # VDD-rise anchor
    scope.io.tio1 = True                                        # BOOT0 HIGH
    scope.io.tio2 = 'high_z'
    setattr(scope.io, NRST, 'high_z')
    scope.io.target_pwr = True; time.sleep(0.3)

    ntrig = 0
    try:
        for shot in range(1, SHOTS + 1):
            setattr(scope.io, NRST, 'high_z')
            scope.io.target_pwr = False; time.sleep(OFF)
            scope.arm(); scope.io.target_pwr = True
            try:
                if not scope.capture():
                    ntrig += 1
            except Exception:
                pass
            time.sleep(DLY)
            if shot % 25 == 0:
                print(f'    ...{shot}/{SHOTS} fired  trig={ntrig}', flush=True)
    finally:
        scope.io.glitch_lp = False; scope.io.glitch_hp = False
        scope.io.target_pwr = False
        try: scope.dis()
        except Exception: pass
        print(f'[=] done: {SHOTS} shots, trig={ntrig} fired', flush=True)


if __name__ == '__main__':
    main()
