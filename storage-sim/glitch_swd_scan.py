#!/usr/bin/env python
"""glitch_swd_scan.py - locate the downgrade window on the MUX rig via SWD-open.

Oracle = SWD enumerates + OPTCR reads RDP==0xFF (RDP1). This is cheaper and more
sensitive than the UART-bootloader oracle: SWD opens on a PARTIAL downgrade, with
no 1s UART timeout per shot. It also proves the chip is actually resetting/re-
reading option bytes each power cycle. Use it to FIND where the glitch downgrades;
then run the UART sweep in that window for the full (bootloader-boots) downgrade.

Does NOT stop on first land - reports every landing across the ext range so we see
the whole window. tio3 (VDD-rise) anchor, mux crowbar (CW drives select).

Env: SW_EXT_MIN(132000) SW_EXT_MAX(134000) SW_STEP(2) SW_DEPTHS(18)
     SW_OFF_MS(200) SW_SETTLE_MS(60) SW_MAXSHOTS(6000) SW_STOP(0)
Run: SW_EXT_MIN=.. SW_EXT_MAX=.. /home/tdaly/.cwvenv/bin/python glitch_swd_scan.py
"""
import os, time, csv
from datetime import datetime
import chipwhisperer as cw
import fpb_jg_dump as F
from fpb_jg_dump import swd_try, rdp_of, NRST

EXT_MIN = int(os.environ.get('SW_EXT_MIN', 132000))
EXT_MAX = int(os.environ.get('SW_EXT_MAX', 134000))
STEP    = int(os.environ.get('SW_STEP', 2))
DEPTHS  = [int(x) for x in os.environ.get('SW_DEPTHS', '18').split(',')]
OFF     = float(os.environ.get('SW_OFF_MS', 200)) / 1000.0
SETTLE  = float(os.environ.get('SW_SETTLE_MS', 60)) / 1000.0
MAXSHOTS = int(os.environ.get('SW_MAXSHOTS', 6000))
STOP    = os.environ.get('SW_STOP', '0') == '1'


def configure(scope):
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
    g.width = 40; g.offset = -45; g.repeat = DEPTHS[0]
    scope.io.glitch_lp = True; scope.io.glitch_hp = False
    scope.trigger.triggers = 'tio3'; scope.io.tio3 = 'high_z'
    scope.io.tio1 = True; scope.io.tio2 = 'high_z'
    setattr(scope.io, NRST, 'high_z')
    scope.io.target_pwr = True; time.sleep(0.3)


def main():
    print('=' * 68, flush=True)
    print('glitch_swd_scan - oracle=SWD-open/RDP==0xFF  (locate downgrade window)', flush=True)
    print(f'ext {EXT_MIN}-{EXT_MAX} step {STEP}  depths={DEPTHS}  '
          f'off={OFF*1000:.0f}ms settle={SETTLE*1000:.0f}ms  max={MAXSHOTS}', flush=True)
    print('=' * 68, flush=True)
    scope = cw.scope(); configure(scope)
    g = scope.glitch

    os.makedirs('campaigns', exist_ok=True)
    logp = os.path.join('campaigns', f'swdscan_{datetime.now():%Y%m%d_%H%M%S}.csv')
    lf = open(logp, 'w', newline=''); lw = csv.writer(lf)
    lw.writerow(['shot', 'ext', 'us', 'depth', 'fired', 'rdp', 'result']); lf.flush()

    shot = 0; ntrig = 0; nland = 0; lands = []
    exts = list(range(EXT_MIN, EXT_MAX + 1, STEP))
    try:
        for depth in DEPTHS:
            g.repeat = depth
            for ext in exts:
                if shot >= MAXSHOTS:
                    break
                shot += 1
                setattr(scope.io, NRST, 'high_z')
                scope.io.target_pwr = False; time.sleep(OFF)
                g.ext_offset = ext; scope.arm(); scope.io.target_pwr = True
                fired = False
                try:
                    fired = not scope.capture()
                except Exception:
                    pass
                if fired:
                    ntrig += 1
                time.sleep(SETTLE)
                rdp = None
                if swd_try() is not None:
                    try:
                        rdp = rdp_of()
                    except Exception:
                        rdp = None
                res = 'nolink'
                if rdp is not None:
                    res = f'RDP=0x{rdp:02x}'
                    if rdp == 0xff:
                        res = 'DOWNGRADE'; nland += 1; lands.append((ext, depth))
                lw.writerow([shot, ext, round(ext / 100, 2), depth, int(fired),
                             '' if rdp is None else f'0x{rdp:02x}', res]); lf.flush()
                if res == 'DOWNGRADE':
                    print(f'[+] DOWNGRADE (RDP1/SWD open) ext={ext} ({ext/100:.2f}us) '
                          f'depth={depth} shot#{shot}', flush=True)
                    if STOP:
                        break
                if shot % 100 == 0:
                    print(f'    ...{shot} shots  trig={ntrig}  lands={nland}  '
                          f'(depth={depth} ext~{ext})', flush=True)
            if lands and STOP:
                break
    finally:
        print(f'[=] done: {shot} shots, {ntrig} fired, {nland} downgrades.', flush=True)
        if lands:
            lo = min(e for e, d in lands); hi = max(e for e, d in lands)
            print(f'[=] downgrade window: ext {lo}-{hi} ({lo/100:.1f}-{hi/100:.1f}us), '
                  f'{nland} hits -> {logp}', flush=True)
        else:
            print(f'[=] NO downgrades in this range -> {logp}', flush=True)
        try:
            scope.io.glitch_lp = False; scope.io.glitch_hp = False
            scope.io.target_pwr = False; scope.dis()
        except Exception:
            pass
        lf.close()


if __name__ == '__main__':
    main()
