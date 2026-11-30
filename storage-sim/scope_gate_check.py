#!/usr/bin/env python
"""scope_gate_check.py - with mux V+ now 3.3V, does tio4/EN gate the feed?

Part 1 (GATE): measure VCAP(C1)/VDD(C2) in:
  ON : target_pwr=1, tio4 low (EN enabled)  -> expect VCAP~1.19 (fed), VDD~3.3
  OFF: target_pwr=0, tio4 high(EN disabled) -> if VCAP drops ~0 -> GATE WORKS
  (auto-tries tio4 low for OFF if high doesn't drop it, to find EN polarity)
Part 2 (GLITCH): EN enabled, fire at ext 133000 depth 30, confirm deep VCAP dip.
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
    for _ in range(30):
        if scope.clock.adc_locked: break
        time.sleep(0.2)
    try:
        scope.clock.adc_src='clkgen_x1'; scope.clock.reset_adc(); time.sleep(0.3); scope.adc.timeout=0.5
    except Exception: pass
    scope.adc.samples=24400; scope.adc.offset=0; scope.adc.basic_mode='rising_edge'; scope.adc.decimate=10
    g=scope.glitch; g.clk_src='clkgen'; g.output='enable_only'; g.trigger_src='ext_single'
    g.width=40; g.offset=-45
    scope.io.glitch_lp=True; scope.io.glitch_hp=False
    scope.trigger.triggers='tio3'; scope.io.tio3='high_z'
    scope.io.tio1=True; scope.io.tio2='high_z'

    print('=== PART 1: GATE ===', flush=True)
    scope.io.tio4='gpio_low'; scope.io.target_pwr=True; time.sleep(0.8)
    print(f'[ON ] pwr=1 EN=en(tio4 low):   VCAP={pava(s,"C1")} V  VDD={pava(s,"C2")} V', flush=True)
    scope.io.target_pwr=False; scope.io.tio4='gpio_high'; time.sleep(0.8)
    vcap_off=pava(s,'C1'); vdd_off=pava(s,'C2')
    print(f'[OFF] pwr=0 EN=dis(tio4 high):  VCAP={vcap_off} V  VDD={vdd_off} V', flush=True)
    gate_ok=False; dis_state='high'
    if vcap_off is not None and vcap_off < 0.4:
        gate_ok=True
        print('[+] GATE WORKS: EN=disable(tio4 HIGH) drops VCAP -> clean POR possible.', flush=True)
    else:
        scope.io.tio4='gpio_low'; time.sleep(0.8)
        vcap2=pava(s,'C1')
        print(f'[OFF] pwr=0 EN=dis(tio4 low):   VCAP={vcap2} V', flush=True)
        if vcap2 is not None and vcap2 < 0.4:
            gate_ok=True; dis_state='low'
            print('[+] GATE WORKS with tio4 LOW=disable (EN polarity inverted).', flush=True)
        else:
            print('[!] GATE STILL NOT WORKING: VCAP not dropping either tio4 state. '
                  'EN not controlling the mux even at V+=3.3. Need the FET-on-feed fallback.',
                  flush=True)

    print('=== PART 2: GLITCH (EN enabled) ===', flush=True)
    en_on = 'gpio_low' if dis_state=='high' else 'gpio_high'
    scope.io.tio4=en_on
    g.repeat=30; g.ext_offset=133000
    s.write('TDIV 100NS'); s.write('C1:TRSL NEG'); s.write('TRSE EDGE,SR,C1,HT,OFF')
    s.write('C1:TRLV 0.6V'); s.write('TRMD SINGLE'); time.sleep(0.3)
    scope.io.target_pwr=True; time.sleep(0.3)
    caught=None
    for shot in range(1,41):
        scope.io.target_pwr=False; time.sleep(0.2)
        scope.arm(); scope.io.target_pwr=True
        try: scope.capture()
        except Exception: pass
        time.sleep(0.12)
        try:
            if 'STOP' in s.ask('TRMD?'): caught=shot; break
        except Exception: pass
    if caught:
        print(f'[+] GLITCH OK: deep dip caught shot {caught}, min(VCAP)={pava(s,"C1","MIN")} V', flush=True)
    else:
        print('[!] no deep dip caught (<0.6V) in 40 shots with EN enabled - check feed/EN.', flush=True)

    print('', flush=True)
    print(f'[=] SUMMARY: gate={"OK" if gate_ok else "FAIL"}'
          + (f' (disable=tio4 {dis_state})' if gate_ok else ''), flush=True)
    scope.io.glitch_lp=False; scope.io.target_pwr=False
    try: scope.dis()
    except Exception: pass

if __name__=='__main__':
    main()
