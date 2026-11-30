#!/usr/bin/env python
"""scope_vdd_poweroff.py - does VDD actually drop to 0 on target_pwr=False?

Hypothesis: with the mux holding VCAP at ~1.19V from the external supply, cutting
VDD (target_pwr) does NOT fully power the chip down - VCAP back-feeds VDD through
the chip, so there is no clean POR, so the option-byte/RDP latch is never re-read,
so no downgrade is possible (explains 0 SWD-opens across all offsets/depths).

Measures VDD (Ch2) and VCAP (Ch1) DC mean in two states:
  (A) target_pwr ON   -> expect VDD~3.3, VCAP~1.19
  (B) target_pwr OFF  -> if VDD stays >~0.5V, it is BACK-FED (hypothesis CONFIRMED)
                         if VDD ~0V, power-off is clean (hypothesis REJECTED)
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
    setattr(scope.io, NRST, 'high_z')

    scope.io.target_pwr = True; time.sleep(0.8)
    vdd_on = pava(s, 'C2'); vcap_on = pava(s, 'C1')
    print(f'[A] target_pwr ON :  VDD(C2)={vdd_on} V   VCAP(C1)={vcap_on} V', flush=True)

    scope.io.target_pwr = False; time.sleep(0.8)
    vdd_off = pava(s, 'C2'); vcap_off = pava(s, 'C1')
    print(f'[B] target_pwr OFF:  VDD(C2)={vdd_off} V   VCAP(C1)={vcap_off} V', flush=True)

    print('', flush=True)
    if vdd_off is None:
        print('[?] could not read VDD off-state', flush=True)
    elif vdd_off > 0.5:
        print(f'[!!!] VDD stays at {vdd_off} V with power OFF -> BACK-FED by VCAP. '
              'No clean POR -> option bytes never re-read -> downgrade impossible '
              'via power-cycle. FIX: cut the external VCAP feed during the off time '
              '(clean cold boot), or reset via NRST if NRST reloads options.', flush=True)
    else:
        print(f'[+] VDD drops to {vdd_off} V with power OFF -> power-cycle is CLEAN. '
              'Back-feed hypothesis REJECTED; the no-downgrade issue is elsewhere '
              '(depth/offset/frame).', flush=True)

    scope.io.target_pwr = False
    try: scope.dis()
    except Exception: pass


if __name__ == '__main__':
    main()
