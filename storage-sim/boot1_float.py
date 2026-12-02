#!/usr/bin/env python
"""boot1_float.py - reach the ST bootloader on this chip WITHOUT a wire on pin 28, then get it to answer. MEASURES; names no cause.

MEASURED 2026-12-01 (target chip):
  - 12:10 state_try.py: PB2 = BOOT1 reads HIGH at the chip as found, LOW under the chip's own pull-down, HIGH under its
    pull-up -> the pin is floating; no wire reaches it.
  - 12:18 first version of this script: PB2 driven low as a GPIO output by the debugger, then a reset:
      option register 0x0FFFFFED (RDP 0xFF) lands, 2 lands x 4 resets: SYSCFG_MEMRMP = 1 -> the chip selected the
        SYSTEM MEMORY (the BootROM latched BOOT1 = 0). The control reset without it gave SRAM. No 0x79 at 115200.
      one land with option register 0x0AAA5545 (RDP 0x55): the same resets gave SRAM every time. No 0x79.
      the released pin kept reading LOW for ~300 ms (0xFF lands), still LOW after 3 s (the 0x55 land).
    Log: glitch-results/2026-12-01_boot1_float.log.
  - the chip clock on a glitched boot is ~11.3-11.5 MHz (the SRAM stub, 2026-11-30 and today), not the 8 MHz the ST
    bootloader assumes when it measures the 0x7F: at 115200 it would see about 81,600, none of its rates (AN3155).

HYPOTHESES UNDER TEST (not results): with the chip in the system-memory row, (a) the bootloader answers when the
host's baud is scaled by chip clock / 8 MHz, and (b) what the core is doing meanwhile says why if it does not.

PER LAND (SWD attaches after the downgrade glitch):
  1. HOLD TIME of pin 28, driven low then released (capped at 1 s).
  2. CONTROL: a software system reset (SYSRESETREQ), pin 28 untouched -> boot space of that reset.
  3. THE ATTEMPTS, pin 28 held low until the reset: SYSRESETREQ; if that does not select the system memory,
     NRST low 0.2 ms / 2 ms / 50 ms.
  4. IN THE SYSTEM-MEMORY ROW: the core (halted for the read, then resumed): PC / SP / LR / xPSR; GPIOB_MODER (did the
     reset really reset it?); RCC_CR / RCC_CFGR; GPIOA_MODER / AFRH and USART1 CR1 / BRR (the bootloader sets these
     before it listens on PA9/PA10); FLASH registers.
  5. THE HANDSHAKE at one baud after another, 8E1: 115200 (the control), then bauds scaled by 11.45/8 for what the
     bootloader would take as 115200, 57600, 38400, 28800, 19200, 9600. 0x7F up to 3 times each, 150 ms per listen.
     On 0x79: Get, Get ID, Get Version & RDP status, Read Memory of 4 bytes at 0x08000000 without any glitch.
  6. the core again if nothing answered.
Nothing here writes flash or the option bytes, drives BOOT0 low, or drives the Pico's BOOT1 line high.
A land that keeps SWD after a reset is used for the next attempt; otherwise the next land is awaited.

Env: EXT_MIN(21180) EXT_MAX(21770) STEP(10) REPEAT(11) REPS(=REPEAT; e.g. 1,2,3,4 = one shot per value at every ext) MAXSHOTS(2500) LANDS(3) CLOCK_MHZ(11.45) SKIP_KINDS(=nothing; e.g. FF = lands with RDP byte 0xFF are counted only)
Run (from storage-sim):
  ./livewrap.sh glitch-results/<date>_boot1_float.log /home/tdaly/.cwvenv/bin/python -u boot1_float.py
Stop: kill -INT <pid> (cleanup runs). End state: BOOT0 high, feed CUT, target off.
"""
import os, time, signal, chipwhisperer as cw
import fpb_jg_dump as J
import romstub_run as R
import bl_entry_test as B        # bl_sync / bl_report
R.LA=0
try: signal.signal(signal.SIGINT,signal.default_int_handler)
except Exception: pass
NRST=J.NRST
EXT_MIN=int(os.environ.get('EXT_MIN','21180')); EXT_MAX=int(os.environ.get('EXT_MAX','21770'))
STEP=int(os.environ.get('STEP','10')); MAXSHOTS=int(os.environ.get('MAXSHOTS','2500')); LANDS=int(os.environ.get('LANDS','3'))
CLOCK=float(os.environ.get('CLOCK_MHZ','11.45'))                    # the stub's measurement of a glitched boot's HCLK, in MHz
GPIOA,GPIOB=0x40020000,0x40020400; AMODER,AAFRH=(GPIOA+0x00,GPIOA+0x24); MODER,PUPDR,IDR,ODR=(GPIOB+o for o in (0x00,0x0C,0x10,0x14))
USART1_CR1,USART1_BRR=0x4001100C,0x40011008
RCC_CR,RCC_CFGR,RCC_AHB1ENR,RCC_APB2ENR=0x40023800,0x40023808,0x40023830,0x40023844
SYSCFG_MEMRMP,OPTCR,AIRCR,DHCSR,VTOR=0x40013800,0x40023C14,0xE000ED0C,0xE000EDF0,0xE000ED08
NRST_PULSES=(0.0002,0.002,0.05)
SKIP=set(x.strip().upper() for x in os.environ.get('SKIP_KINDS','').split(',') if x.strip())   # option-register RDP bytes whose lands are only counted (e.g. FF)
scope=None; ser=None
def h(v): return 'unreadable' if v is None else f'0x{v:08x}'
def rd(a): return R.rd(a)
def wr(a,v): return R.wr(a,v)
def mode(mm): return '?' if mm is None else {0:'main flash',1:'SYSTEM MEMORY',2:'SRAM',3:'SRAM'}.get(mm&3,'?')
def where(pc):
    if pc is None: return 'no PC'
    p=pc&0xFFFFFFFE
    return ('the SYSTEM MEMORY (ROM)' if 0x1FFF0000<=p<0x1FFF8000 else 'main flash' if 0x08000000<=p<0x08100000
            else 'SRAM' if 0x20000000<=p<0x20020000 else 'AN ALL-ONES ADDRESS (sent to 0xFFFFFFFE)' if p==0xFFFFFFFE else f'0x{p:08x}')

def clocks_on():
    wr(RCC_AHB1ENR,(rd(RCC_AHB1ENR) or 0)|0x00000003); wr(RCC_APB2ENR,(rd(RCC_APB2ENR) or 0)|0x00004010); time.sleep(0.01)
def pb2():
    v=rd(IDR); return None if v is None else v>>2&1
def pb2_out_low():
    """PB2 as a push-pull output driving low (no pull)."""
    wr(ODR,(rd(ODR) or 0)&~0x4); wr(MODER,(rd(MODER) or 0)&~0x30|0x10); wr(PUPDR,(rd(PUPDR) or 0)&~0x30)
def pb2_input():
    wr(MODER,(rd(MODER) or 0)&~0x30); wr(PUPDR,(rd(PUPDR) or 0)&~0x30)
def attach():
    if J._dev is not None: return True
    return R.swd_attach()

def probe(a):
    """One SWD read that may be refused. A refusal can leave the debug port in a sticky state: fresh session after it."""
    try: return f'0x{J._dev.get_mem32(a):08x}'
    except Exception as e:
        try:
            if J.swd_try() is None: R.swd_attach()
        except Exception: pass
        return f'REFUSED ({type(e).__name__})'

def hold_time():
    clocks_on(); pb2_out_low(); time.sleep(0.02)
    driven=pb2()
    pb2_input(); t0=time.monotonic()
    while time.monotonic()-t0<1.0:
        b=pb2()
        if b==1: return f'read {driven} while driven; after the release it read HIGH {(time.monotonic()-t0)*1000:.1f} ms later'
        if b is None: return 'IDR unreadable'
    return f'read {driven} while driven; after the release it was STILL LOW 1.0 s later'

def sys_reset():
    wr(AIRCR,0x05FA0004)                                    # VECTKEY | SYSRESETREQ
def nrst_pulse(t):
    setattr(scope.io,NRST,'high_z'); setattr(scope.io,NRST,'gpio_low'); time.sleep(t); setattr(scope.io,NRST,'high_z')

def boot_space():
    """SWD attached. The boot space the last reset selected, and whether GPIOB was reset (PB2 back to input)."""
    clocks_on(); mm=rd(SYSCFG_MEMRMP); gmod=rd(MODER); opt=rd(OPTCR)
    return mm,gmod,opt

def attempt(tag,how):
    """PB2 low until the reset. Returns (boot space, alive)."""
    if not attach(): print(f'  [!] SWD lost before {tag}',flush=True); return None,False
    clocks_on(); pb2_out_low(); time.sleep(0.02); held=pb2()
    if how=='sys': sys_reset()
    else: nrst_pulse(how)
    time.sleep(0.15)
    ok,rx,n=B.bl_sync(ser,tries=1,wait=0.06)
    att=(J.swd_try() is not None)
    if not att:
        print(f'    [{tag}] (pin 28 read {held} while driven) SWD does not attach after it: the landed state is gone',flush=True); return None,False
    mm,gmod,opt=boot_space()
    print(f'    [{tag}] (pin 28 read {held} while driven) boot space: SYSCFG_MEMRMP {h(mm)}, MEM_MODE {mm&3 if mm is not None else "?"} = {mode(mm)};'
          f'  GPIOB_MODER {h(gmod)} ({"the reset value 0x280: PB2 is an input again" if gmod==0x280 else "NOT its reset value 0x280" if gmod is not None else "?"});  OPTCR {h(opt)};'
          f'  0x79 at 115200 in the first 60 ms: {"YES" if ok else "no"}',flush=True)
    return mm&3 if mm is not None else None,True

def core(tag):
    """Halt the core, read it, resume. Then what the bootloader would have configured before it listens."""
    if not attach(): print(f'  [{tag}] SWD does not attach: no core read',flush=True); return None
    dh=rd(DHCSR); halted,regs=R.core_regs(); pc=regs.get('PC') if halted else None
    print(f'  [{tag}] core before halting: {R.core_state(dh) if dh is not None else "DHCSR unreadable"}',flush=True)
    print(f'  [{tag}] halted: {halted};  PC = {h(pc)} -> {where(pc) if halted else "-"};  SP = {h(regs.get("SP"))};  LR = {h(regs.get("LR"))};  xPSR = {h(regs.get("xPSR"))};'
          f'  VTOR = {h(rd(VTOR))};  SYSCFG_MEMRMP = {h(rd(SYSCFG_MEMRMP))}',flush=True)
    rcc,cfgr=rd(RCC_CR),rd(RCC_CFGR)
    print(f'  [{tag}] RCC_CR {h(rcc)}  RCC_CFGR {h(cfgr)}    (reset: 0x0000xx83, 0x00000000)',flush=True)
    wr(RCC_AHB1ENR,(rd(RCC_AHB1ENR) or 0)|0x00000001); wr(RCC_APB2ENR,(rd(RCC_APB2ENR) or 0)|0x00004010); time.sleep(0.01)
    print(f'  [{tag}] GPIOA_MODER {h(rd(AMODER))}  GPIOA_AFRH {h(rd(AAFRH))}   (reset: 0xA8000000, 0x00000000; the bootloader makes PA9 TX and PA10 RX)'
          f'   USART1 CR1 {h(rd(USART1_CR1))}  BRR {h(rd(USART1_BRR))}   (reset: 0x00000000, 0x00000000)',flush=True)
    return pc

def handshake(tag):
    """0x7F at one baud after another, 8E1. Returns (answered, baud)."""
    base=[115200,57600,38400,28800,19200,9600]
    scaled=[int(round(b*CLOCK/8.0)) for b in base]
    order=[(115200,'the control, unscaled')]+[(s,f'for {b} as the bootloader counts it') for b,s in zip(base,scaled)]
    for baud,note in order:
        try:
            ser.baudrate=baud; ser.parity='E'; ser.stopbits=1; ser.bytesize=8; time.sleep(0.05)
        except Exception as e:
            print(f'    [{tag}] {baud} baud could not be set: {type(e).__name__}: {e}',flush=True); continue
        ok,rx,n=B.bl_sync(ser,tries=3,wait=0.15)
        print(f'    [{tag}] host baud {baud} ({note}): 0x79 = {"YES  rx "+rx.hex() if ok else "no"}',flush=True)
        if ok: return True,baud
    return False,None

def experiment(tag,ext,shot):
    """On one land. Returns (bootloader answered, state still alive)."""
    print(f'==== PIN-28 EXPERIMENT [{tag}] land on shot {shot}, ext {ext} ({ext/100:.2f} us) ====',flush=True)
    if not attach(): print('  [!] SWD lost: nothing on this land',flush=True); return False,False
    try: text=hold_time()
    except Exception as e: text=f'measurement failed ({type(e).__name__}: {e})'
    print(f'  1. HOLD TIME of pin 28: {text}',flush=True)
    if not attach(): print('  [!] SWD lost after the hold-time measurement',flush=True); return False,False
    # 2. control: a software reset with the pin untouched
    try:
        sys_reset(); time.sleep(0.15)
        att=(J.swd_try() is not None)
        if not att: print('  [2. control] SWD does not attach after SYSRESETREQ: the landed state does not survive a software reset',flush=True); return False,False
        mm,gmod,opt=boot_space()
        print(f'  [2. control: SYSRESETREQ, pin 28 untouched] boot space: SYSCFG_MEMRMP {h(mm)} = {mode(mm)};  OPTCR {h(opt)}',flush=True)
    except Exception as e:
        print(f'  [2. control] {type(e).__name__}: {e}',flush=True)
    # 3. attempts
    space=None
    for how,note in (('sys','3a. SYSRESETREQ'),)+tuple((t,f'3{chr(98+i)}. NRST low {t*1000:g} ms') for i,t in enumerate(NRST_PULSES)):
        try: space,alive=attempt(note,how)
        except Exception as e: print(f'  [!] {note}: {type(e).__name__}: {e}',flush=True); space,alive=None,False
        if space is None and not alive: return False,False
        if space==1: break
    if space!=1:
        print('  [=] the system memory was not selected on this land',flush=True); return False,True
    print('  4. IN THE SYSTEM-MEMORY ROW: the core and the UART registers',flush=True)
    try: core('4')
    except Exception as e: print(f'  [!] core read: {type(e).__name__}: {e}',flush=True)
    print(f'  5. THE HANDSHAKE, bauds scaled for a {CLOCK} MHz chip clock',flush=True)
    try:
        ok,baud=handshake('5')
    except Exception as e: print(f'  [!] handshake: {type(e).__name__}: {e}',flush=True); ok,baud=False,None
    if ok:
        print(f'[***] THE BOOTLOADER ANSWERS at {baud} baud: 0x7F -> 0x79 [***]',flush=True)
        B.bl_report(ser)
        return True,True
    try: core('6')
    except Exception as e: print(f'  [!] core read: {type(e).__name__}: {e}',flush=True)
    try: ser.baudrate=115200
    except Exception: pass
    return False,True

def main():
    global scope,ser
    _b1=J.boot1; _b1(high=False); J.boot1=lambda high: None          # the Pico line stays low; never high (the adapter jumper is on GND)
    ser=J.ser_open(); ser.timeout=0.02; ser.write_timeout=0.5
    scope=cw.scope(); scope.clock.clkgen_freq=100e6                 # clkgen FIRST
    for _ in range(30):
        if scope.clock.adc_locked: break
        time.sleep(0.2)
    try: scope.clock.adc_src='clkgen_x1'; scope.clock.reset_adc(); time.sleep(0.3)
    except Exception: pass
    scope.adc.samples=24400; scope.adc.offset=0; scope.adc.basic_mode='rising_edge'; scope.adc.decimate=10; scope.adc.timeout=0.5
    g=scope.glitch; g.clk_src='clkgen'; g.output='enable_only'; g.trigger_src='ext_single'
    g.width=40; g.offset=-45; g.repeat=J.REPEAT
    scope.io.glitch_lp=True; scope.io.glitch_hp=False
    scope.trigger.triggers='tio3'; scope.io.tio3='high_z'
    scope.io.tio1='high_z'; scope.io.tio2='high_z'; setattr(scope.io,NRST,'high_z')
    J.feed(cut=True); J.boot0(high=True)
    setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False; time.sleep(0.3)
    scope.io.target_pwr=True; time.sleep(0.3)
    exts=list(range(EXT_MIN,EXT_MAX+1,STEP))
    REPS=[int(x) for x in os.environ.get('REPS',str(J.REPEAT)).split(',') if x.strip()]   # one value, or several taken in turn at every ext
    print(f'[.] boot1_float: glitch width 40 / offset -45 / REPEAT {"+".join(str(r) for r in REPS)} ({len(REPS)} shot(s) per ext), ext {EXT_MIN}..{EXT_MAX} step {STEP} ({len(exts)} values), at most {MAXSHOTS} shots;'
          f' the pin-28 experiment runs on each of the first {LANDS} lands.',flush=True)
    print('[.] per land: pin-28 hold time; a control software reset; resets with pin 28 held low; in the system-memory row: the core, the UART registers,'
          f' the handshake at 115200 and at bauds scaled for a {CLOCK} MHz chip clock. Never: BOOT0 low, a flash or option-byte write, the Pico BOOT1 line high.',flush=True)
    try:
        ok,rx,n=B.bl_sync(ser)
        print(f'[.] CONTROL, clean power cycle, no glitch, BOOT0 high: bootloader 0x79 = {"YES" if ok else "no"}  (rx {rx.hex() or "--"})',flush=True)
        if ok: B.bl_report(ser)
        if J.swd_try() is not None: raise SystemExit('[!] SWD attaches after a clean feed-cut power cycle - not starting from RDP2, abort')
        J.sig_anchor('vcap')
        nmiss=lands=0; done=0
        for shot in range(1,MAXSHOTS+1):
            ext=exts[(shot-1)//len(REPS)%len(exts)]; rep=REPS[(shot-1)%len(REPS)]
            setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False; time.sleep(J.OFF_MS/1000.)
            J.sig_arm(); g.repeat=rep; g.ext_offset=ext; scope.arm(); scope.io.target_pwr=True
            try:
                if scope.capture(): nmiss+=1            # capture(): True = it timed out, i.e. no trigger
            except Exception: nmiss+=1
            time.sleep(0.03)
            try: ser.baudrate=115200
            except Exception: pass
            ok,rx,n=B.bl_sync(ser,tries=1,wait=0.06)
            if ok:
                print(f'[***] THE BOOTLOADER ANSWERS on the landing boot: shot {shot}, ext {ext} ({ext/100:.2f} us)  rx {rx.hex()} [***]',flush=True)
                B.bl_report(ser); break
            if J.swd_try() is None:
                if shot%50==0: print(f'    ...{shot} shots, last ext {ext} (REPEAT {rep})  trigger missed {nmiss}/{shot}  lands {lands}',flush=True)
                continue
            lands+=1
            o=rd(OPTCR); rdp=None if o is None else o>>8&0xFF
            print(f'[+] LAND #{lands}: shot {shot}, ext {ext} ({ext/100:.2f} us), REPEAT {rep} ({rep*10} ns), trigger missed {nmiss}/{shot}, OPTCR = {h(o)} (RDP byte 0x{rdp or 0:02x});  UART: no 0x79 on that boot',flush=True)
            smem,fl=probe(0x1FFF0000),probe(0x08000000)
            print(f'    SWD read at the land: system memory 0x1FFF0000 = {smem};  flash 0x08000000 = {fl}   ("REFUSED" = that block is dead in this land, as in every land so far)',flush=True)
            if f'{rdp or 0:02X}' in SKIP and 'REFUSED' in smem and 'REFUSED' in fl:
                print(f'    (RDP byte 0x{rdp or 0:02x} is in SKIP_KINDS and both blocks are refused: counted only)',flush=True)   # 13:37: a land at 249.7 us was counted without its reads; the reads come first now
                try:
                    if J._dev is not None: J.swd_release()
                except Exception: pass
                continue
            if J._dev is None and not attach():
                print('  [!] SWD lost after the reads: nothing else on this land',flush=True); continue
            if done>=LANDS: print('    (experiment budget used on earlier lands; counted only)',flush=True); continue
            done+=1
            try:
                ok,alive=experiment(f'land {done}, REPEAT {rep}',ext,shot)
            except SystemExit as e:
                print(f'  [!] experiment: {e}',flush=True); ok,alive=False,False
            except Exception as e:
                print(f'  [!] experiment stopped: {type(e).__name__}: {e}',flush=True); ok,alive=False,False
            if ok:
                if J.swd_try() is not None:
                    mm,gmod,opt=boot_space()
                    print(f'  over SWD afterwards: OPTCR = {h(opt)};  SYSCFG_MEMRMP = {h(mm)} = {mode(mm)};  PB2 = {pb2()}',flush=True)
                print('[=] STOPPING: the bootloader answered.',flush=True); break
            if done>=LANDS:
                print(f'[=] stopping: the experiment has run on {done} land(s) without a bootloader answer.',flush=True); break
        else: print(f'[=] end of shots. Trigger missed {nmiss}/{MAXSHOTS}.',flush=True)
        print(f'[=] DONE: lands {lands}, experiments {done}.',flush=True)
    finally:
        try:    # leave: BOOT0 high, the Pico BOOT1 line low, feed CUT, target off, crowbar disarmed
            J.boot0(high=True); _b1(high=False); J.feed(cut=True); scope.io.target_pwr=False
            scope.io.glitch_lp=False; scope.io.glitch_hp=False
        except Exception as e: print(f'[!] cleanup: {type(e).__name__} {e}',flush=True)
        try: ser.close()
        except Exception: pass
        try: scope.dis()
        except Exception: pass

if __name__=='__main__':
    try: main()
    except KeyboardInterrupt: print('[=] stopped by hand (SIGINT); the cleanup in finally has run.',flush=True)
