#!/usr/bin/env python
"""combined_dip_fine.py - fine-timebase capture of the MUX glitch dip in the full
two-driver AUTO sequence. Triggers on the VCAP falling edge (the dip), so we see the
real sharpness/depth at ~192us. Arm happens during the dwell (VCAP already low), so
the power-on RISE doesn't trigger - only the glitch FALL does.

Needs: CH1 on VCAP, CH2 free/VDD. Pico put in AUTO here.
Env: EXT(19300) DEPTH(30) TDIV(200NS) TRLV(0.8)
"""
import os, glob, time, subprocess, serial, vxi11, chipwhisperer as cw

EXT   = int(os.environ.get('EXT', 19300))
DEPTH = int(os.environ.get('DEPTH', 30))
TDIV  = os.environ.get('TDIV', '200NS')
TRLV  = os.environ.get('TRLV', '0.8')
PNG   = '/tmp/claude-1000/-home-tdaly-chipwhisperer/24854141-069b-4c9e-9847-7a0272a70a01/scratchpad/combined_dip_fine.png'

def find_pico():
    for p in sorted(glob.glob('/dev/ttyACM*')):
        v=subprocess.run(['bash','-c',f'udevadm info -q property -n {p} 2>/dev/null|grep -i ID_VENDOR_ID'],capture_output=True,text=True).stdout
        if '2e8a' in v.lower(): return p
    return None

def pava(s,ch,m):
    try: return float(s.ask(f'{ch}:PAVA? {m}').split(',')[-1].rstrip('V'))
    except Exception: return None

def main():
    pico=find_pico(); ser=serial.Serial(pico,115200,timeout=0.6); time.sleep(0.3)
    ser.reset_input_buffer(); ser.write(b'a'); ser.flush(); time.sleep(0.15)
    print('[.] Pico ->', ser.read_until(b'\n').strip().decode(errors='replace'))

    s=vxi11.Instrument('10.11.13.220')
    s.write('C1:TRA ON'); s.write('C1:VDIV 500MV'); s.write('C1:CPL D1M'); s.write('C1:OFST 0V')
    s.write('C2:TRA ON'); s.write('C2:VDIV 1V');   s.write('C2:CPL D1M'); s.write('C2:OFST 0V')
    s.write(f'TDIV {TDIV}')
    s.write('C1:TRSL NEG'); s.write('TRSE EDGE,SR,C1,LT,OFF'); s.write(f'TRLV {TRLV}V')  # dip trig
    s.write('TRMD SINGLE'); time.sleep(0.4)

    scope=cw.scope(); scope.clock.clkgen_freq=100e6
    for _ in range(30):
        if scope.clock.adc_locked: break
        time.sleep(0.2)
    g=scope.glitch
    g.clk_src='clkgen'; g.output='enable_only'; g.trigger_src='ext_single'
    g.width=40; g.offset=-45; g.repeat=DEPTH; g.ext_offset=EXT
    scope.io.glitch_lp=True; scope.io.glitch_hp=False
    scope.trigger.triggers='tio3'; scope.io.tio3='high_z'
    scope.io.tio1=True; scope.io.tio2='high_z'; scope.io.tio4='high_z'
    scope.adc.samples=24400; scope.adc.basic_mode='rising_edge'; scope.adc.decimate=10; scope.adc.timeout=0.5

    # one shot: dwell (Pico cuts feed, VCAP->0) -> arm scope SINGLE -> power on (rise,
    # no trig) -> glitch at EXT dips VCAP (fall) -> scope triggers on the dip.
    for attempt in range(1, 9):
        scope.io.target_pwr=False; time.sleep(0.15)
        s.write('TRMD SINGLE'); time.sleep(0.15)
        scope.arm(); scope.io.target_pwr=True
        try: scope.capture()
        except Exception: pass
        time.sleep(0.25)
        if s.ask('TRMD?').strip().endswith('STOP'):
            vmin=pava(s,'C1','MIN'); print(f'[+] dip CAUGHT attempt {attempt}: VCAP min={vmin}V')
            break
        print(f'    attempt {attempt}: no dip trigger yet', flush=True)
    else:
        print('[!] never caught a dip - glitch may not be reaching VCAP')
    try:
        raw=s.ask_raw(b'SCDP'); open(PNG.replace('.png','.bmp'),'wb').write(raw)
        from PIL import Image
        Image.open(PNG.replace('.png','.bmp')).convert('RGB').save(PNG)
        print('[+] screenshot ->', PNG)
    except Exception as e: print('[!] screenshot failed:', e)
    ser.write(b'm'); ser.write(b'0'); ser.close()
    scope.io.target_pwr=False
    try: scope.dis()
    except Exception: pass

if __name__=='__main__':
    main()
