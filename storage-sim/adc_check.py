#!/usr/bin/env python
"""adc_check.py - MEASUREMENT ONLY: does the CW-Lite's ADC deliver a current trace on this rig?
(2026-12-01 11:56: boot_profile.py got 24400 samples of exactly -0.5000 on 16 of 16 clean power cycles.)
Power cycles the target three times (no glitch, crowbar MOSFETs off, nothing sent to the Pico, ST-Link or FTDI)
and prints the raw ADC data after each setting. Run from storage-sim:
  /home/tdaly/.cwvenv/bin/python -u adc_check.py
"""
import time, numpy as np, chipwhisperer as cw
import fpb_jg_dump as J
NRST=J.NRST
def show(tag,scope):
    raw=np.asarray(scope.get_last_trace(as_int=True),dtype=int)      # raw ADC readings (10-bit on the Lite)
    tr=np.asarray(scope.get_last_trace(),dtype=float)
    print(f'[{tag}] samples asked {scope.adc.samples}, raw returned {raw.size}: min {raw.min()} max {raw.max()} mean {raw.mean():.1f};'
          f' first 12 raw: {raw[:12].tolist()};  trace min {tr.min():.4f} max {tr.max():.4f} mean {tr.mean():.4f};'
          f'  gain {getattr(scope.gain,"db","?")} dB, adc_freq {scope.clock.adc_freq/1e6:.2f} MHz, decimate {scope.adc.decimate},'
          f' mode {scope.adc.basic_mode}, triggers {scope.trigger.triggers}',flush=True)
def shot(scope):
    setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False; time.sleep(0.25)
    J.sig_arm(); scope.io.target_pwr=True
    try: return scope.capture()            # True = timed out
    except Exception as e: print('capture:',type(e).__name__,e); return True
def main():
    scope=cw.scope(); scope.clock.clkgen_freq=100e6
    for _ in range(30):
        if scope.clock.adc_locked: break
        time.sleep(0.2)
    try: scope.clock.adc_src='clkgen_x1'; scope.clock.reset_adc(); time.sleep(0.3)   # exactly as the campaign scripts set the ADC
    except Exception as e: print('adc setup:',type(e).__name__,e)
    print(f'[.] after the campaign ADC setup: adc_locked {scope.clock.adc_locked}; adc_freq {scope.clock.adc_freq/1e6:.2f} MHz',flush=True)
    print(f'[.] adc_locked {scope.clock.adc_locked}; adc_src {scope.clock.adc_src}; clkgen {scope.clock.clkgen_freq/1e6:.2f} MHz; adc_freq {scope.clock.adc_freq/1e6:.2f} MHz;'
          f' gain.db {getattr(scope.gain,"db","?")}; gain mode {getattr(scope.gain,"mode","?")}',flush=True)
    scope.adc.samples=24400; scope.adc.offset=0; scope.adc.basic_mode='rising_edge'; scope.adc.decimate=10; scope.adc.timeout=0.5
    scope.trigger.triggers='tio3'; scope.io.tio3='high_z'; scope.io.tio1='high_z'; scope.io.tio2='high_z'; setattr(scope.io,NRST,'high_z')
    scope.io.glitch_lp=False; scope.io.glitch_hp=False
    setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False; time.sleep(0.3)
    try:
        J.sig_anchor('vcap')
        t=shot(scope); print(f'[.] as the campaign sets it up: timed out = {t}',flush=True); show('campaign settings',scope)
        try: scope.gain.db=40.0
        except Exception as e: print('gain:',type(e).__name__,e)
        t=shot(scope); print(f'[.] gain raised: timed out = {t}',flush=True); show('gain 40 dB',scope)
        scope.adc.decimate=1; scope.adc.samples=5000
        t=shot(scope); print(f'[.] decimate 1, 5000 samples: timed out = {t}',flush=True); show('decimate 1',scope)
    finally:
        try: scope.io.target_pwr=False
        except Exception: pass
        try: scope.dis()
        except Exception: pass

if __name__=='__main__':
    main()
