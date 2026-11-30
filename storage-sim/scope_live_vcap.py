#!/usr/bin/env python
"""scope_live_vcap.py - live VCAP/VDD readout while you move the mux EN by hand.

target_pwr is held OFF so the chip's internal LDO is off and VCAP is driven ONLY
by the external feed through the mux. Then:
  - EN tied to GND (ENABLED):   mux connects feed -> VCAP ~1.16V
  - EN tied to 3.3V (DISABLED): if EN isolates -> VCAP drops to ~0
    -> if VCAP drops when you disable EN, the mux EN works (just need tio4 to drive it)
    -> if VCAP stays ~1.16V, the MAX4619 EN does NOT isolate VCAP -> use FET-on-feed
Disconnect tio4 from EN first and drive EN by hand (GND wire vs 3.3V/Pico-3V3 wire).
"""
import time
import chipwhisperer as cw
import vxi11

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
    s.write('TDIV 5MS'); s.write('TRMD AUTO'); time.sleep(0.4)

    scope = cw.scope(); scope.clock.clkgen_freq = 100e6
    time.sleep(0.5)
    scope.io.tio1 = True; scope.io.tio2 = 'high_z'; scope.io.tio3 = 'high_z'
    scope.io.tio4 = 'high_z'                 # release tio4 so YOU drive EN by hand
    scope.io.target_pwr = False              # internal LDO OFF -> VCAP only from feed
    print('[.] target_pwr OFF. Move mux EN by hand. VCAP ~0 when EN disables = EN works.', flush=True)
    print('[.] live readout for ~60s ...', flush=True)
    t0 = time.time()
    try:
        while time.time() - t0 < 60:
            print(f'    VCAP(C1)={pava(s,"C1")} V   VDD(C2)={pava(s,"C2")} V', flush=True)
            time.sleep(1.0)
    finally:
        try: scope.dis()
        except Exception: pass
        print('[=] done.', flush=True)

if __name__ == '__main__':
    main()
