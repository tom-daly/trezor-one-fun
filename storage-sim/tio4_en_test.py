#!/usr/bin/env python
"""tio4_en_test.py - can tio4 drive the mux EN? Toggle tio4, read VCAP.

target_pwr OFF so VCAP is only from the external feed through the mux.
tio4 now reconnected to mux EN (pin 6). Expect (EN=GND enabled, 3.3V disabled):
  tio4 LOW  -> VCAP ~1.17 (mux enabled, fed)
  tio4 HIGH -> VCAP ~0    (mux disabled, feed cut)
If VCAP swings with tio4 -> tio4 drives EN -> automated software gating works.
If VCAP stays ~1.17 -> CW tio4 can't drive EN (too weak/open-drain) -> use Pico.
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
    s.write('C1:TRA ON'); s.write('C1:VDIV 500MV'); s.write('C1:CPL D1M'); s.write('C1:OFST 0V')
    s.write('TDIV 5MS'); s.write('TRMD AUTO'); time.sleep(0.4)

    scope = cw.scope(); scope.clock.clkgen_freq = 100e6
    time.sleep(0.5)
    scope.io.tio1 = True; scope.io.tio2 = 'high_z'; scope.io.tio3 = 'high_z'
    scope.io.target_pwr = False               # internal LDO off -> VCAP only from feed
    time.sleep(0.5)
    print('[.] toggling tio4 (=EN). Watching VCAP. target_pwr OFF.', flush=True)
    results = []
    for i in range(6):
        en = 'gpio_low' if i % 2 == 0 else 'gpio_high'
        scope.io.tio4 = en
        time.sleep(1.5)
        v = pava(s, 'C1')
        results.append((en, v))
        print(f'    tio4={en:10s} -> VCAP={v} V', flush=True)
    lows = [v for e, v in results if e == 'gpio_low' and v is not None]
    highs = [v for e, v in results if e == 'gpio_high' and v is not None]
    print('', flush=True)
    if lows and highs and (max(lows) - min(highs)) > 0.6:
        print(f'[+] tio4 DRIVES EN: low~{sum(lows)/len(lows):.2f}V, high~{sum(highs)/len(highs):.2f}V '
              '-> VCAP swings -> automated gating via tio4 WORKS.', flush=True)
    else:
        print(f'[!] tio4 does NOT move VCAP (low~{lows}, high~{highs}) -> CW cant drive EN. '
              'Hand EN to the Pico.', flush=True)
    scope.io.tio4 = 'gpio_low'
    try: scope.dis()
    except Exception: pass

if __name__ == '__main__':
    main()
