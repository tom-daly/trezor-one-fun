#!/usr/bin/env python
"""combined_dip_scope.py - in the FULL two-driver AUTO sequence, does the glitch
still dip VCAP? Triggers the scope on VDD-rise, captures CH1=VCAP over the boot
window, so we can see: (a) VCAP recovers to ~1.19V after power-on (Pico restored
the feed in time), and (b) a deep dip at the glitch offset.

Needs: CH1 on VCAP, CH2 on VDD. Pico put in AUTO here.
Env: EXT(19300) DEPTH(11) TDIV(50US)
"""
import os, glob, time, subprocess, serial, vxi11, chipwhisperer as cw

EXT   = int(os.environ.get('EXT', 19300))
DEPTH = int(os.environ.get('DEPTH', 11))
TDIV  = os.environ.get('TDIV', '50US')
PNG   = '/tmp/claude-1000/-home-tdaly-chipwhisperer/24854141-069b-4c9e-9847-7a0272a70a01/scratchpad/combined_dip.png'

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
    s.write('C2:TRSL POS'); s.write('TRSE EDGE,SR,C2,HT,OFF'); s.write('TRLV 1.5V')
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

    # one two-driver shot: dwell (Pico cuts feed) -> power on (Pico restores) -> glitch
    scope.io.target_pwr=False; time.sleep(0.15)      # Pico AUTO cuts feed -> clean POR
    s.write('TRMD SINGLE'); time.sleep(0.2)
    scope.arm(); scope.io.target_pwr=True             # VDD rises -> scope trig + glitch
    try: scope.capture()
    except Exception: pass
    time.sleep(0.4)

    trg=s.ask('TRMD?').strip()
    vmin=pava(s,'C1','MIN'); vtop=pava(s,'C1','TOP'); vdd=pava(s,'C2','MEAN')
    print(f'[=] TRMD={trg}  VCAP top(recovered)={vtop}V  VCAP min(dip)={vmin}V  VDD={vdd}V')
    try:
        raw=s.ask_raw(b'SCDP')
        open(PNG.replace('.png','.bmp'),'wb').write(raw)
        from PIL import Image
        Image.open(PNG.replace('.png','.bmp')).convert('RGB').save(PNG)
        print('[+] screenshot ->', PNG)
    except Exception as e:
        print('[!] screenshot failed:', e)
    ser.write(b'm'); ser.write(b'0'); ser.close()
    scope.io.target_pwr=False
    try: scope.dis()
    except Exception: pass

if __name__=='__main__':
    main()
