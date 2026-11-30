#!/usr/bin/env python
"""scope_vdd_engate.py - does gating the mux EN (tio4) let VDD drop to 0 on off?

EN polarity (our wiring doc): EN->GND = ENABLED. So:
  tio4 LOW  = EN enabled  -> mux feeds VCAP (on/glitch)
  tio4 HIGH = EN disabled -> VCAP disconnected from feed -> should drop (off dwell)

Tests ON (pwr on, EN enabled) vs OFF (pwr off, EN disabled). If VDD-off ~0 ->
back-feed fixed, clean POR possible. Also auto-checks the opposite polarity if
the intended one doesn't drop VDD.
"""
import time
import chipwhisperer as cw
import vxi11
from fpb_jg_dump import NRST


def pava(s, ch, meas='MEAN'):
    try:
        return float(s.ask(f'{ch}:PAVA? {meas}').split(',')[-1].rstrip('V'))
    except Exception:
        return None


def main():
    s = vxi11.Instrument('10.11.13.220')
    s.write('C1:TRA ON'); s.write('C2:TRA ON')
    s.write('C1:VDIV 500MV'); s.write('C1:CPL D1M'); s.write('C1:OFST 0V')   # VCAP
    s.write('C2:VDIV 1V');   s.write('C2:CPL D1M'); s.write('C2:OFST 0V')    # VDD
    s.write('TDIV 5MS'); s.write('TRMD AUTO'); time.sleep(0.5)

    scope = cw.scope(); scope.clock.clkgen_freq = 100e6
    time.sleep(0.5)
    scope.io.tio1 = True; scope.io.tio2 = 'high_z'; scope.io.tio3 = 'high_z'
    # tio4 = mux EN

    def read(tag):
        time.sleep(0.8)
        vdd = pava(s, 'C2'); vcap = pava(s, 'C1')
        print(f'    {tag}:  VDD(C2)={vdd} V   VCAP(C1)={vcap} V', flush=True)
        return vdd, vcap

    print('[.] intended polarity: EN enabled=tio4 LOW, disabled=tio4 HIGH', flush=True)
    # ON state: power on, EN enabled (tio4 low)
    scope.io.tio4 = 'gpio_low'; scope.io.target_pwr = True
    read('[ON ] pwr=1 EN=enabled(tio4 low) ')
    # OFF state: power off, EN disabled (tio4 high)
    scope.io.target_pwr = False; scope.io.tio4 = 'gpio_high'
    vdd_off, vcap_off = read('[OFF] pwr=0 EN=disabled(tio4 high)')

    print('', flush=True)
    if vdd_off is not None and vdd_off < 0.3:
        print(f'[+] FIXED: VDD drops to {vdd_off} V during off (VCAP {vcap_off} V). '
              'Clean POR now possible -> downgrade should work. EN polarity confirmed: '
              'tio4 LOW=enable, HIGH=disable.', flush=True)
    else:
        print(f'[!] VDD still {vdd_off} V with tio4 HIGH. Trying OPPOSITE polarity '
              '(tio4 LOW = disable) ...', flush=True)
        scope.io.target_pwr = False; scope.io.tio4 = 'gpio_low'
        vdd2, vcap2 = read('[OFF] pwr=0 EN=disabled(tio4 low) ')
        if vdd2 is not None and vdd2 < 0.3:
            print(f'[+] FIXED with OPPOSITE polarity: tio4 LOW disables the mux. '
                  'So for glitch use tio4 HIGH=enable. I will flip the logic.', flush=True)
        else:
            print(f'[!!!] VDD still high ({vdd2} V) either polarity -> EN gating not '
                  'dropping VCAP. VCAP may be floating (capless) not draining. Need a '
                  'bleed resistor VCAP->GND, or drive the mux select to GND during off.',
                  flush=True)

    scope.io.target_pwr = False
    try: scope.dis()
    except Exception: pass


if __name__ == '__main__':
    main()
