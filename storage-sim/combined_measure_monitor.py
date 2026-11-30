#!/usr/bin/env python
"""combined_measure_monitor.py - MEASURE, don't guess. Per-shot monitor of the
two-driver glitch, triggered on the reliable VDD-rise (C2). Answers:
  (1) Does the SMA->SELECT->VCAP dip actually fire EVERY shot in the current config?
      -> per-shot VCAP dip floor (PAVA MIN) at a fixed armed ext.
  (2) What is L = VDD-rise -> VCAP-rise delay? -> decoded from the C1 waveform, and a
      screenshot to read by eye. Window = 19200 + L*100 (ext counts) for the next sweep.

Needs: CH1 on VCAP (pin31), CH2 on VDD. Pico put in AUTO here.
Env: EXT(30000) DEPTH(30) SHOTS(15) TDIV(50US)
"""
import os, glob, time, subprocess, serial, vxi11, chipwhisperer as cw

EXT   = int(os.environ.get('EXT', 30000))
DEPTH = int(os.environ.get('DEPTH', 30))
SHOTS = int(os.environ.get('SHOTS', 15))
TDIV  = os.environ.get('TDIV', '50US')
PNG   = '/home/tdaly/trezor-btc/storage-sim/glitch-results/2026-11-29_measure_monitor.png'

def find_pico():
    for p in sorted(glob.glob('/dev/ttyACM*')):
        v=subprocess.run(['bash','-c',f'udevadm info -q property -n {p} 2>/dev/null|grep -i ID_VENDOR_ID'],capture_output=True,text=True).stdout
        if '2e8a' in v.lower(): return p
    return None

def pava(s,ch,m):
    try: return float(s.ask(f'{ch}:PAVA? {m}').split(',')[-1].rstrip('V'))
    except Exception: return None

def decode_L(s):
    """Decode C1 (VCAP) waveform, find VDD-rise(trigger@center)->VCAP-rise delay L (us)."""
    try:
        sara = float(s.ask('SARA?').split(',')[-1].rstrip('Sa/s').replace('E','e'))
    except Exception:
        try: sara=float(''.join(c for c in s.ask('SARA?') if (c.isdigit() or c in '.eE+-')))
        except Exception: return None
    try:
        vdiv=float(s.ask('C1:VDIV?').split()[-1].rstrip('V'))
        ofst=float(s.ask('C1:OFST?').split()[-1].rstrip('V'))
    except Exception: return None
    raw=s.ask_raw(b'C1:WF? DAT2')
    i=raw.find(b'#');
    if i<0: return None
    n=int(raw[i+1:i+2]); ln=int(raw[i+2:i+2+n]); data=raw[i+2+n:i+2+n+ln]
    import struct
    vals=[struct.unpack('b',bytes([d]))[0] for d in data]
    volts=[v*(vdiv/25.0)-ofst for v in vals]
    N=len(volts); dt=1.0/sara
    tc=N//2                                # trigger at center sample
    # find first index after trigger where VCAP crosses up through 0.6V
    for k in range(tc, N):
        if volts[k] > 0.6:
            return (k-tc)*dt*1e6           # L in microseconds
    return None

def main():
    pico=find_pico(); ser=serial.Serial(pico,115200,timeout=0.6); time.sleep(0.3)
    ser.reset_input_buffer(); ser.write(b'a'); ser.flush(); time.sleep(0.15)
    print('[.] Pico ->', ser.read_until(b'\n').strip().decode(errors='replace'), flush=True)
    s=vxi11.Instrument('10.11.13.220')
    s.write('C1:TRA ON');s.write('C1:VDIV 500MV');s.write('C1:CPL D1M');s.write('C1:OFST 0V')
    s.write('C2:TRA ON');s.write('C2:VDIV 1V');s.write('C2:CPL D1M');s.write('C2:OFST 0V')
    s.write('C2:TRSL POS');s.write('TRSE EDGE,SR,C2,HT,OFF');s.write('TRLV 1.5V')
    s.write(f'TDIV {TDIV}');time.sleep(0.3)
    scope=cw.scope();scope.clock.clkgen_freq=100e6
    for _ in range(30):
        if scope.clock.adc_locked:break
        time.sleep(0.2)
    g=scope.glitch;g.clk_src='clkgen';g.output='enable_only';g.trigger_src='ext_single'
    g.width=40;g.offset=-45;g.repeat=DEPTH;g.ext_offset=EXT
    scope.io.glitch_lp=True;scope.io.glitch_hp=False
    scope.trigger.triggers='tio3';scope.io.tio3='high_z'
    scope.io.tio1=True;scope.io.tio2='high_z';scope.io.tio4='high_z'
    scope.adc.samples=24400;scope.adc.basic_mode='rising_edge';scope.adc.decimate=10;scope.adc.timeout=0.5
    print(f'[.] MONITOR: ext={EXT} ({EXT/100:.0f}us) depth={DEPTH}  {SHOTS} shots  '
          f'(dip floor per shot + L)\n', flush=True)
    fires=0; Ls=[]; mins=[]
    for shot in range(1,SHOTS+1):
        scope.io.target_pwr=False; time.sleep(0.12)
        s.write('TRMD SINGLE'); time.sleep(0.12)
        scope.arm(); scope.io.target_pwr=True
        try: scope.capture()
        except Exception: pass
        time.sleep(0.25)
        stopped = s.ask('TRMD?').strip().endswith('STOP')
        vmin=pava(s,'C1','MIN'); vtop=pava(s,'C1','TOP')
        L = decode_L(s) if stopped else None
        if L is not None: Ls.append(L)
        if vmin is not None: mins.append(vmin)
        fired = (vmin is not None and vmin < 0.3)
        if fired: fires+=1
        print(f"  shot {shot:2d}: trig={'Y' if stopped else 'n'}  "
              f"VCAP dip_min={vmin}  top={vtop}  L={None if L is None else round(L,1)}us  "
              f"dip_fired={'YES' if fired else 'no'}", flush=True)
    print('', flush=True)
    print(f"[=] dip fired {fires}/{SHOTS} shots", flush=True)
    if mins: print(f"[=] dip floor: mean={sum(mins)/len(mins):.3f}V  worst(highest)={max(mins):.3f}V", flush=True)
    if Ls:
        print(f"[=] L (VDD->VCAP rise): mean={sum(Ls)/len(Ls):.1f}us  range={min(Ls):.1f}-{max(Ls):.1f}us", flush=True)
        print(f"[=] => glitch window ~ ext {int(19200+sum(Ls)/len(Ls)*100)} "
              f"(= 19200 + L*100). Sweep that +/- 2000 at step 1.", flush=True)
    else:
        print("[!] L not decoded - read it off the screenshot", flush=True)
    try:
        raw=s.ask_raw(b'SCDP'); open(PNG.replace('.png','.bmp'),'wb').write(raw)
        from PIL import Image; Image.open(PNG.replace('.png','.bmp')).convert('RGB').save(PNG)
        print('[+] screenshot ->', PNG, flush=True)
    except Exception as e: print('[!] screenshot:', e, flush=True)
    ser.write(b'm'); ser.write(b'0'); ser.close(); scope.io.target_pwr=False
    try: scope.dis()
    except Exception: pass

if __name__=='__main__':
    main()
