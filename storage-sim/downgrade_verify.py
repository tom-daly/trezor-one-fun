#!/usr/bin/env python
"""downgrade_verify.py - short burst of the DIRECT-CROWBAR downgrade with feed CUT,
CH1 watching VCAP, to confirm we're in the right range before the full chain.
Reports trigger rate, any RDP1 land (SWD), and captures a dip. Pico set to feed CUT
(EN high) = clean POR for the downgrade. CROWBAR SMA must be on VCAP, tio3 on VDD.

Env: EXT_MIN(132800) EXT_MAX(133700) REPEAT(11) OFF_MS(150) SHOTS(80) HP(0)
"""
import os, glob, time, subprocess, serial, vxi11, chipwhisperer as cw
import fpb_jg_dump as J

EXT_MIN=int(os.environ.get('EXT_MIN',132800)); EXT_MAX=int(os.environ.get('EXT_MAX',133700))
REPEAT=int(os.environ.get('REPEAT',11)); OFF_MS=float(os.environ.get('OFF_MS',150))
SHOTS=int(os.environ.get('SHOTS',80)); HP=os.environ.get('HP','0')=='1'
NRST=J.NRST
PNG='/home/tdaly/trezor-btc/storage-sim/glitch-results/2026-11-29_downgrade_verify.png'

def pico_feed(cut):
    for p in sorted(glob.glob('/dev/ttyACM*')):
        v=subprocess.run(['bash','-c',f'udevadm info -q property -n {p} 2>/dev/null|grep -i ID_VENDOR_ID'],capture_output=True,text=True).stdout
        if '2e8a' in v.lower():
            s=serial.Serial(p,115200,timeout=0.6);time.sleep(0.3);s.reset_input_buffer()
            s.write(b'm');time.sleep(0.1);s.read_until(b'\n')
            s.write(b'1' if cut else b'0');time.sleep(0.1)
            print("  Pico feed",'CUT' if cut else 'HELD','->',s.read_until(bytes([10])).strip().decode(errors='replace'))
            s.close();return

def main():
    print(f'[.] downgrade_verify  ext {EXT_MIN}-{EXT_MAX}  rep={REPEAT}  {"HP+LP" if HP else "LP"}  {SHOTS} shots',flush=True)
    pico_feed(cut=True)                                   # clean POR for the downgrade
    s=vxi11.Instrument('10.11.13.220')
    s.write('C1:TRA ON');s.write('C1:VDIV 500MV');s.write('C1:CPL D1M');s.write('C1:OFST 0V')
    s.write('C1:TRSL NEG');s.write('TRSE EDGE,SR,C1,HT,OFF');s.write('TRLV 0.6V')
    s.write('TDIV 200NS');s.write('TRMD NORM');time.sleep(0.3)
    scope=cw.scope(); scope.clock.clkgen_freq=100e6
    for _ in range(30):
        if scope.clock.adc_locked: break
        time.sleep(0.2)
    try: scope.clock.adc_src='clkgen_x1'; scope.clock.reset_adc(); time.sleep(0.3)
    except Exception: pass
    scope.adc.samples=24400; scope.adc.offset=0; scope.adc.basic_mode='rising_edge'; scope.adc.decimate=10; scope.adc.timeout=0.5
    g=scope.glitch; g.clk_src='clkgen'; g.output='enable_only'; g.trigger_src='ext_single'
    g.width=40; g.offset=-45; g.repeat=REPEAT
    scope.io.glitch_lp=True; scope.io.glitch_hp=HP
    scope.trigger.triggers='tio3'; scope.io.tio3='high_z'
    scope.io.tio1=True; scope.io.tio2='high_z'; setattr(scope.io,NRST,'high_z')
    scope.io.target_pwr=True; time.sleep(0.3)
    span=EXT_MAX-EXT_MIN+1; ntrig=0; landed=False; dipcaught=0
    for shot in range(1,SHOTS+1):
        ext=EXT_MIN+((shot-1)%span)
        setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False; time.sleep(OFF_MS/1000.)
        g.ext_offset=ext; scope.arm(); scope.io.target_pwr=True
        try:
            if not scope.capture(): ntrig+=1
        except Exception: pass
        time.sleep(0.03)
        if s.ask('TRMD?').strip().endswith('STOP'): dipcaught+=1; s.write('TRMD NORM')
        rdp=None
        if J.swd_try() is not None:
            try: rdp=J.rdp_of()
            except Exception: rdp=None
        if rdp==0xff:
            print(f'[+++] RDP1 LANDED shot#{shot} ext={ext} ({ext/100:.1f}us) trig={ntrig}/{shot}',flush=True)
            landed=True; break
        if shot%20==0: print(f'    ...{shot} shots  trig={ntrig}/{shot}  dips_seen={dipcaught}',flush=True)
    try:
        vmin=s.ask('C1:PAVA? MIN').split(',')[-1].strip(); vtop=s.ask('C1:PAVA? TOP').split(',')[-1].strip()
        print(f'[=] last dip: VCAP MIN={vmin} TOP={vtop}  (dips captured={dipcaught}/{shot})',flush=True)
        raw=s.ask_raw(b'SCDP'); open(PNG.replace('.png','.bmp'),'wb').write(raw)
        from PIL import Image; Image.open(PNG.replace('.png','.bmp')).convert('RGB').save(PNG); print('[+]',PNG,flush=True)
    except Exception as e: print('[!] scope read:',e,flush=True)
    if not landed: print(f'[=] no RDP1 in {shot} shots (trig={ntrig}) - CH1 damping expected; checking RANGE/dip',flush=True)
    pico_feed(cut=False)                                  # leave feed held (safe) after
    scope.io.target_pwr=False
    try: scope.dis()
    except Exception: pass

if __name__=='__main__':
    main()
