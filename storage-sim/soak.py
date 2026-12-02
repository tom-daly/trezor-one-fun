#!/usr/bin/env python
"""soak.py - the multi-hour soak (owner, 2026-12-01 13:50: "before we do any board changes we continually test the
board - maybe it will flip"). It fires downgrade shots at the known windows for hours and judges EVERY land for the
one thing that is missing: a land in which the flash module is alive.

MEASURED so far on this chip (FINDINGS 2026-12-01): REPEAT 11 lands at 201.0-202.7, 204.2, 211.9-217.6 and
249.2-249.9 us; every land leaves the flash module dead (flash, system memory and OTP refused; in the
system-memory row the core reads all ones for its vectors), whatever RDP byte the option register shows (0xFF, 0x55,
0x75). This script keeps looking for the land that is different.

PER SHOT: power cycle (feed CUT, BOOT0 high), one glitch, 0x7F on the UART, an SWD poll.
ON EVERY LAND (SWD attaches):
  - the option register, and one SWD read each of the system memory (0x1FFF0000), the flash (0x08000000), the
    OTP (0x1FFF7A10) and (since 15:30) the option bytes (0x1FFFC000, 0x1FFFC008);
    PM0059 Rev 5, Table 8: refused to the debugger at Level 1 are flash, backup SRAM and OTP (so those three
    refusals are ordinary Level 1 and say nothing); the OPTION BYTES are readable at Level 1 and refused at
    Level 2. Measured 15:28-15:30 on three lands (RDP 0xFF, 0xFF, 0x55): refused -> the protection hardware still
    enforces Level 2; only the ROM's check was fooled;
  - pin 28 driven low, then a software reset: which boot space, where the core is, whether anything configured USART1;
  - if the core is not at the all-ones vector and the system memory was selected, or USART1 is configured: the
    bootloader handshake at 115200 and at six bauds scaled for the chip's ~11.45 MHz clock.
A HIT is any of: the bootloader answers (on the landing boot or after the reset); a block READS over SWD; the option
bytes READ over SWD (since 15:35: the protection hardware at Level 1); SWD is open
while the option register still reads 0xCC. On a hit the soak STOPS and the land is left POWERED:
  - bootloader hit: Get, Get ID, Get Version & RDP status, Read Memory of 4 bytes without any glitch (read-only);
  - block-readable hit: the full test of state_try.py on the live land (registers, every region over SWD, the SRAM
    stub's CPU reads, a jump into the system memory), and if the CPU reads flash: the first 64 KB of flash and 64 KB
    from the storage area are read through the stub (CRC-checked blocks) into glitch-results/;
  then the process HOLDS the rig in that state (target powered, nothing fired) until the stop file appears.

NEVER: BOOT0 low, a flash or option-byte write, the Pico's BOOT1 line driven high.
NOTE: every non-landing shot boots the device firmware at RDP2, as in every downgrade run. A land that is not one of
the hit kinds is left by a power cycle. In a landed state the firmware does not boot (BOOT0 high, BOOT1 floating high
-> the SRAM row), so nothing in this script puts the firmware into a downgraded state.

Run under soak.sh (it restarts segments and stops on a hit or on the stop file), through livewrap:
  ./livewrap.sh glitch-results/<date>_soak.log bash soak.sh <hours>
Stop: touch glitch-results/soak.stop   (or kill -INT the python; its cleanup runs)
Env: WINDOWS(20080-20300,20390-20450,21180-21800,24880-25060) STEP(5) REPS(11) MAXSHOTS(2500 per segment)
     CLOCK_MHZ(11.45) SOAK_WATCHDOG_S(300) DUMP_KB(64) HOLD_MAX_S(14400) SOAK_STOP/ SOAK_HIT (file names)
End state normally: BOOT0 high, the Pico BOOT1 line low, feed CUT, target off, crowbar off.
End state after a hit: the same with the TARGET POWERED, held until stopped.
"""
import os, gc, time, signal, threading, chipwhisperer as cw
import fpb_jg_dump as J
import romstub_run as R
import bl_entry_test as B
import boot1_float as F          # helpers only: pb2_out_low, sys_reset, attach, probe, mode, where, h, rd, wr, clocks_on, handshake
R.LA=0
try: signal.signal(signal.SIGINT,signal.default_int_handler)
except Exception: pass
NRST=J.NRST
WIN=os.environ.get('WINDOWS','20080-20300,20390-20450,21180-21800,24880-25060')
STEP=int(os.environ.get('STEP','5'))
REPS=[int(x) for x in os.environ.get('REPS','11').split(',') if x.strip()]
MAXSHOTS=int(os.environ.get('MAXSHOTS','2500'))
CLOCK=float(os.environ.get('CLOCK_MHZ','11.45'))
WATCHDOG=float(os.environ.get('SOAK_WATCHDOG_S','300'))
DUMP=int(os.environ.get('DUMP_KB','64'))*1024
HOLD_MAX=float(os.environ.get('HOLD_MAX_S','14400'))
STOPF=os.environ.get('SOAK_STOP','glitch-results/soak.stop'); HITF=os.environ.get('SOAK_HIT','glitch-results/soak.hit')
h=F.h; rd=F.rd; wr=F.wr; probe=F.probe; attach=F.attach; mode=F.mode
scope=None; ser=None; HIT=[False]; HOLD=[False]; _last=[time.monotonic()]

def windows():
    exts=[]
    for part in WIN.split(','):
        a,b=(int(x) for x in part.split('-'))
        exts+=[(e,f'{a}-{b}') for e in range(a,b+1,STEP)]
    return exts

def land_test(ext,rep,win,shot,lands,nmiss):
    """The lean test of one land. SWD is attached. Returns a hit reason (str) or None; releases SWD unless there is a hit."""
    o=rd(F.OPTCR); rdp=None if o is None else o>>8&0xFF
    print(f'[+] LAND #{lands}: shot {shot}, window {win}, ext {ext} ({ext/100:.2f} us), REPEAT {rep} ({rep*10} ns), trigger missed {nmiss}/{shot},'
          f' OPTCR = {h(o)} (RDP byte 0x{rdp or 0:02x});  UART: no 0x79 on that boot',flush=True)
    smem,fl,otp=probe(0x1FFF0000),probe(0x08000000),probe(0x1FFF7A10)
    print(f'    SWD: system memory {smem};  flash {fl};  OTP {otp}',flush=True)
    try:   # added 2026-12-01 15:28, observation only (no hit rule): PM0059 Table 8 - the option bytes are readable by
        # the debugger at Level 1 and not at Level 2. Readable => the protection hardware sits at Level 1.
        ob0,ob1=probe(0x1FFFC000),probe(0x1FFFC008)
        print(f'    SWD: option bytes 0x1FFFC000 {ob0};  0x1FFFC008 {ob1}',flush=True)
        if 'REFUSED' not in ob0 or 'REFUSED' not in ob1:
            return (f'the option bytes READ over SWD (0x1FFFC000 {ob0}, 0x1FFFC008 {ob1}) - by PM0059 Table 8 that is '
                    'Level 1 in the protection hardware; never seen on this chip before')
    except Exception as e:
        print(f'    [.] option-byte probe failed: {type(e).__name__}: {e}',flush=True)
    if 'REFUSED' not in smem or 'REFUSED' not in fl or 'REFUSED' not in otp:
        return f'a block READS over SWD: system memory {smem}, flash {fl}, OTP {otp}'
    if rdp==0xCC: return 'SWD is open while the option register still reads 0xCC'
    if J._dev is None and not attach():
        print('    [.] SWD lost after the reads',flush=True); return None
    try:
        F.clocks_on(); F.pb2_out_low(); time.sleep(0.02); held=F.pb2()
        if held!=0: print(f'    [.] pin 28 reads {held} while driven low - not the pin this step expects',flush=True)
        F.sys_reset(); time.sleep(0.15)
    except Exception as e:
        print(f'    [.] the pin-28 step failed: {type(e).__name__}: {e}',flush=True)
    if J.swd_try() is None:
        print('    [.] SWD does not attach after the reset: the landed state is gone',flush=True); return None
    F.clocks_on(); mm=rd(F.SYSCFG_MEMRMP); uc=rd(F.USART1_CR1); ub=rd(F.USART1_BRR)
    halted,regs=R.core_regs(); pc=regs.get('PC') if halted else None
    allones=(pc is not None and pc&0xFFFFFFFE==0xFFFFFFFE)
    print(f'    pin 28 low + reset -> {mode(mm)} (SYSCFG_MEMRMP {h(mm)});  core PC {h(pc)}{" (all ones for the vectors, as in every land so far)" if allones else ""};'
          f'  USART1 CR1 {h(uc)} BRR {h(ub)}',flush=True)
    reason=None
    try:
        if uc or (mode(mm)=='SYSTEM MEMORY' and not allones):
            print('    [!] something ran from the system memory, or USART1 is configured: asking the bootloader',flush=True)
            ok,baud=F.handshake('soak')
            if ok: reason=f'the bootloader answered at {baud} baud after the pin-28 reset (boot space {mode(mm)}, PC {h(pc)})'
    except Exception as e:
        print(f'    [!] handshake: {type(e).__name__}: {e}',flush=True)
    if reason is None: drop()
    return reason

def drop():
    """Let go of the debug session without the ST-Link USB reset (J.swd_release costs 1.3 s; the next poll opens a fresh
    session, and R.swd_attach resets the ST-Link if sessions keep failing)."""
    try:
        del J._dev
    except Exception: pass
    J._dev=None; gc.collect()

def dump_through_stub(path,addr,length):
    """256-byte blocks through the stub's CRC-checked read. Returns the number of bytes written."""
    n=0
    with open(path,'wb') as f:
        for off in range(0,length,256):
            try:
                d=R.read_block(ser,addr+off,256,timeout=2.0,tries=4)
            except Exception as e:
                print(f'    [dump] 0x{addr+off:08x}: {type(e).__name__}: {str(e)[:160]}',flush=True)
                try:
                    if not R.stub_wait(scope,ser): print('    [dump] the stub did not come back - dump ended',flush=True); break
                except Exception as e2: print(f'    [dump] stub lost: {type(e2).__name__}',flush=True); break
                continue
            f.write(d); n+=len(d)
            if (off//256)%32==0: print(f'    [dump] 0x{addr:08x}: {n} bytes',flush=True)
    print(f'    [dump] {n} bytes from 0x{addr:08x} written to {path}',flush=True)
    return n

def hit(reason,ext,rep,win,shot,lands,bootloader=False):
    """A land that is different. Nothing more is fired. The rig is held in this state."""
    HOLD[0]=True; HIT[0]=True
    print(f'[***] HIT on shot {shot} (land #{lands}): window {win}, ext {ext} ({ext/100:.2f} us), REPEAT {rep}.  {reason} [***]',flush=True)
    print('[***] THE SOAK STOPS HERE. Nothing else is fired; the land is left powered. [***]',flush=True)
    stamp=time.strftime('%Y-%m-%d_%H%M%S')
    try:
        with open(HITF,'w') as f: f.write(f'{time.strftime("%F %T")}  shot {shot}  window {win}  ext {ext}  REPEAT {rep}\n{reason}\n')
    except Exception as e: print(f'[!] hit file: {type(e).__name__} {e}',flush=True)
    try: ser.baudrate=115200; ser.parity='E'; ser.stopbits=1; ser.bytesize=8
    except Exception: pass
    try:
        if J._dev is None: J.swd_try()                                  # a silent attach, if the port is still open
    except Exception: pass
    rdp=None
    try:
        o=rd(F.OPTCR); rdp=None if o is None else o>>8&0xFF
        print(f'  over SWD now: OPTCR = {h(o)};  SYSCFG_MEMRMP = {h(rd(F.SYSCFG_MEMRMP))}',flush=True)
    except Exception as e: print(f'  [.] SWD read: {type(e).__name__}: {e}',flush=True)
    if bootloader:
        print('  --- the ST bootloader: read-only commands, no glitch ---',flush=True)
        try: B.bl_report(ser)
        except Exception as e: print(f'  [!] bootloader commands: {type(e).__name__}: {e}',flush=True)
        try:
            if J.swd_try() is not None:
                F.clocks_on(); print(f'  over SWD while the bootloader runs: OPTCR = {h(rd(F.OPTCR))};  SYSCFG_MEMRMP = {h(rd(F.SYSCFG_MEMRMP))} = {mode(rd(F.SYSCFG_MEMRMP))}',flush=True)
                if J._dev is not None: J.swd_release()
            else: print('  SWD does not attach while the bootloader runs.',flush=True)
        except Exception as e: print(f'  [.] SWD: {type(e).__name__}: {e}',flush=True)
    else:
        print('  --- the full test on this live land (state_try.py): registers, every region over SWD, the stub\'s CPU reads, a jump into the system memory ---',flush=True)
        cpu={}
        try:
            import state_try as ST, state_probe as SP
            ST.scope=scope; ST.ser_g=ser; SP.scope=scope; SP.ser_global=ser     # cpu_read / stub_wait read state_probe's globals
            out=ST.full_test('HIT',rdp,ext,shot)
            print('  '+ST.summary_line('HIT',out),flush=True)
            cpu=out.get('cpu',{})
        except SystemExit as e: print(f'  [!] full test: {e}',flush=True)
        except Exception as e: print(f'  [!] full test stopped: {type(e).__name__}: {e}',flush=True)
        if cpu.get('flash vector table, initial SP')=='OK' and cpu.get('flash vector table, reset vector')=='OK':
            print(f'  --- THE CPU READS FLASH FROM SRAM: reading {DUMP//1024} KB from 0x08000000 and {DUMP//1024} KB from 0x08008000 through the stub ---',flush=True)
            try:
                if J._dev is not None: J.swd_release()
                dump_through_stub(f'glitch-results/hit_{stamp}_0x08000000.bin',0x08000000,DUMP)
                dump_through_stub(f'glitch-results/hit_{stamp}_0x08008000.bin',0x08008000,DUMP)
            except Exception as e: print(f'  [!] dump: {type(e).__name__}: {e}',flush=True)
        else:
            print('  --- the CPU does not read flash from SRAM in this land (see the lines above) ---',flush=True)
    print('[=] HOLDING the land: target powered, BOOT0 high, crowbar off, nothing fired. End with: touch glitch-results/soak.stop',flush=True)
    t0=time.monotonic(); k=0
    while time.monotonic()-t0<HOLD_MAX and not os.path.exists(STOPF):
        time.sleep(5); k+=1
        if k%12==0: print(f'    [hold] {(time.monotonic()-t0)/60:.0f} min in the landed state',flush=True)
    print('[=] hold ended: powering the target off (the land is gone with the power).',flush=True)

def main():
    global scope,ser
    _b1=J.boot1; _b1(high=False); J.boot1=lambda high: None
    ser=J.ser_open(); ser.timeout=0.02; ser.write_timeout=0.5
    F.ser=None; F.scope=None
    scope=cw.scope(); scope.clock.clkgen_freq=100e6                 # clkgen FIRST
    for _ in range(30):
        if scope.clock.adc_locked: break
        time.sleep(0.2)
    try: scope.clock.adc_src='clkgen_x1'; scope.clock.reset_adc(); time.sleep(0.3)
    except Exception: pass
    scope.adc.samples=24400; scope.adc.offset=0; scope.adc.basic_mode='rising_edge'; scope.adc.decimate=10; scope.adc.timeout=0.5
    g=scope.glitch; g.clk_src='clkgen'; g.output='enable_only'; g.trigger_src='ext_single'
    g.width=40; g.offset=-45
    scope.io.glitch_lp=True; scope.io.glitch_hp=False
    scope.trigger.triggers='tio3'; scope.io.tio3='high_z'
    scope.io.tio1='high_z'; scope.io.tio2='high_z'; setattr(scope.io,NRST,'high_z')
    J.feed(cut=True); J.boot0(high=True)
    setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False; time.sleep(0.3)
    scope.io.target_pwr=True; time.sleep(0.3)
    F.ser=ser; F.scope=scope; F.CLOCK=CLOCK                                   # the helpers of boot1_float use these
    exts=windows(); byrep={r:0 for r in REPS}; kinds={}; bywin={}
    print(f'[.] soak segment: windows {WIN} step {STEP} ({len(exts)} values), REPEAT {"+".join(str(r) for r in REPS)} (one shot per value at every instant),'
          f' at most {MAXSHOTS} shots; on every land: option register, SWD reads of system memory / flash / OTP, pin 28 low + reset, the core,'
          f' the handshake if anything ran. Stop file: {STOPF}.  {time.strftime("%F %T")}',flush=True)
    def dog():
        while True:
            time.sleep(10)
            if HOLD[0]: continue
            if time.monotonic()-_last[0]>WATCHDOG:
                print(f'[!] watchdog: no shot for {WATCHDOG:.0f} s - this segment ends here; soak.sh starts the next',flush=True); os._exit(3)
    threading.Thread(target=dog,daemon=True).start()
    t0=time.monotonic(); nmiss=lands=0
    try:
        ok,rx,n=B.bl_sync(ser)
        print(f'[.] CONTROL, clean power cycle, no glitch, BOOT0 high: bootloader 0x79 = {"YES" if ok else "no"}  (rx {rx.hex() or "--"})',flush=True)
        if J.swd_try() is not None: raise SystemExit('[!] SWD attaches after a clean feed-cut power cycle - not starting from RDP2, abort')
        J.sig_anchor('vcap')
        k=len(REPS)
        for shot in range(1,MAXSHOTS+1):
            _last[0]=time.monotonic()
            if shot%20==1 and os.path.exists(STOPF):
                print('[=] stop file found: the soak ends here (no hit).',flush=True); break
            ext,win=exts[(shot-1)//k%len(exts)]; rep=REPS[(shot-1)%k]
            setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False; time.sleep(J.OFF_MS/1000.)
            J.sig_arm(); g.repeat=rep; g.ext_offset=ext; scope.arm(); scope.io.target_pwr=True
            try:
                if scope.capture(): nmiss+=1            # capture(): True = it timed out, i.e. no trigger
            except Exception: nmiss+=1
            time.sleep(0.03)
            try: ser.baudrate=115200
            except Exception: pass
            try: ok,rx,n=B.bl_sync(ser,tries=1,wait=0.06)
            except Exception as e:
                ok=False; print(f'  [!] UART: {type(e).__name__}: {e}',flush=True)
            if ok:
                byrep[rep]=byrep.get(rep,0)+1; bywin[win]=bywin.get(win,0)+1
                lands+=1
                hit(f'the bootloader answered on the landing boot (rx {rx.hex()})',ext,rep,win,shot,lands,bootloader=True)
                break
            try: att=(J.swd_try() is not None)
            except Exception as e:
                att=False; print(f'  [!] SWD poll: {type(e).__name__}: {e}',flush=True)
            if not att:
                if shot%200==0:
                    el=time.monotonic()-t0
                    print(f'    ...{shot} shots in {el/60:.1f} min ({shot/el:.2f}/s), last ext {ext} (REPEAT {rep}), trigger missed {nmiss}/{shot}, lands {lands}'
                          f' ({lands/el*3600 if el else 0:.0f} per hour); RDP bytes so far {kinds}',flush=True)
                continue
            lands+=1
            byrep[rep]=byrep.get(rep,0)+1; bywin[win]=bywin.get(win,0)+1
            try: o=rd(F.OPTCR)
            except Exception: o=None
            kinds[f'0x{(o>>8&0xFF) if o is not None else 0:02x}']=kinds.get(f'0x{(o>>8&0xFF) if o is not None else 0:02x}',0)+1
            try: reason=land_test(ext,rep,win,shot,lands,nmiss)
            except SystemExit as e: reason=None; print(f'    [!] land test: {e}',flush=True)
            except Exception as e:
                reason=None; print(f'    [!] land test stopped: {type(e).__name__}: {e}',flush=True)
            if reason:
                hit(reason,ext,rep,win,shot,lands); break
            if lands%25==0 or shot%1000==0:
                el=time.monotonic()-t0
                print(f'[soak] {shot} shots in {el/60:.1f} min; lands {lands} ({lands/el*3600 if el else 0:.0f} per hour); trigger missed {nmiss};'
                      f' by RDP byte {kinds};  by REPEAT {byrep};  by window {bywin};  no hit',flush=True)
        else: print(f'[=] end of the segment: {MAXSHOTS} shots.',flush=True)
        el=time.monotonic()-t0
        print(f'[=] SEGMENT DONE: {shot} shots in {el/60:.1f} min, lands {lands}, trigger missed {nmiss}; by RDP byte {kinds}; by REPEAT {byrep}; by window {bywin};'
              f' hit: {"YES" if HIT[0] else "no"}.',flush=True)
    finally:
        try:    # leave: BOOT0 high, the Pico BOOT1 line low, feed CUT, crowbar off; the target stays POWERED after a hit, off otherwise
            J.boot0(high=True); _b1(high=False); J.feed(cut=True)
            scope.io.glitch_lp=False; scope.io.glitch_hp=False
            if not HIT[0]: scope.io.target_pwr=False
            else: scope.io.target_pwr=True
        except Exception as e: print(f'[!] cleanup: {type(e).__name__} {e}',flush=True)
        if not HIT[0]:
            try: ser.close()
            except Exception: pass
            try: scope.dis()
            except Exception: pass
        else: print('[=] hit state kept: the CW and the UART stay open, the target powered.',flush=True)

if __name__=='__main__':
    try: main()
    except KeyboardInterrupt: print('[=] stopped by hand (SIGINT); the cleanup in finally has run.',flush=True)
