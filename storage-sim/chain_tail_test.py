#!/usr/bin/env python
"""chain_tail_test.py - STEP 4a of PLAN_to_first_dump.md: after a feed-held re-glitch land, does stage 2 read flash?

WHY THIS ORDER. A feed-held blip that does NOT land boots the firmware (RDP2 forces a flash boot)
and the firmware's startup overwrites SRAM, so the payload cannot ride through many blips at our
land rate (~1.4 % per glitched shot). This test keeps the payload OUT of the blips:
  1. Start from a confirmed RDP2 chip (SWD must NOT attach after a feed-cut power cycle).
  2. Feed HELD, blip sweep with the glitch on the early anchor (nRST@0.5V, REPEAT 11) and the SWD
     oracle, until RDP reads 0xFF. With RDP2 confirmed at the start, that can only be this shot's
     glitch: a non-landing blip re-reads RDP2.
  3. TAIL, all in that power session:
     T1  payload_f2.bin -> SRAM over SWD (verified); debugger fully released; pin-NRST with
         BOOT0=1 (BOOT1 high at the chip) -> SRAM boot -> "stage 1" greeting on UART.
     T2  SWD: FP_CTRL (FPB armed?), RDP; debugger released again.
     T3  BOOT0 LOW + pin-NRST -> flash boot -> FPB redirect -> "stage 2" greeting.
         ONLY attempted if T1 greeted and T2 shows the FPB armed - otherwise the real firmware
         would boot.
     T4  CMD_READCRC: 256 B @ 0x08008000 (storage sector 2 head). With FULLDUMP=1 (default) and a
         good head read, then every region in fpb_jg_dump.REGIONS. Files -> storage-sim/dumps/.
The crux is T4: after a SECOND glitched boot, do CPU flash reads work? After glitch 1 alone they
faulted or timed out (FINDINGS 2026-11-15 / 11-16 / 11-28).

RESULT OF THE FIRST RUN (2026-11-30 16:16, log glitch-results/2026-11-30_chain_tail_test.log):
land at ext 15758 (shot 1053); stage 1 greeted and the FPB was armed; T3 (BOOT0-low flash boot)
gave NO stage-2 greeting, so T4 was not attempted. Grand's stage 2 prints its greeting before any
flash access, so it never ran: the CPU's flash-boot fetch is masked in the glitched state, as on
2026-11-28. A second glitched boot does not clear that mask on this rig.

Env: EMIN(15550) EMAX(15760) STEP(1) MAXSHOTS(3000) REPEAT(11) BLIP_MS(5) FULLDUMP(1)
Run (from storage-sim, ~3-6 min; Ctrl-C is safe - cleanup runs):
  /home/tdaly/.cwvenv/bin/python -u chain_tail_test.py 2>&1 | tee glitch-results/2026-11-30_chain_tail_test.log
"""
import os, time, struct, vxi11, chipwhisperer as cw
import fpb_jg_dump as J
NRST=J.NRST; LVL=0.5
EMIN=int(os.environ.get('EMIN','15550')); EMAX=int(os.environ.get('EMAX','15760'))
STEP=int(os.environ.get('STEP','1')); MAXSHOTS=int(os.environ.get('MAXSHOTS','3000'))
REPEAT=int(os.environ.get('REPEAT',11)); BLIP=float(os.environ.get('BLIP_MS','5'))/1000.
FULLDUMP=int(os.environ.get('FULLDUMP','1'))
DUMPS=os.path.join(J.HERE,'dumps'); HEAD_ADDR=0x08008000

def anchor(s):
    s.write('C2:TRA ON'); s.write('C2:VDIV 1V'); s.write('C2:CPL D1M'); s.write('C2:OFST -1.65V')
    s.write('C2:TRSL POS'); s.write('TRSE EDGE,SR,C2,HT,OFF'); s.write(f'C2:TRLV {LVL}V'); time.sleep(0.2)
    got=s.ask('C2:TRLV?').strip()
    try: gv=float(got.split()[-1].rstrip('V'))
    except Exception: gv=None
    if gv is None or abs(gv-LVL)>0.05: raise SystemExit(f'[!] C2:TRLV set {LVL}V but read back {got} - abort')
    print(f'[.] anchor = nRST (C2) rising @ {gv}V  ({s.ask("TRSE?").strip()})',flush=True)
def arm(s): s.write('TRMD SINGLE'); time.sleep(0.09)
def nrst_pulse(scope):
    setattr(scope.io,NRST,'high_z'); time.sleep(0.02)
    setattr(scope.io,NRST,'gpio_low'); time.sleep(0.05); setattr(scope.io,NRST,'high_z'); time.sleep(0.15)
def greet(ser,want,n=12,gap=0.08):
    g=b''
    for _ in range(n):
        ser.reset_input_buffer(); ser.write(b'\x55'); ser.flush(); time.sleep(gap)
        g=ser.read(64)
        if want in g: break
    return g
def dbg_off():
    """Detach the debugger fully: no vector catch, C_DEBUGEN cleared, then drop + USB-reset the ST-Link."""
    try:
        J._dev.set_mem32(0xE000EDFC,0); J._dev.set_mem32(0xE000EDF0,0xA05F0000); time.sleep(0.02)
    except Exception as e: print(f'  [.] DEMCR/DHCSR clear: {type(e).__name__}',flush=True)
    J.swd_release()
def save_dump(name,addr,data):
    os.makedirs(DUMPS,exist_ok=True)
    fp=os.path.join(DUMPS,f'tail_{name}_{addr:08x}.bin'); open(fp,'wb').write(data); return fp

def main():
    payload=open(J.PAYLOAD,'rb').read()
    s=vxi11.Instrument(J.SIG_IP); anchor(s)
    scope=cw.scope(); scope.clock.clkgen_freq=100e6                 # clkgen FIRST
    for _ in range(30):
        if scope.clock.adc_locked: break
        time.sleep(0.2)
    try: scope.clock.adc_src='clkgen_x1'; scope.clock.reset_adc(); time.sleep(0.3)
    except Exception: pass
    scope.adc.samples=24400; scope.adc.offset=0; scope.adc.basic_mode='rising_edge'; scope.adc.decimate=10; scope.adc.timeout=0.15
    g=scope.glitch; g.clk_src='clkgen'; g.output='enable_only'; g.trigger_src='ext_single'
    g.width=40; g.offset=-45; g.repeat=REPEAT
    scope.io.glitch_lp=True; scope.io.glitch_hp=False
    scope.trigger.triggers='tio3'; scope.io.tio3='high_z'
    scope.io.tio1='high_z'; scope.io.tio2='high_z'; setattr(scope.io,NRST,'high_z')
    J.feed(cut=True); J.boot0(high=True); J.boot1(high=False)      # BOOT0 stays HIGH until T3
    setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False; time.sleep(0.3)
    scope.io.target_pwr=True; time.sleep(0.3)                       # feed-cut POR -> chip at RDP2
    if J.swd_try() is not None:
        try: lvl=J.rdp_of()
        except Exception: lvl=None
        J.swd_release()
        scope.io.target_pwr=False; scope.io.glitch_lp=False; scope.io.glitch_hp=False; scope.dis()
        raise SystemExit(f'[!] SWD attaches after a feed-cut power cycle (RDP={lvl!r}) - not starting from RDP2, abort')
    print('[.] start state: SWD closed after the feed-cut power cycle -> chip at RDP2',flush=True)
    J.feed(cut=False)                                               # HELD only while the target is powered
    pico_want=('MODE=MAN','EN=0','B0=1','B1=0')
    def pico_status():
        p=J._pico(); p.reset_input_buffer(); p.write(b'?'); p.flush(); time.sleep(0.12)
        ack=p.read_until(bytes([10])).strip().decode(errors='replace')
        return ack, all(w in ack for w in pico_want)
    ack,ok=pico_status(); print(f'[.] pico status: {ack}   (run requires {" ".join(pico_want)})',flush=True)
    print('[.] NOTE: GP13 does not reach the chip (measured 2026-11-30 13:36) -> BOOT1 floats HIGH at the chip: '
          'SRAM boot is what the chip does on a glitched boot.',flush=True)
    if not ok:
        try: J.feed(cut=True)
        except Exception: pass
        scope.io.target_pwr=False; scope.io.glitch_lp=False; scope.io.glitch_hp=False; scope.dis()
        raise SystemExit(f'[!] Pico not in the required state ({ack}) - abort before firing')
    ser=J.ser_open(); ser.timeout=0.12; ser.write_timeout=0.5
    exts=list(range(EMIN,EMAX+1,STEP)); ntrig=0
    print(f'[.] blip sweep: nRST@{LVL}V anchor, window {EMIN}..{EMAX} step {STEP} ({len(exts)} pts), REPEAT {REPEAT}, '
          f'blip {BLIP*1000:.0f}ms, feed HELD, SWD oracle; MAXSHOTS {MAXSHOTS}',flush=True)
    try:
        for shot in range(1,MAXSHOTS+1):
            ext=exts[(shot-1)%len(exts)]
            arm(s); g.ext_offset=ext; scope.arm()
            setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False; time.sleep(BLIP)
            scope.io.target_pwr=True
            fired=False
            try: fired=(not scope.capture())
            except Exception: pass
            if fired: ntrig+=1
            time.sleep(0.03)
            landed=False
            if J.swd_try() is not None:
                try: landed=(J.rdp_of()==0xff)
                except Exception: landed=False
            if not landed:
                if shot%100==0:
                    ack,ok=pico_status()
                    if not ok: raise SystemExit(f'[!] PICO STATE CHANGED mid-run ({ack}) - results invalid')
                    print(f'    ...{shot}  trig={ntrig}/{shot}  pico[{ack}]  {time.strftime("%H:%M:%S")}',flush=True)
                continue
            # ---------------- first land of the run = the tail ----------------
            print(f'\n[+] RE-GLITCH LAND: shot {shot}  ext {ext}  ({ext/100:.1f}us after nRST@{LVL}V)  trig={ntrig}/{shot}  '
                  f'(start state was RDP2, so this RDP1 is this shot\'s glitch)',flush=True)
            ack,_=pico_status(); print(f'    pico[{ack}]',flush=True)
            try: head=' '.join(f'{J._dev.get_mem32(J.SRAM+4*i):08x}' for i in range(6))
            except Exception as e: head=f'(read failed: {type(e).__name__})'
            print(f'  [T0] SRAM head before the payload load: {head}',flush=True)
            # ---- T1: payload, SRAM boot ----
            for i in range(0,len(payload),4):
                J._dev.set_mem32(J.SRAM+i, struct.unpack('<I', payload[i:i+4].ljust(4,b'\0'))[0])
            rb=b''.join(struct.pack('<I',J._dev.get_mem32(J.SRAM+i)) for i in range(0,len(payload),4))[:len(payload)]
            loaded=(rb==payload); print(f'  [T1] payload {len(payload)} B -> SRAM, verify={"OK" if loaded else "MISMATCH"}',flush=True)
            dbg_off(); nrst_pulse(scope)
            g1=greet(ser,b'stage 1'); ok1=b'stage 1' in g1
            print(f'  [T1] pin-NRST, BOOT0=1, payload in SRAM -> greet={g1!r}',flush=True)
            # ---- T2: is the FPB armed? ----
            fpc=None; rdp2=None; att2=(J.swd_try() is not None)
            if att2:
                try: fpc=J._dev.get_mem32(J.FP_CTRL); rdp2=J.rdp_of()
                except Exception as e: print(f'  [T2] SWD read failed: {type(e).__name__}',flush=True)
                dbg_off()                                              # detach whenever it attached
            armed=(fpc is not None and (fpc&1)==1)
            print(f'  [T2] SWD: ' + ('attached' if att2 else 'NOT attached') + '  FP_CTRL=' +
                  (f'0x{fpc:08x} (EN={fpc&1})' if fpc is not None else 'unreadable') +
                  f'  RDP=' + (f'0x{rdp2:02x}' if rdp2 is not None else 'unreadable'),flush=True)
            # ---- T3 / T4: flash boot into stage 2, then read flash ----
            if not (ok1 and armed):
                print(f'  [T3] SKIPPED: stage1 greeted={ok1}, FPB armed={armed} - a BOOT0-low boot would run the real firmware',flush=True)
            else:
                J.boot0(high=False)                                 # the ONE deliberate BOOT0-low boot
                try:
                    nrst_pulse(scope); g2=greet(ser,b'stage 2'); ok2=b'stage 2' in g2
                    print(f'  [T3] BOOT0 LOW + pin-NRST (flash boot) -> greet={g2!r}',flush=True)
                    if not ok2:
                        print('  [T4] not attempted: stage 2 did not greet',flush=True)
                    else:
                        ser.timeout=1.5
                        try:
                            data=J.read_data(ser,HEAD_ADDR,256)
                            mk=data.find(bytes.fromhex('4e524332'))
                            print(f'  [T4] *** FLASH READ OK: 256 B @ 0x{HEAD_ADDR:08x}, non-FF={sum(1 for b in data if b!=0xFF)}, '
                                  f'head={data[:32].hex()}, NRC2 marker at {mk} ***  -> {save_dump("head",HEAD_ADDR,data)}',flush=True)
                            if FULLDUMP:
                                for name,addr,length in J.REGIONS:
                                    try:
                                        d=J.read_data(ser,addr,length)
                                        if name=='uid': d=b''.join(reversed([d[i:i+4] for i in range(0,12,4)]))
                                        print(f'  [T4] + {name} @0x{addr:08x} {length} B non-FF={sum(1 for b in d if b!=0xFF)} '
                                              f'-> {save_dump(name,addr,d)}',flush=True)
                                    except Exception as e:
                                        print(f'  [T4] ! {name} @0x{addr:08x} failed: {type(e).__name__}: {e}',flush=True)
                        except Exception as e:
                            print(f'  [T4] FLASH READ FAILED: {type(e).__name__}: {e}  (greeted, but no data)',flush=True)
                finally:
                    J.boot0(high=True)                              # restore BOOT0 HIGH whatever happened
            if J.swd_try() is not None:
                try: print(f'  [T5] SWD after the tail: RDP=0x{J.rdp_of():02x}',flush=True)
                except Exception as e: print(f'  [T5] SWD read failed: {type(e).__name__}',flush=True)
            print(f'[=] STEP 4a DONE: land at ext {ext} (shot {shot}, trig {ntrig}); stage1 greet={ok1}; FPB armed={armed}',flush=True)
            return
        print(f'[=] no re-glitch land in {MAXSHOTS} shots (trig={ntrig}/{MAXSHOTS}) - tail not reached',flush=True)
    finally:
        try:    # leave: BOOT0 high, BOOT1 low, feed CUT, target off, crowbar disarmed
            J.boot0(high=True); J.boot1(high=False); J.feed(cut=True); scope.io.target_pwr=False
            scope.io.glitch_lp=False; scope.io.glitch_hp=False
        except Exception as e: print(f'[!] cleanup: {type(e).__name__} {e}',flush=True)
        try: ser.close()
        except Exception: pass
        try: scope.dis()
        except Exception: pass

if __name__=='__main__':
    main()
