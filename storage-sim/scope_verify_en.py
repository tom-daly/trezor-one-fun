#!/usr/bin/env python
"""scope_verify_en.py - is the mux actually glitching VCAP, and which tio4 enables it?

After moving mux EN to tio4 and pulling the external feed, we never confirmed the
glitch still dips VCAP. This fires the glitch with tio4 BOTH low and high and watches
VCAP (Ch1) for a dip. Whichever tio4 state produces a dip = EN ENABLED. Neither =
mux not switching (EN wire/polarity problem).

VCAP is on the internal LDO now (~1.17V idle). Trigger on C1 falling < 0.9V.
"""
import time
import chipwhisperer as cw
import vxi11

EXT = 133000
DEPTH = 50          # long pulse to beat the internal LDO refill
SHOTS = 40
OFF = 0.2


def pava(s, ch, meas='MIN'):
    try:
        return float(s.ask(f'{ch}:PAVA? {meas}').split(',')[-1].rstrip('V'))
    except Exception:
        return None


def main():
    s = vxi11.Instrument('10.11.13.220')
    s.write('C1:TRA ON'); s.write('C1:VDIV 500MV'); s.write('C1:CPL D1M'); s.write('C1:OFST 0V')
    s.write('C2:TRA OFF')

    scope = cw.scope(); scope.clock.clkgen_freq = 100e6
    for _ in range(30):
        if scope.clock.adc_locked: break
        time.sleep(0.2)
    try:
        scope.clock.adc_src = 'clkgen_x1'; scope.clock.reset_adc(); time.sleep(0.3); scope.adc.timeout = 0.5
    except Exception: pass
    scope.adc.samples = 24400; scope.adc.offset = 0; scope.adc.basic_mode = 'rising_edge'; scope.adc.decimate = 10
    g = scope.glitch
    g.clk_src = 'clkgen'; g.output = 'enable_only'; g.trigger_src = 'ext_single'
    g.width = 40; g.offset = -45; g.repeat = DEPTH; g.ext_offset = EXT
    scope.io.glitch_lp = True; scope.io.glitch_hp = False
    scope.trigger.triggers = 'tio3'; scope.io.tio3 = 'high_z'
    scope.io.tio1 = True; scope.io.tio2 = 'high_z'
    scope.io.target_pwr = True; time.sleep(0.3)

    for en in ('gpio_low', 'gpio_high'):
        scope.io.tio4 = en
        s.write('TDIV 100NS'); s.write('C1:TRSL NEG'); s.write('TRSE EDGE,SR,C1,HT,OFF')
        s.write('C1:TRLV 0.9V'); s.write('TRMD SINGLE'); time.sleep(0.3)
        print(f'[.] tio4={en}: firing {SHOTS} shots, watching VCAP for a dip <0.9V ...', flush=True)
        caught = None
        for shot in range(1, SHOTS + 1):
            scope.io.target_pwr = False; time.sleep(OFF)
            scope.arm(); scope.io.target_pwr = True
            try: scope.capture()
            except Exception: pass
            time.sleep(0.12)
            try:
                if 'STOP' in s.ask('TRMD?'):
                    caught = shot; break
            except Exception: pass
        if caught:
            dip = pava(s, 'C1', 'MIN')
            print(f'[+] tio4={en}: DIP caught on shot {caught}, min(VCAP)={dip} V '
                  f'-> MUX ENABLED in this state.', flush=True)
        else:
            print(f'[!] tio4={en}: NO dip in {SHOTS} shots -> mux NOT switching here.', flush=True)

    scope.io.glitch_lp = False; scope.io.target_pwr = False
    try: scope.dis()
    except Exception: pass


if __name__ == '__main__':
    main()
