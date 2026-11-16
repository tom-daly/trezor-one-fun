#!/usr/bin/env python
"""la_verify_bootrom.py - VERIFY (before any campaign) whether the glitch actually
lands the chip in the ST BootROM bootloader, using the LOGIC ANALYZER as ground
truth on the chip's TX line (D1) - not the FTDI's possibly-garbled read.

Per shot: start an LA capture (D0=host TX, D1=chip TX, D2=glitch tap), por cold
boot + VCAP-anchored glitch at ext, send 0x7F on the host line, decode the capture.
A real bootloader answers 0x79 on D1. We ALSO report raw D1 edge activity + the
measured bit-width, so a baud-mismatched 0x79 (what '0x00 0xf8' on the FTDI hinted
at) is still caught and we learn the true baud.

Env: LV_EXT_MIN(17400) LV_EXT_MAX(17900) LV_STEP(2) LV_REPEAT_SET(10,11,12)
     LV_SHOTS(80) LV_POWER_OFF_MS(200)
"""
import os, time, subprocess
import chipwhisperer as cw
import serial, vxi11
from serialfind import find_ftdi
import la_glitch_timing as lat        # load_edges / decode_frames ; SR=16MHz

SR = 4_000_000                         # 4 MHz: 1/4 USB bandwidth so the LA doesn't starve the CW
lat.SR = SR                            # make decode_frames use this bit timing (~35 samples/bit)
SAMPLES = 700_000                      # ~0.18 s window, post-glitch, just the UART exchange
LA_CSV = '/tmp/opencode/la_verify.csv'
os.makedirs('/tmp/opencode', exist_ok=True)
SIGROK = ['sigrok-cli','--driver','fx2lafw','--config',f'samplerate={SR}',
          '--samples',str(SAMPLES),'-O','csv']
UART_HOST, UART_CHIP, GLITCH = 0, 1, 2

EXT_MIN=int(os.environ.get('LV_EXT_MIN','17400')); EXT_MAX=int(os.environ.get('LV_EXT_MAX','17900'))
STEP=int(os.environ.get('LV_STEP','2'))
REPEATS=[int(x) for x in os.environ.get('LV_REPEAT_SET','10,11,12').split(',')]
SHOTS=int(os.environ.get('LV_SHOTS','80'))
POWER_OFF_MS=float(os.environ.get('LV_POWER_OFF_MS','200'))
NRST='tio4'

def scope_arm_vcap():
    try:
        sc=vxi11.Instrument('10.11.13.220')
        try: sc.clear(); time.sleep(0.15)
        except Exception: pass
        sc.write('C1:VDIV 500MV'); sc.write('C1:CPL D1M'); sc.write('C1:OFST -0.75V')
        sc.write('C1:TRSL POS'); sc.write('TRSE EDGE,SR,C1,HT,OFF'); sc.write('C1:TRLV 0.6V'); sc.write('TRMD NORM')
    except Exception as e: print('scope arm:',e)

def chip_tx_stats(trans):
    """raw activity + measured bit width on the chip TX line."""
    ed=trans[UART_CHIP] if UART_CHIP<len(trans) else []
    if len(ed)<2: return 0, None
    gaps=[ed[i+1][0]-ed[i][0] for i in range(len(ed)-1)]
    gaps=[g for g in gaps if g>0]
    minbit=min(gaps) if gaps else None
    baud=int(SR/minbit) if minbit else None
    return len(ed), baud

def main():
    port=find_ftdi(); ser=serial.Serial(port,115200,bytesize=8,parity='E',stopbits=1,timeout=0.1)
    s=cw.scope(); s.clock.clkgen_freq=100e6
    for _ in range(30):
        if s.clock.adc_locked: break
        time.sleep(0.2)
    try:
        s.clock.adc_src='clkgen_x1'; s.clock.reset_adc(); time.sleep(0.3); s.adc.timeout=0.6
    except Exception: pass
    s.adc.samples=24400; s.adc.offset=0; s.adc.basic_mode='rising_edge'; s.adc.decimate=10
    g=s.glitch; g.clk_src='clkgen'; g.output='enable_only'; g.trigger_src='ext_single'; g.width=40; g.offset=-45
    s.io.glitch_lp=True; s.io.glitch_hp=False
    s.trigger.triggers='tio3'; s.io.tio3='high_z'
    s.io.tio1=True; s.io.tio2='high_z'; setattr(s.io,NRST,'high_z')
    s.io.target_pwr=True; time.sleep(0.3); scope_arm_vcap()
    print(f'[.] LA-VERIFY bootloader entry: ext {EXT_MIN}-{EXT_MAX} step {STEP} rep {REPEATS}, {SHOTS} shots',flush=True)
    print(f'    D0=host TX, D1=chip TX, D2=glitch tap; 0.5s LA window/shot',flush=True)

    shot=0; got79=0; any_chiptx=0; rep_i=0
    while shot<SHOTS:
        rep=REPEATS[rep_i%len(REPEATS)]; rep_i+=1; g.repeat=rep
        for ext in range(EXT_MIN,EXT_MAX+1,STEP):
            if shot>=SHOTS: break
            shot+=1
            if shot%12==0: scope_arm_vcap()
            # power off
            setattr(s.io,NRST,'high_z'); s.io.target_pwr=False; time.sleep(POWER_OFF_MS/1000.)
            # PHASE 1: CW fires the glitch (LA IDLE -> no USB contention on Bus003)
            g.ext_offset=ext; s.arm(); s.io.target_pwr=True
            try: s.capture()                              # blocks until glitch fires (~150ms)
            except Exception: pass
            time.sleep(0.01)
            # PHASE 2: CW now idle -> start a SHORT LA capture, then send 0x7F.
            # bootloader (if entered) waits for 0x7F indefinitely, so post-glitch is fine.
            with open(LA_CSV,'w') as cf:
                la=subprocess.Popen(SIGROK,stdout=cf,stderr=subprocess.DEVNULL)
            time.sleep(0.05)                              # let capture arm
            for _ in range(3):                            # send 0x7F (host TX on D0)
                ser.reset_input_buffer(); ser.write(b'\x7f'); ser.flush(); time.sleep(0.015)
            ftdi=ser.read(4)
            la.wait()
            # decode LA
            try:
                trans=lat.load_edges(LA_CSV)
                fh={ch:lat.decode_frames(trans[ch] if ch<len(trans) else []) for ch in (UART_HOST,UART_CHIP)}
            except Exception as e:
                print(f'  #{shot} ext={ext} rep={rep} decode err {e}',flush=True); continue
            host=[b for _,b in fh[UART_HOST]]; chip=[b for _,b in fh[UART_CHIP]]
            n_edges, baud = chip_tx_stats(trans)
            if n_edges: any_chiptx+=1
            hit=0x79 in chip
            if hit: got79+=1
            if hit or n_edges or chip or (shot%10==0):
                print(f'  #{shot} ext={ext} ({ext/100:.2f}us) rep={rep} | '
                      f'host(D0)={[hex(b) for b in host]} chip(D1)={[hex(b) for b in chip]} '
                      f'D1edges={n_edges} baud~{baud} ftdi={ftdi.hex()}'
                      + ('  <<< 0x79 BOOTLOADER!' if hit else ('  <-- chip TX activity' if n_edges else '')),flush=True)
            if hit:
                print(f'\n[***] BOOTLOADER CONFIRMED on the WIRE: chip sent 0x79 at ext={ext} ({ext/100:.2f}us) rep={rep}',flush=True)
    print(f'\n=== verify done: {shot} shots | chip-TX-active shots={any_chiptx} | clean 0x79={got79} ===',flush=True)
    if got79: print('ENTRY CONFIRMED -> proceed to Read-Memory campaign at this ext/rep.',flush=True)
    elif any_chiptx: print('chip IS transmitting on some shots but not clean 0x79 - likely baud/timing; inspect baud~ values + widen rep.',flush=True)
    else: print('NO chip TX activity at all -> glitch is NOT entering the bootloader in this window. Rethink timing (try the early boot-mode decision, not ~176us).',flush=True)

if __name__=='__main__':
    main()
