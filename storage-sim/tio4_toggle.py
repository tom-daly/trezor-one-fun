#!/usr/bin/env python
"""tio4_toggle.py - slowly toggle tio4 high/low so it can be metered.

Drives tio4 gpio_high for 2.5s, gpio_low for 2.5s, repeating, printing the state.
Meter the MUX EN pin (pin 6) and the CW tio4 wire:
  - EN swings ~0 <-> ~3.3V in step with the prints -> tio4 reaches EN (wire good)
  - CW tio4 pin swings but EN doesn't -> broken wire to pin 6
  - neither swings -> CW gpio not driving tio4
"""
import time
import chipwhisperer as cw

def main():
    scope = cw.scope(); scope.clock.clkgen_freq = 100e6
    time.sleep(0.5)
    # keep other lines benign; only toggle tio4
    scope.io.tio1 = True; scope.io.tio2 = 'high_z'; scope.io.tio3 = 'high_z'
    print('[.] toggling tio4 every 2.5s for ~60s. Meter mux pin 6 (EN) + CW tio4.', flush=True)
    t0 = time.time()
    state = False
    try:
        while time.time() - t0 < 60:
            state = not state
            scope.io.tio4 = 'gpio_high' if state else 'gpio_low'
            print(f'    tio4 = {"HIGH (~3.3V)" if state else "LOW (~0V)"}', flush=True)
            time.sleep(2.5)
    finally:
        scope.io.tio4 = 'gpio_low'
        try: scope.dis()
        except Exception: pass
        print('[=] done.', flush=True)

if __name__ == '__main__':
    main()
