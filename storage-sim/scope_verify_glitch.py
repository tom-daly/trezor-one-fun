#!/usr/bin/env python
"""scope_verify_glitch.py - prove the MUX glitch actually collapses VCAP.

Self-contained: drives the CW (glitch SMA -> MAX4619 select) AND the Siglent
(VXI-11). Ch1 = VCAP (pin31), Ch2 = VDD (red CW rail).

Steps:
  1. Power target, hold. Read idle Ch1/Ch2 DC means -> verify probe scaling
     (expect VCAP ~1.19V, VDD ~3.3V). Flags a 10x/1x mismatch.
  2. Arm scope SINGLE on a Ch1 FALLING edge through 0.6V (the dip).
  3. Fire the mux glitch repeatedly (cold power-cycle + glitch at ext). The
     externally-fed VCAP holds ~1.19V through the power-off, so only a real
     glitch dip crosses 0.6V -> clean trigger.
  4. On catch: read Ch1 dip depth (PAVA MIN) + save a screenshot. No catch in
     N shots => the glitch is NOT reaching VCAP (miswire / no-op).

Env: SV_EXT(19000) SV_DEPTH(12) SV_SHOTS(120) SV_OFF_MS(200) SV_DELAY_MS(150)
Run: /home/tdaly/.cwvenv/bin/python scope_verify_glitch.py
"""
import os, time, sys
import chipwhisperer as cw
import vxi11
from fpb_jg_dump import NRST

EXT   = int(os.environ.get('SV_EXT', 19000))
DEPTH = int(os.environ.get('SV_DEPTH', 12))
SHOTS = int(os.environ.get('SV_SHOTS', 120))
OFF   = float(os.environ.get('SV_OFF_MS', 200)) / 1000.0
DLY   = float(os.environ.get('SV_DELAY_MS', 150)) / 1000.0
PNG   = os.environ.get('SV_PNG', '/tmp/claude-1000/-home-tdaly-chipwhisperer/24854141-069b-4c9e-9847-7a0272a70a01/scratchpad/vcap_dip.png')


def scope_setup_idle(s):
    s.write('C1:TRA ON'); s.write('C2:TRA ON')
    s.write('C1:VDIV 500MV'); s.write('C1:CPL D1M'); s.write('C1:OFST 0V')
    s.write('C2:VDIV 1V');    s.write('C2:CPL D1M'); s.write('C2:OFST 0V')
    s.write('TDIV 1MS'); s.write('TRMD AUTO'); time.sleep(0.6)


def pava(s, ch, meas):
    try:
        r = s.ask(f'{ch}:PAVA? {meas}')
        # e.g. 'C1:PAVA MIN,1.19E+00V'
        v = r.split(',')[-1].rstrip('V')
        return float(v)
    except Exception as e:
        return None


def main():
    print(f'[.] scope_verify_glitch ext={EXT} ({EXT/100:.1f}us) depth={DEPTH}', flush=True)
    s = vxi11.Instrument('10.11.13.220')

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
    scope.trigger.triggers = 'tio3'; scope.io.tio3 = 'high_z'
    scope.io.tio1 = True; scope.io.tio2 = 'high_z'
    setattr(scope.io, NRST, 'high_z')

    # (1) power + idle scaling check
    scope.io.target_pwr = True; time.sleep(0.5)
    scope_setup_idle(s)
    vcap = pava(s, 'C1', 'MEAN'); vdd = pava(s, 'C2', 'MEAN')
    print(f'[=] IDLE: VCAP(C1)={vcap} V   VDD(C2)={vdd} V', flush=True)
    if vcap is not None:
        if 0.08 < vcap < 0.2:
            print('[!] VCAP reads ~0.12V -> Ch1 probe looks like 10x on a 1x setting. '
                  'Multiply readings by 10 (true ~1.19V). Set C1 attenuation to match.', flush=True)
        elif 0.9 < vcap < 1.4:
            print('[+] VCAP scaling looks correct (~1.19V).', flush=True)
        else:
            print(f'[?] VCAP idle unexpected ({vcap}V) - check probe/connection.', flush=True)

    # (2) arm single on the dip
    s.write('TDIV 100NS'); s.write('C1:TRSL NEG')
    s.write('TRSE EDGE,SR,C1,HT,OFF'); s.write('C1:TRLV 0.6V')
    s.write('TRMD SINGLE'); time.sleep(0.3)

    # (3) fire loop
    print(f'[.] firing up to {SHOTS} shots, watching for a VCAP dip <0.6V ...', flush=True)
    ntrig = 0; caught_shot = None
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
        try:
            if 'STOP' in s.ask('TRMD?'):
                caught_shot = shot
                break
        except Exception:
            pass
        if shot % 20 == 0:
            print(f'    ...{shot}/{SHOTS} fired (CWtrig={ntrig}) - no dip caught yet', flush=True)

    scope.io.glitch_lp = False; scope.io.glitch_hp = False

    # (4) result
    if caught_shot is None:
        print(f'[=] NO VCAP DIP CAUGHT in {SHOTS} shots (CWtrig={ntrig}). The mux '
              'glitch is NOT pulling VCAP below 0.6V -> injection ineffective '
              '(check: CW SMA->mux pin11, pin14->10R->VCAP, X0->GND, select polarity).',
              flush=True)
        scope.io.target_pwr = False
        try: scope.dis()
        except Exception: pass
        return
    dip = pava(s, 'C1', 'MIN')
    print(f'[***] VCAP DIP CAUGHT on shot {caught_shot}!  min(VCAP)={dip} V '
          f'(idle ~1.19V). depth ~= {None if dip is None else round(1.19-dip,3)} V', flush=True)
    # screenshot
    try:
        raw = s.ask_raw(b'SCDP')
        with open(PNG.replace('.png', '.bmp'), 'wb') as f:
            f.write(raw)
        try:
            from PIL import Image
            Image.open(PNG.replace('.png', '.bmp')).convert('RGB').save(PNG)
            print(f'[+] screenshot -> {PNG}', flush=True)
        except Exception:
            print(f'[+] screenshot (bmp) -> {PNG.replace(".png",".bmp")}', flush=True)
    except Exception as e:
        print(f'[!] screenshot failed: {e!r}', flush=True)
    scope.io.target_pwr = False
    try: scope.dis()
    except Exception: pass
    print('[.] done.', flush=True)


if __name__ == '__main__':
    main()
