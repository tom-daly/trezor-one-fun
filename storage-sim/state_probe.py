#!/usr/bin/env python
"""state_probe.py - MEASURE the state the downgrade glitch produces, whether SRAM survives the blips, and
which boot path the land takes. It prints values. It does not name a cause.

Why (2026-11-30): after seven runs the SRAM stub works and the UART works both ways, but in the glitched
state no reader has returned flash or ROM data. This script records what kind of state it is, in numbers.

Phases, in this order (PHASES env, default "fp,bl,persist,sweep"):
  fp      after one land, over SWD and before anything is loaded: FLASH_OPTCR (RDP byte, nWRP, user bits,
          lock), the undocumented word at 0x40023C18, FLASH_SR, FLASH_CR, FLASH_ACR, the clock registers;
          what the debugger can read (SRAM, address 0, flash, storage, system memory, OTP, UID); which boot
          path the chip took (boot-space remap register, the address-0 alias, firmware clock markers); and
          whether the option control register accepts its unlock keys (nothing is programmed).
  bl      BOOT1 at the chip (does the Pico's LOW reach pin 28 now?); then the SRAM stub: the chip clock
          measured by the stub; reads by the CPU from SRAM of flash, system memory and UID; a jump into
          the ROM (does the instruction fetch work when the data read does not?); then one BOOT0-low pin
          reset and what the core does after it.
  persist SRAM persistence, measured: the stub plus a known 32-bit pattern (unique per address) are
          written into SRAM in five zones (above the stub image, above its stack, above its markers,
          the rest of SRAM every 2 KB, CCM every 1 KB); then feed-held power blips with the re-glitch
          are fired. A blip that does not land leaves the chip at RDP2; a landed blip reopens SWD and
          (if the stub survived) answers on UART. At every land the pattern cells are read back: how
          many blips came before it, which addresses survived, and what replaced the ones that did
          not. A no-glitch blip at the end is the control.
  sweep   other glitch settings (REPEAT 9, 10, 12, 13 in the land window; REPEAT 11 around the 20490
          outlier): one land each, same fingerprint, one line per land.
  OPTW=2  adds the LAST step: program the option bytes with the values the option register already
          holds, i.e. force the reload that on the F205 only a programming sequence performs. Off by
          default. See RISKS.

Env: PHASES FPMODE(land|attach) EXT_MIN(20050) EXT_MAX(20200) MAXSHOTS(2500) OPTW(1) FETCH(1) B0TEST(1)
     P_LANDS(6) P_MAX(1500) P_EMIN(15550) P_EMAX(15760) P_STEP(1) P_BLIP_MS(5) P_REP(11)
     SWEEP(rep:lo:hi:maxshots, ...) SWEEP_MAX(400)
Run (from storage-sim; ~15-45 min; Ctrl-C is safe - cleanup runs):
  ./livewrap.sh glitch-results/<date>_state_probe.log /home/tdaly/.cwvenv/bin/python -u state_probe.py
On a STOCK chip (to take the genuine-RDP1 baseline for comparison, 1 min, no glitch fired):
  PHASES=fp,bl FPMODE=attach B0TEST=0 /home/tdaly/.cwvenv/bin/python -u state_probe.py

WHAT IT DOES TO THE CHIP: one downgrade glitch and more of the same in the sweep (every non-landing shot
boots the firmware, as in every downgrade run since October); pin resets; SRAM writes; feed-held blips.
The only write to anything but SRAM is the key sequence of the option unlock test (harmless: no
programming without OPTSTRT, and the register is locked again at once), and, with OPTW=2 only, an
option-byte programming sequence.
RISKS OF OPTW=2 (so it is opt-in): PM0059 2.6.2 - the sequence erases the user configuration sector and
programs all option bytes with the register's values. The RDP byte it writes is the one the register
already reads; the script refuses to write 0xAA or 0xCC. PM0059: a mass erase happens only when Level 1
is active and Level 0 is requested. If the sequence takes, the chip's option bytes have changed for
good (it would then read that RDP byte after every power-up). If it is refused, nothing changes.
"""
import os, re, time, struct
import chipwhisperer as cw, vxi11
import fpb_jg_dump as J
import romstub_run as R
R.LA=0                                                   # no logic analyzer in this script
NRST=J.NRST
FLASH=0x40023C00
ACR,KEYR,OPTKEYR,SR,CR,OPTCR,OPTCR1=(FLASH+o for o in (0x00,0x04,0x08,0x0C,0x10,0x14,0x18))
RCC_CR,RCC_PLLCFGR,RCC_CFGR,RCC_AHB1ENR,RCC_APB2ENR=(0x40023800,0x40023804,0x40023808,0x40023830,0x40023844)
SYSCFG_MEMRMP=0x40013800
GPIOA_MODER,GPIOB_IDR,USART1_CR1,USART1_BRR=0x40020000,0x40020410,0x4001100C,0x40011008
DHCSR,IDCODE,CPUID=0xE000EDF0,0xE0042000,0xE000ED00
OPTKEY1,OPTKEY2=0x08192A3B,0x4C5D6E7F                   # PM0059 Rev 5, section 2.6.2
ALIAS_ADDR=0x20000040; ALIAS_VAL=0xA110C0DE
FETCH_TARGET=0x1FFF0001                                 # the system memory, Thumb
PROBES=[('SRAM 0x20000000',0x20000000),('SRAM 0x20010000',0x20010000),('SRAM 0x2001FFFC',0x2001FFFC),
        ('CCM 0x10000000',0x10000000),('address 0 (boot space)',0x00000000),
        ('main flash 0x08000000',0x08000000),('storage 0x08008000',0x08008000),
        ('system memory 0x1FFF0000',0x1FFF0000),('OTP 0x1FFF7860',0x1FFF7860),('UID 0x1FFF7A10',0x1FFF7A10),
        ('flash size word 0x1FFF7A20',0x1FFF7A20)]
SR_BITS=[(16,'BSY'),(7,'PGSERR'),(6,'PGPERR'),(5,'PGAERR'),(4,'WRPERR'),(1,'OPERR'),(0,'EOP')]
ON_RECORD=('ON RECORD for stock chips (FINDINGS): OPTCR 0x0FFF55ED = chip-a at RDP1; 0x0FFFAAED = chip-c at RDP0, '
           '0x0FFFBBED = chip-c at RDP1. FLASH_SR / FLASH_CR / the word at 0x40023C18 of a stock chip are NOT on '
           'record: PHASES=fp FPMODE=attach on a stock chip takes them.')

PHASES=[p.strip() for p in os.environ.get('PHASES','fp,bl,persist,sweep').split(',') if p.strip()]
FPMODE=os.environ.get('FPMODE','land')
OPTW=int(os.environ.get('OPTW','1')); FETCH=int(os.environ.get('FETCH','1')); B0TEST=int(os.environ.get('B0TEST','1'))
P_LANDS=int(os.environ.get('P_LANDS','6')); P_MAX=int(os.environ.get('P_MAX','1500'))
P_EMIN=int(os.environ.get('P_EMIN','15550')); P_EMAX=int(os.environ.get('P_EMAX','15760')); P_STEP=int(os.environ.get('P_STEP','1'))
P_BLIP=float(os.environ.get('P_BLIP_MS','5'))/1000.; P_REP=int(os.environ.get('P_REP','11'))
SWEEP=os.environ.get('SWEEP','9:20050:20200:400,10:20050:20200:400,12:20050:20200:400,13:20050:20200:400,11:20440:20540:300')
J.MAXSHOTS=int(os.environ.get('MAXSHOTS','2500'))
scope=None
class LandMissed(Exception): pass

# ---- small helpers -----------------------------------------------------------------------------------------
def h(v): return 'unreadable' if v is None else f'0x{v:08x}'
def rd(a): return R.rd(a)
def wr(a,v): return R.wr(a,v)
def rdp_level(b): return '?' if b is None else ('0 (0xAA)' if b==0xAA else '2 (0xCC)' if b==0xCC else '1 (any other value)')
def rdp_of(optcr): return None if optcr is None else (optcr>>8)&0xFF
def text(v,err):
    if err: return f'REFUSED ({err})'
    return f'{h(v)}' + ('   <- all ones' if v==0xFFFFFFFF else '   <- all zero' if v==0 else '')
def reattach():
    """After a refused read the debug port can stay in a sticky-error state: fresh session (checked), else full release."""
    try:
        if J.swd_try() is not None:
            try: J._dev.get_mem32(0x20000000); return True
            except Exception: pass
    except Exception: pass
    J.swd_release(); return R.swd_attach()
def probe(addr):
    """One SWD read that may be refused: (value or None, error or None). Re-attaches after a refusal."""
    try: return J._dev.get_mem32(addr), None
    except Exception as e:
        err=f'{type(e).__name__}: {str(e)[:48]}'
        reattach(); return None, err
def pico_status():
    p=J._pico(); p.reset_input_buffer(); p.write(b'?'); p.flush(); time.sleep(0.12)
    return p.read_until(bytes([10])).strip().decode(errors='replace')
def pin_reset():
    setattr(scope.io,NRST,'high_z'); setattr(scope.io,NRST,'gpio_low'); time.sleep(0.05); setattr(scope.io,NRST,'high_z')
def power_cycle(off=0.3):
    setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False; time.sleep(off); scope.io.target_pwr=True; time.sleep(0.3)

# ---- phase fp: the state as the debugger sees it ------------------------------------------------------------
def fingerprint_swd(tag):
    print(f'---- [{tag}] flash controller and clock registers over SWD, before anything is loaded ----',flush=True)
    acr,sr,cr,optcr=rd(ACR),rd(SR),rd(CR),rd(OPTCR)
    rdp=rdp_of(optcr)
    print(f'  FLASH_ACR   (0x40023C00) = {h(acr)}    (PM0059 reset value 0x00000000)',flush=True)
    if sr is None: print('  FLASH_SR    (0x40023C0C) = unreadable',flush=True)
    else:
        names=[n for b,n in SR_BITS if sr>>b&1]; other=sr&~sum(1<<b for b,_ in SR_BITS)
        print(f'  FLASH_SR    (0x40023C0C) = {h(sr)}    set: {", ".join(names) or "none"}'
              +(f'; other set bits 0x{other:08x}' if other else '')+'    (PM0059 reset value 0x00000000)',flush=True)
    if cr is None: print('  FLASH_CR    (0x40023C10) = unreadable',flush=True)
    else:
        other=cr&0x7FFFFFFF
        print(f'  FLASH_CR    (0x40023C10) = {h(cr)}    LOCK (bit 31) = {cr>>31&1}'+(f'; other set bits 0x{other:08x}' if other else '')
              +'    (PM0059 reset value 0x80000000 = locked)',flush=True)
    if optcr is None: print('  FLASH_OPTCR (0x40023C14) = unreadable',flush=True)
    else:
        print(f'  FLASH_OPTCR (0x40023C14) = {h(optcr)}    RDP (15:8) = 0x{rdp:02x} -> level {rdp_level(rdp)};'
              f'  nWRP (27:16) = 0x{(optcr>>16)&0xFFF:03x};  nRST_STDBY.nRST_STOP.WDG_SW (7:5) = {(optcr>>5)&7:03b};'
              f'  bit 4 = {(optcr>>4)&1};  BOR_LEV (3:2) = {(optcr>>2)&3:02b};  OPTSTRT = {(optcr>>1)&1};  OPTLOCK = {optcr&1}',flush=True)
        reset=0x0FFFAAED
        cmp=lambda name,a,b: print(f'      vs PM0059 reset value 0x0FFFAAED: {name} {"same" if a==b else "DIFFERENT"} (0x{a:x} vs 0x{b:x})',flush=True)
        cmp('RDP byte      ',rdp,(reset>>8)&0xFF); cmp('nWRP          ',(optcr>>16)&0xFFF,(reset>>16)&0xFFF)
        cmp('user/BOR bits ',optcr&0xFC,reset&0xFC); cmp('OPTLOCK       ',optcr&1,reset&1)
    o1=rd(OPTCR1)
    if o1 is None: reattach(); o1=rd(OPTCR1)
    print(f'  word at 0x40023C18       = {h(o1)}    (read as asked, as "OPTCR1". PM0059 for the F205 documents no register there:'
          ' its flash register map ends at FLASH_OPTCR, so the RDP complement has no documented register on this part.)',flush=True)
    rcc,cfgr,pll=rd(RCC_CR),rd(RCC_CFGR),rd(RCC_PLLCFGR)
    if rcc is not None:
        print(f'  RCC_CR      (0x40023800) = {h(rcc)}    HSION={rcc&1} HSIRDY={rcc>>1&1} HSITRIM={(rcc>>3)&0x1F} HSICAL=0x{(rcc>>8)&0xFF:02x}'
              f' HSEON={rcc>>16&1} HSERDY={rcc>>17&1} PLLON={rcc>>24&1} PLLRDY={rcc>>25&1}',flush=True)
    if cfgr is not None:
        print(f'  RCC_CFGR    (0x40023808) = {h(cfgr)}    SW={cfgr&3} SWS={(cfgr>>2)&3} HPRE={(cfgr>>4)&0xF} PPRE1={(cfgr>>8)&7}'
              f' PPRE2={(cfgr>>11)&3}    (reset value 0x00000000: HSI, every prescaler /1)',flush=True)
    print(f'  RCC_PLLCFGR (0x40023804) = {h(pll)}',flush=True)
    idc,cpu=rd(IDCODE),rd(CPUID)
    print(f'  DBGMCU_IDCODE (0xE0042000) = {h(idc)}    DEV_ID 0x{(idc or 0)&0xFFF:03x}  REV_ID 0x{(idc or 0)>>16&0xFFFF:04x}'
          f'    CPUID = {h(cpu)}',flush=True)
    print('  -- one SWD read per region --',flush=True)
    reads={}
    for name,addr in PROBES:
        v,err=probe(addr); reads[name]=(v,err)
        print(f'  {name:30s} 0x{addr:08x}: {text(v,err)}',flush=True)
    if J._dev is None: reattach()
    print('  '+ON_RECORD,flush=True)
    return dict(acr=acr,sr=sr,cr=cr,optcr=optcr,optcr1=o1,rdp=rdp,rcc=rcc,cfgr=cfgr,pll=pll,reads=reads)

def clocks_on():
    """GPIOA, GPIOB, USART1 and SYSCFG clocks on, so that their registers read back (a gated peripheral reads as 0).
    Returns what the two enable registers held before."""
    ae,a2=rd(RCC_AHB1ENR),rd(RCC_APB2ENR)
    wr(RCC_AHB1ENR,(ae or 0)|0x00000003); wr(RCC_APB2ENR,(a2 or 0)|0x00004010); time.sleep(0.01)
    return ae,a2

def pb2_level():
    clocks_on()                                           # GPIOB_IDR reads 0 with the GPIOB clock gated off
    vals=[]
    for _ in range(4):
        v=rd(GPIOB_IDR)
        if v is None: return 'unreadable'
        vals.append(v>>2&1)
    return 'LOW' if set(vals)=={0} else 'HIGH' if set(vals)=={1} else 'UNSTABLE'

def boot_path(tag):
    """Which boot space did the reset select, and are the firmware's / the bootloader's fingerprints present?"""
    print(f'---- [{tag}] boot path, read before anything is loaded ----',flush=True)
    ae,a2=clocks_on()                                      # the register values are printed first (phase fp)
    print(f'  (GPIOA, GPIOB, USART1 and SYSCFG clocks were switched on by this script for the reads below:'
          f' RCC_AHB1ENR {h(ae)} -> {h(rd(RCC_AHB1ENR))}, RCC_APB2ENR {h(a2)} -> {h(rd(RCC_APB2ENR))})',flush=True)
    wr(ALIAS_ADDR,ALIAS_VAL); time.sleep(0.005)
    mm=rd(SYSCFG_MEMRMP); al=rd(ALIAS_ADDR&0x00000FFF)
    dh=rd(DHCSR); rcc=rd(RCC_CR); cfgr=rd(RCC_CFGR)
    gam=rd(GPIOA_MODER); uc=rd(USART1_CR1); ub=rd(USART1_BRR); b1=pb2_level()
    mode={0:'main flash at address 0',1:'system memory at address 0',2:'SRAM at address 0',3:'SRAM at address 0'}
    facts=[]
    if mm is not None:
        print(f'  SYSCFG_MEMRMP (0x40013800) = {h(mm)}    MEM_MODE = {mm&3:02b} -> {mode.get(mm&3,"?")}'
              '    (RM0033 7.2.1: after reset these bits take the value selected by the BOOT pins)',flush=True)
        facts.append(f'boot space selected by the last reset = {mode.get(mm&3,"?").split(" at ")[0]}')
    print(f'  address-0 alias: wrote {h(ALIAS_VAL)} at 0x{ALIAS_ADDR:08x}; address 0x{ALIAS_ADDR&0x00000FFF:04x} reads {h(al)}'
          f' -> address 0 {"IS" if al==ALIAS_VAL else "is NOT"} SRAM',flush=True)
    if dh is not None:
        print(f'  core: {R.core_state(dh)}',flush=True); facts.append(f'core lockup flag = {dh>>19&1}')
    if rcc is not None and cfgr is not None:
        print(f'  RCC_CR = {h(rcc)}   HSEON={rcc>>16&1} HSERDY={rcc>>17&1} PLLON={rcc>>24&1} PLLRDY={rcc>>25&1};'
              f'   RCC_CFGR = {h(cfgr)}  SWS={(cfgr>>2)&3}',flush=True)
        facts.append('HSE or PLL on, or SYSCLK not HSI = '+('yes' if (rcc&0x03010000) or (cfgr&0xC) else 'no'))
    print(f'  USART1 CR1 = {h(uc)}  BRR = {h(ub)}   (the ST system bootloader sets these before it listens on PA9/PA10);'
          f'  GPIOA_MODER = {h(gam)}   (reset value 0xA8000000)',flush=True)
    facts.append('USART1 configured = '+('yes' if uc else 'no'))
    facts.append(f'BOOT1 (PB2) at the chip right now = {b1}')
    print('  MEASURED: '+'; '.join(facts)+'.',flush=True)

def option_unlock_test(tag):
    """PM0059 2.6.2: the option bytes can only be changed after OPTKEY1 then OPTKEY2 clear OPTLOCK. No OBL_LAUNCH
    bit exists on the F205 (PM0059, F2 edition): the option bytes are reloaded by a reset or at the end of a
    programming sequence. Here nothing is programmed: OPTSTRT is never set, and OPTLOCK is set again at once."""
    print(f'---- [{tag}] does the option control register accept its unlock keys? (nothing is programmed) ----',flush=True)
    R.halt_core()                                          # set_rdp1.py: a running core can disturb option register writes
    cur=rd(OPTCR)
    print(f'  FLASH_OPTCR before            = {h(cur)}   OPTLOCK = {cur&1 if cur is not None else "?"}',flush=True)
    wr(OPTKEYR,OPTKEY1); wr(OPTKEYR,OPTKEY2); time.sleep(0.05)
    aft=rd(OPTCR)
    if aft is None: print('  FLASH_OPTCR after the keys     = unreadable',flush=True); return None
    print(f'  FLASH_OPTCR after OPTKEY1+2    = {h(aft)}   OPTLOCK = {aft&1}',flush=True)
    if aft&1:
        print('  MEASURED: OPTLOCK is still set - the keys did not unlock the option control register in this state.',flush=True)
        return False
    wr(OPTCR,(aft&~2)|1); time.sleep(0.05); fin=rd(OPTCR)
    print(f'  locked again, OPTSTRT never set: FLASH_OPTCR = {h(fin)}   OPTLOCK = {fin&1 if fin is not None else "?"}'
          f'   RDP still 0x{rdp_of(fin) or 0:02x}',flush=True)
    print('  MEASURED: OPTLOCK cleared on the keys - the option control register accepted the unlock in this state.',flush=True)
    return True

# ---- phase bl: BOOT1, the stub, a fetch from the ROM, a BOOT0-low reset ----------------------------------
def boot1_check():
    print("---- BOOT1 at the chip: does the Pico's LOW reach pin 28 now? ----",flush=True)
    J.boot1(high=False); lo=pb2_level()
    J.boot1(high=True); hi=pb2_level()
    print(f'  PB2 with Pico GP13 LOW: {lo};   with GP13 HIGH: {hi}',flush=True)
    if lo=='LOW':
        print('  [+] a LOW reaches the chip now: resetting with BOOT0 high / BOOT1 low and calling the ST bootloader',flush=True)
        J.swd_release()
        ok=R.bl_report(scope,ser_global,'BOOT1 low at the chip, pin reset')
        print('  MEASURED: bootloader handshake with BOOT1 low = '+('ANSWERED (0x7F -> 0x79)' if ok else 'no 0x79'),flush=True)
        return True
    print('  MEASURED: a LOW does not reach pin 28 -> entry into the system bootloader with BOOT1 low cannot be tested from software.',flush=True)
    print('  RM0033 p.58: "The values on the BOOT pins are latched on the 4th rising edge of SYSCLK after a reset."')
    print('            So no program can set BOOT1 for the BootROM; the pin has to be low when the reset ends.')
    return False

def stub_start(img,tag='S'):
    """SWD attached. Loads the stub, resets into it, reads the chip clock out of the baud it measures. Core runs after."""
    R.load_image(img,f'[{tag}] stub')
    for i in range(R.MARKWORDS): J._dev.set_mem32(R.MARK+4*i,0)
    J.boot1(high=True); J.swd_release()
    data,arr,hit,npoke,t=R.reset_capture(scope,ser_global,R.MEASURED,poke=R.POKE,mark=False)
    m=re.search(rb'boot 0x([0-9a-f]{8}) brr 0x([0-9a-f]{8})',data)
    if not m:
        print(f'  [.] the stub did not answer with its measured-rate banner ({len(data)} bytes received)',flush=True); return False,None
    brr=int(m.group(2),16)
    i0=max(0,data.find(b'ROMDUMP')-1)
    print(f'  CLOCK measured by the stub: {brr} HCLK ticks per host bit -> chip clock = {brr*115200/1e6:.2f} MHz   ({data[i0:data.find(b")",i0)+1]!r})',flush=True)
    return True,brr

def read_markers():
    """The stub's progress and fault record straight from SRAM. Attaches SWD and releases it again."""
    if J.swd_try() is None and not R.swd_attach(): return None
    m=[rd(R.MARK+4*i) for i in range(R.MARKWORDS)]
    J.swd_release(); return m

def quiet(ser,window=0.06,limit=1.5):
    """Empty the input and wait until the line has been silent for `window` seconds (the stub repeats its banner when idle)."""
    ser.timeout=0.01; ser.reset_input_buffer(); t0=time.monotonic(); tq=t0
    while time.monotonic()-t0<limit:
        if ser.read(64): tq=time.monotonic()
        if time.monotonic()-tq>=window: break
    ser.timeout=0.05

def cpu_read(addr,name):
    """One read by the CPU, executing from SRAM. Returns (state, value or record, stub alive after)."""
    ser=ser_global
    quiet(ser)                                             # no idle banner in progress when the command goes out
    ser.write(b'X'+struct.pack('>I',addr)); ser.flush()
    buf=b''; t0=time.monotonic()
    while time.monotonic()-t0<0.25 and len(buf)<4: buf+=ser.read(4-len(buf))
    time.sleep(0.04); buf+=R.drain(ser,0.02)               # an answer is exactly 4 bytes, then silence; a fault report is longer
    if len(buf)==4:
        v=struct.unpack('>I',buf)[0]
        print(f'  CPU from SRAM read {name} 0x{addr:08x}: {h(v)}'+('   <- all ones' if v==0xFFFFFFFF else '   <- all zero' if v==0 else ''),flush=True)
        return 'OK',v,True
    time.sleep(0.4); buf+=R.drain(ser,0.3)
    crash=re.search(rb'CRASH[^\n]*',buf)
    m=read_markers()
    print(f'  CPU from SRAM read {name} 0x{addr:08x}: NO VALUE.',flush=True)
    if crash: print('      the stub reported on UART: '+crash.group(0).decode(errors='replace'),flush=True)
    if m:
        print('      '+R.marker_text(m).replace('\n    ','\n      '),flush=True)
        if m[3]==1 and m[16] is not None:
            print(f'      -> the fault record names address {h(m[16])}'+(' = the address asked for' if m[16]==addr else ' (NOT the address asked for)'),flush=True)
    else: print('      no progress block could be read over SWD',flush=True)
    alive=R.stub_wait(scope,ser)
    if not alive: print('  [!] the stub did not come back after that read',flush=True)
    return 'FAULT',m,alive

def fetch_test():
    print(f'---- can the CPU FETCH an instruction from the system memory while executing from SRAM? (jump to 0x{FETCH_TARGET:08x}) ----',flush=True)
    ser=ser_global
    quiet(ser)
    ser.write(b'J'+struct.pack('>I',FETCH_TARGET)); ser.flush(); time.sleep(0.3)
    print(f'  the stub said: {R.drain(ser,0.1)!r}',flush=True)
    m=read_markers()
    if m is None: print('  [!] SWD will not attach after the jump: no result',flush=True); return
    pc=None
    if m[3]==1:
        pc,cfsr=m[5],m[13]; ibus=(cfsr or 0)>>8&1
        print('  '+R.marker_text(m).replace('\n    ','\n      '),flush=True)
        if ibus and pc is not None and (pc&~1)==(FETCH_TARGET&~1):
            print(f'  MEASURED: instruction fetch from 0x{FETCH_TARGET&~1:08x} REFUSED - instruction bus error (IBUSERR), stacked PC = {h(pc)}.',flush=True)
        elif ibus:
            print(f'  MEASURED: instruction bus error (IBUSERR) at stacked PC = {h(pc)}, not at the jump target.',flush=True)
        else:
            print(f'  MEASURED: the core faulted at stacked PC = {h(pc)} with CFSR = {h(cfsr)}: no instruction bus error.',flush=True)
    else:
        if R.swd_attach():
            halted,regs=R.core_regs(); pc=regs.get('PC') if halted else None
            print(f'  no fault record. Core halted: PC = {h(pc)} -> {R.where(pc) if halted else "the core would not halt"}',flush=True)
            J.swd_release()
        else: print('  no fault record; SWD does not attach',flush=True)
        print(f'  MEASURED: no fault after the jump; the core is at PC = {h(pc)}.',flush=True)
    if not R.stub_wait(scope,ser): print('  [!] the stub did not come back after the jump',flush=True)

def flashboot_test():
    print('---- one BOOT0-LOW pin reset: what does the core do after it? (debugger attached since power-on) ----',flush=True)
    J.boot0(high=False); pin_reset(); time.sleep(0.5)
    if not R.swd_attach():
        print('  MEASURED: SWD does not attach after that reset.',flush=True); J.boot0(high=True); return 'SWD closed'
    rcc,cfgr,dh=rd(RCC_CR),rd(RCC_CFGR),rd(DHCSR)
    halted,regs=R.core_regs(); pc=regs.get('PC') if halted else None
    print(f'  core: {R.core_state(dh) if dh is not None else "?"}',flush=True)
    print(f'  PC = {h(pc)}   SP = {h(regs.get("SP"))}   -> '+(R.where(pc) if halted else 'the core would not halt: no PC'),flush=True)
    fw = bool(rcc is not None and ((rcc>>16&1) or (rcc>>24&1))) or bool(cfgr is not None and (cfgr>>2)&3)
    if rcc is not None and cfgr is not None:
        print(f'  RCC_CR = {h(rcc)}   HSEON={rcc>>16&1} HSERDY={rcc>>17&1} PLLON={rcc>>24&1} PLLRDY={rcc>>25&1};   RCC_CFGR = {h(cfgr)}  SWS={(cfgr>>2)&3}',flush=True)
    if pc is not None and pc&0xFFFFFFFE==0xFFFFFFFE:
        print('  MEASURED: PC = all ones - the core was sent to address 0xFFFFFFFF.',flush=True); out='PC = all ones'
    elif fw or (pc is not None and 0x08000000<=pc<0x08100000):
        print('  MEASURED: the core executes in main flash and/or HSE or PLL is on - a program from flash is running.',flush=True); out='a flash program is running'
    else:
        print('  MEASURED: neither an all-ones PC nor a flash program; register values above.',flush=True); out=f'PC {h(pc)}, no firmware clock'
    J.swd_release(); J.boot0(high=True)
    return out

# ---- phase persist: SRAM through blips -----------------------------------------------------------------------
def pattern(a): return (0x5AA5C33C ^ a ^ ((a<<1)&0xFFFFFFFF)) & 0xFFFFFFFF
ZONES=[('0x20000E00-0x200010FF (just above the stub image)',0x20000E00,0x20001100,0x40),
       ('0x20001900-0x20001EFF (above the stub stack)',0x20001900,0x20001F00,0x40),
       ('0x20002100-0x20002FFF (above the stub markers)',0x20002100,0x20003000,0x80),
       ('0x20003000-0x2001FFFF (rest of SRAM, every 2 KB)',0x20003000,0x20020000,0x800),
       ('0x10000000-0x1000FFFF (CCM, every 1 KB)',0x10000000,0x10010000,0x400)]
def pattern_cells(stub):
    if len(stub)>0xE00: raise RuntimeError('the stub image has outgrown 0xE00 bytes: move the pattern zones')
    return [a for _,lo,hi,st in ZONES for a in range(lo,hi,st)]
def map_report(res):
    for name,lo,hi,_ in ZONES:
        r=[x for x in res if lo<=x[0]<hi]; bad=[x for x in r if not x[1]]
        line=f'      {name:52s} survived {len(r)-len(bad)}/{len(r)}'
        if bad:
            z=sum(1 for x in bad if x[2]==0); o=sum(1 for x in bad if x[2]==0xFFFFFFFF)
            line+=f'   replaced by: zero {z}, all-ones {o}, other {len(bad)-z-o}   e.g. 0x{bad[0][0]:08x}: was 0x{pattern(bad[0][0]):08x}, now {h(bad[0][2])}'
        print(line,flush=True)
def image_intact(img):
    try:
        got=b''.join(struct.pack('<I',J._dev.get_mem32(J.SRAM+i)) for i in range(0,len(img),4))
        d=sum(1 for i in range(len(img)) if got[i]!=img[i])
        print(f'      stub image in SRAM: {len(img)-d} of {len(img)} bytes as written',flush=True)
    except Exception as e: print(f'      stub image: check failed ({type(e).__name__})',flush=True)
def anchor_blip():
    """Siglent CH2 = nRST, rising through 0.5 V -> TRIG OUT -> tio3: the anchor of every feed-held re-glitch land."""
    s=J._sigdev(); lvl=0.5
    s.write('C2:TRSL POS'); s.write('TRSE EDGE,SR,C2,HT,OFF'); s.write(f'C2:TRLV {lvl}V'); time.sleep(0.2)
    try: got=float(s.ask('C2:TRLV?').strip().split()[-1].rstrip('V'))
    except Exception: got=None
    if got is None or abs(got-lvl)>0.05: raise RuntimeError(f'C2:TRLV set {lvl} V but read back {got}')
    print(f'[.] blip anchor: nRST (C2) rising @ {got} V  ({s.ask("TRSE?").strip()})',flush=True)
def poke_listen(secs=0.2):
    """One 0x55, then what the line delivers for `secs`. A live stub answers within ~10 ms (it measures the
    0x55, then sends its banner); silence for the whole window = not landed, or the stub did not survive."""
    ser=ser_global
    ser.timeout=0.03; ser.reset_input_buffer(); ser.write(R.POKE); ser.flush()
    buf=b''; t0=time.monotonic()
    while time.monotonic()-t0<secs:
        buf+=ser.read(256)
        if b'brr 0x' in buf: break
    return buf
def blip(ext,glitch):
    """Feed-held power blip (the feed must be HELD). With the glitch: armed on the nRST anchor."""
    g=scope.glitch
    if glitch:
        J.sig_arm(); g.ext_offset=ext; scope.arm()
    setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False
    time.sleep(P_BLIP); scope.io.target_pwr=True
    fired=False
    if glitch:
        try: fired=(not scope.capture())
        except Exception: pass
    time.sleep(0.03)
    return fired

def persistence(stub):
    ser=ser_global
    print(f'---- SRAM PERSISTENCE: {P_LANDS} landed blips wanted, at most {P_MAX} blips, ext {P_EMIN}..{P_EMAX} step {P_STEP},'
          f' REPEAT {P_REP}, blip {P_BLIP*1000:.1f} ms ----',flush=True)
    print('  A blip that does not land leaves the chip at RDP2 (SWD closed). A landed blip reopens SWD; if the stub survived, it answers 0x55 on UART.',flush=True)
    if J.swd_try() is None and not R.swd_attach():
        print('  [!] SWD does not attach: no glitched state left for this test - skipped',flush=True); return []
    cells=pattern_cells(stub)
    def load(with_stub):
        if with_stub:
            R.load_image(stub,'[P] stub')
            for i in range(R.MARKWORDS): J._dev.set_mem32(R.MARK+4*i,0)
        for a in cells: J._dev.set_mem32(a,pattern(a))
        bad=[a for a in cells if J._dev.get_mem32(a)!=pattern(a)]
        print(f'  [.] {"stub + " if with_stub else ""}pattern written: {len(cells)} cells, {len(bad)} failed to verify',flush=True)
        return not bad
    def online():
        J.swd_release(); return R.stub_wait(scope,ser)
    anchor_blip(); J.boot1(high=True)
    if not (load(True) and online()):
        print('  [!] the stub did not come up before the first blip - test abandoned',flush=True); return []
    want=('MODE=MAN','EN=0','B0=1')
    J.feed(cut=False)                                      # HELD from here to the end of the test (the target is powered)
    ack=pico_status()
    print(f'[.] feed HELD for the whole test; pico status: {ack}',flush=True)
    if not all(w in ack for w in want): print(f'[!] the Pico is not in the state this test needs ({" ".join(want)}) - results are not valid',flush=True)
    scope.adc.timeout=0.15; scope.glitch.repeat=P_REP
    exts=list(range(P_EMIN,P_EMAX+1,P_STEP)); rec=[]; n=k=fired_n=0; t0=time.monotonic()
    while len(rec)<P_LANDS and n<P_MAX:
        n+=1; ext=exts[(n-1)%len(exts)]
        if blip(ext,True): fired_n+=1
        buf=poke_listen(); m=re.search(rb'boot 0x([0-9a-f]{8}) brr 0x([0-9a-f]{8})',buf)
        if m: alive=True
        elif J.swd_try() is not None:
            try: r=J.rdp_of()
            except Exception: r=None
            alive=False
            if r==0xCC: print(f'  [!] blip {n}: SWD attached but the RDP byte reads 0xCC - not a land; stopping the test',flush=True); break
        else:
            k+=1
            if n%50==0:
                ack=pico_status()
                print(f'    ...{n} blips ({time.monotonic()-t0:.0f} s): {len(rec)} landed, {k} failed since the last land,'
                      f' trigger fired {fired_n}/{n}   pico[{ack}]',flush=True)
                if not all(w in ack for w in want): print('[!] PICO STATE CHANGED - results after this line are not valid',flush=True)
            continue
        if J._dev is None and not R.swd_attach(): print('  [!] SWD lost on a landed blip - test stopped',flush=True); break
        print(f'  [P] LAND #{len(rec)+1}: blip {n}, {k} failed blip(s) since the previous land, ext {ext},'
              + (f' stub boot count 0x{int(m.group(1),16):08x}' if alive else ' no stub answer'),flush=True)
        res=[]
        for a in cells:
            v=rd(a); res.append((a,v==pattern(a),v))
        map_report(res); image_intact(stub)
        rec.append(dict(n=n,k=k,ext=ext,alive=alive,survived=sum(1 for x in res if x[1]),cells=len(cells)))
        k=0
        if len(rec)>=P_LANDS: break
        if not (load(not alive) and online()): print('  [!] the stub did not come back for the next sample - test stopped',flush=True); break
    J.swd_release()                                        # control: a blip WITHOUT the glitch must take the chip back to RDP2
    setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False; time.sleep(P_BLIP); scope.io.target_pwr=True; time.sleep(0.05)
    cbuf=poke_listen(); catt=(J.swd_try() is not None)
    print(f'  [P] CONTROL, a blip without the glitch: stub answer = {"yes" if cbuf else "no"};  SWD attaches = {"yes" if catt else "no"}',flush=True)
    if catt or cbuf: print('  [!] CONTROL FAILED: a blip without the glitch did not take the chip back to RDP2 - the results above are NOT valid.',flush=True)
    else: print('  [P] control: a blip without the glitch takes the chip back to RDP2 (no stub answer, SWD closed).',flush=True)
    print(f'[=] PERSISTENCE: {len(rec)} landed blip(s) in {n} blips ({fired_n} triggers fired).',flush=True)
    for r in rec:
        print(f'    land at blip {r["n"]} (ext {r["ext"]}): {r["k"]} failed blip(s) before it; stub {"answered" if r["alive"] else "silent"};'
              f' pattern cells intact {r["survived"]}/{r["cells"]}',flush=True)
    if rec:
        answered=sum(1 for r in rec if r['alive']); zero=[r['n'] for r in rec if r['k']==0]
        print(f'  MEASURED: the stub answered after {answered} of {len(rec)} landed blips; pattern cells intact at every land: '
              f'{sum(1 for r in rec if r["survived"]==r["cells"])} of {len(rec)}; no cell intact at: {sum(1 for r in rec if r["survived"]==0)} of {len(rec)}.',flush=True)
        print(f'  MEASURED: lands preceded by ZERO failed blips (a landed blip alone): {len(zero)}'+(f' (at blip {zero})' if zero else '')
              + (' -> survival through a landed blip alone is measured by those.' if zero else
                 ' -> survival through a landed blip ALONE is not measured by this run. The per-zone lines above still show, for every zone,'
                 ' whether its cells came through the failed blips AND the landed blip.'),flush=True)
    J.feed(cut=True); scope.adc.timeout=0.5; scope.glitch.repeat=11
    return rec

# ---- the downgrade ------------------------------------------------------------------------------------------
def land(rep,lo,hi,maxshots,tag):
    """Feed-cut downgrade sweep (the body of fpb_jg_dump.land_rdp1, with REPEAT and window as arguments).
    SWD must be detached. Returns (shot, ext, RDP byte) of the first shot after which SWD opens with any RDP byte but 0xCC."""
    J.feed(cut=True); J.sig_anchor('vcap')
    g=scope.glitch; g.repeat=rep; ntrig=0
    print(f'[.] downgrade [{tag}]: REPEAT {rep}, ext {lo}..{hi}, feed CUT, BOOT0 high; at most {maxshots} shots',flush=True)
    for shot in range(1,maxshots+1):
        ext=lo+((shot-1)%(hi-lo+1))
        setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False; time.sleep(J.OFF_MS/1000.)
        J.sig_arm(); g.ext_offset=ext; scope.arm(); scope.io.target_pwr=True
        try:
            if not scope.capture(): ntrig+=1
        except Exception: pass
        time.sleep(0.03)
        rdp=None
        if J.swd_try() is not None:
            try: rdp=J.rdp_of()
            except Exception: rdp=None
        if rdp is not None and rdp!=0xCC:
            print(f'[+] LANDED [{tag}]: shot {shot}, ext {ext} ({ext/100:.2f} us), trigger fired {ntrig}/{shot}, OPTCR RDP byte 0x{rdp:02x}',flush=True)
            return shot,ext,rdp
        if shot%50==0: print(f'    ...{shot} shots  trig={ntrig}/{shot}',flush=True)
    raise LandMissed(f'no land in {maxshots} shots (trigger fired {ntrig}/{maxshots})')

def full_signature(stub,tag,rep,ext,do_b0=True):
    """What is measured on a land: registers, boot path, stub clock, one CPU read of flash, the BOOT0-low reset. SWD attached."""
    fp=fingerprint_swd(tag)
    try: boot_path(tag)
    except Exception as e: print(f'  [!] boot path: {type(e).__name__}: {e}',flush=True)
    clock=cpiflash='not measured'
    try:
        if R.swd_attach():
            ok,brr=stub_start(stub,tag)
            if ok:
                clock=f'{brr*115200/1e6:.2f} MHz (brr {brr})'
                state,val,alive=cpu_read(0x08000000,'main flash')
                cpiflash=h(val) if state=='OK' else ('fault record names '+h(val[16]) if val and val[3]==1 and val[16] is not None else 'FAULT (no record)')
            else: clock=cpiflash='stub silent'
        else: print('  [!] SWD will not attach for the stub',flush=True)
    except Exception as e: print(f'  [!] stub step: {type(e).__name__}: {e}',flush=True)
    fb='not tested'
    if do_b0:
        try: fb=flashboot_test()
        except Exception as e: print(f'  [!] BOOT0-low test: {type(e).__name__}: {e}',flush=True)
    g=lambda key: ('REFUSED' if fp['reads'][key][1] else h(fp['reads'][key][0]))
    sig=(f'STATE [{tag}] REPEAT {rep} ext {ext}: RDP=0x{fp["rdp"] or 0:02x} OPTCR={h(fp["optcr"])} word@0x40023C18={h(fp["optcr1"])} '
         f'FLASH_SR={h(fp["sr"])} FLASH_CR={h(fp["cr"])} FLASH_ACR={h(fp["acr"])} HSICAL=0x{(fp["rcc"] or 0)>>8&0xFF:02x} clock={clock} | '
         f'debugger: flash={g("main flash 0x08000000")} system memory={g("system memory 0x1FFF0000")} | '
         f'CPU from SRAM: flash={cpiflash} | after a BOOT0-low reset: {fb}')
    print(sig,flush=True)
    return sig

# ---- phase sweep --------------------------------------------------------------------------------------------
def parse_sweep(spec):
    out=[]
    for item in spec.split(','):
        p=[int(x) for x in item.split(':')]
        if len(p)==3: p.append(int(os.environ.get('SWEEP_MAX','400')))
        if len(p)!=4 or p[1]>p[2]: raise SystemExit(f'[!] SWEEP item "{item}" is not rep:lo:hi[:maxshots]')
        out.append(tuple(p))
    return out

def sweep(stub):
    settings=parse_sweep(SWEEP); sigs=[]
    print(f'---- SWEEP: {len(settings)} setting(s), one land each, then the same measurements ----',flush=True)
    for rep,lo,hi,mx in settings:
        tag=f'r{rep} {lo}-{hi}'
        try:
            J.swd_release(); power_cycle(0.3)                 # leave any earlier state
            shot,ext,rdp=land(rep,lo,hi,mx,tag)
        except LandMissed as e:
            print(f'[=] [{tag}] NO LAND: {e}',flush=True); sigs.append(f'STATE [{tag}]: no land in {mx} shots'); continue
        sigs.append(full_signature(stub,tag,rep,ext,do_b0=bool(B0TEST)))
    print('[=] SWEEP SUMMARY',flush=True)
    for s in sigs: print('  '+s,flush=True)
    return sigs

# ---- OPTW=2: force the option-byte reload ------------------------------------------------------------------
def option_program_same(stub):
    """OPTW=2 only. Programs the option bytes with the values FLASH_OPTCR already holds. See the module docstring."""
    print('==== OPTW=2: programming the option bytes with the values the option register already holds ====',flush=True)
    print('  PM0059 2.6.2: this erases the user configuration sector and programs all option bytes from FLASH_OPTCR.',flush=True)
    print('  On the F205 a programming sequence is the only reload of the option bytes other than a reset.',flush=True)
    if J.swd_try() is None and not R.swd_attach():
        J.swd_release(); power_cycle(0.3); land(11,J.EXT_MIN,J.EXT_MAX,J.MAXSHOTS,'for OPTW')
    before=fingerprint_swd('OPTW before')
    R.halt_core()
    cur=rd(OPTCR); rdp=rdp_of(cur)
    if rdp in (None,0xAA,0xCC):
        print(f'  [!] OPTCR RDP byte is 0x{(rdp or 0):02x}: this step never writes level 0 or level 2 - NOT DONE',flush=True); return
    wr(OPTKEYR,OPTKEY1); wr(OPTKEYR,OPTKEY2); time.sleep(0.05)
    aft=rd(OPTCR)
    if aft is None or aft&1:
        print(f'  [=] OPTLOCK = {aft&1 if aft is not None else "?"} after the keys: the option bytes cannot be changed in this state. Nothing written.',flush=True); return
    new=aft&~1&~2                                            # the same values, unlocked, not started
    wr(OPTCR,new); time.sleep(0.02); staged=rd(OPTCR)
    print(f'  staged FLASH_OPTCR = {h(staged)}   (RDP byte 0x{rdp_of(staged) or 0:02x}, OPTLOCK {staged&1 if staged is not None else "?"},'
          f' OPTSTRT {(staged or 0)>>1&1})',flush=True)
    if staged is None or rdp_of(staged)!=rdp or staged&1 or staged>>1&1:
        print('  [!] the register did not keep its staged value - stopped before OPTSTRT, nothing written',flush=True); return
    print('  setting OPTSTRT (this programs the option bytes) ...',flush=True)
    wr(OPTCR,new|2)
    busy=None
    for _ in range(600):
        s=rd(SR)
        if s is None: break
        busy=bool(s>>16&1)
        if not busy: break
        time.sleep(0.01)
    print(f'  FLASH_SR after the sequence = {h(rd(SR))}   (BSY = {busy})',flush=True)
    if not R.swd_attach(): print('  [!] SWD will not attach after the sequence',flush=True); return
    after=fingerprint_swd('OPTW after')
    print('  -- the same reads, before and after --',flush=True)
    for name,_ in PROBES: print(f'    {name:30s} before: {text(*before["reads"][name])}   after: {text(*after["reads"][name])}',flush=True)
    try:
        ok,brr=stub_start(stub,'OPTW')
        if ok: cpu_read(0x08000000,'main flash')
        flashboot_test()
    except Exception as e: print(f'  [!] tests after the reload: {type(e).__name__}: {e}',flush=True)
    J.swd_release(); J.feed(cut=True); power_cycle(0.5)    # does it survive a power-up, i.e. did the option bytes change?
    if J.swd_try() is not None:
        v=rd(OPTCR); print(f'  AFTER A POWER CYCLE: SWD attaches; FLASH_OPTCR = {h(v)}  RDP byte 0x{rdp_of(v) or 0:02x}',flush=True)
    else:
        print('  AFTER A POWER CYCLE: SWD does not attach (what the chip does at RDP2).',flush=True)

# ---- main ---------------------------------------------------------------------------------------------------
ser_global=None
def main():
    global scope,ser_global
    stub=open(R.STUB,'rb').read()
    if stub[4:8]!=struct.pack('<I',0x20000301): raise SystemExit(f'[!] {R.STUB}: reset vector is not 0x20000301 - rebuild (make -C romstub)')
    for p in PHASES:
        if p not in ('fp','bl','persist','sweep'): raise SystemExit(f'[!] unknown phase "{p}" (fp, bl, persist, sweep)')
    if FPMODE not in ('land','attach'): raise SystemExit('[!] FPMODE must be land or attach')
    if FPMODE=='attach' and ('persist' in PHASES or 'sweep' in PHASES or OPTW==2):
        raise SystemExit('[!] FPMODE=attach fires no glitch: only PHASES=fp,bl and OPTW<=1 make sense with it')
    if P_EMAX<P_EMIN or P_STEP<1: raise SystemExit('[!] bad P_EMIN / P_EMAX / P_STEP')
    ser=J.ser_open(); ser.timeout=0.02; ser.write_timeout=0.5; ser_global=ser
    scope=cw.scope(); scope.clock.clkgen_freq=100e6                 # clkgen FIRST
    for _ in range(30):
        if scope.clock.adc_locked: break
        time.sleep(0.2)
    try: scope.clock.adc_src='clkgen_x1'; scope.clock.reset_adc(); time.sleep(0.3)
    except Exception: pass
    scope.adc.samples=24400; scope.adc.offset=0; scope.adc.basic_mode='rising_edge'; scope.adc.decimate=10; scope.adc.timeout=0.5
    g=scope.glitch; g.clk_src='clkgen'; g.output='enable_only'; g.trigger_src='ext_single'
    g.width=40; g.offset=-45; g.repeat=11
    scope.io.glitch_lp=True; scope.io.glitch_hp=False
    scope.trigger.triggers='tio3'; scope.io.tio3='high_z'
    scope.io.tio1='high_z'; scope.io.tio2='high_z'; setattr(scope.io,NRST,'high_z')
    J.feed(cut=True); J.boot0(high=True); J.boot1(high=True)        # BOOT0 stays HIGH for the whole run
    setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False; time.sleep(0.3)
    scope.io.target_pwr=True; time.sleep(0.3)
    print(f'[.] state_probe: phases {",".join(PHASES)}; FPMODE {FPMODE}; OPTW {OPTW}; FETCH {FETCH}; B0TEST {B0TEST}; stub {len(stub)} B',flush=True)
    print(f'[.] first land: REPEAT 11, ext {J.EXT_MIN}..{J.EXT_MAX}, at most {J.MAXSHOTS} shots, VCAP@0.6V anchor',flush=True)
    print('[.] what this run does to the chip: downgrade shots (each non-landing shot leaves the chip at RDP2), pin resets,'
          ' SRAM writes, feed-held blips; no flash or option-byte write'+(' unless the OPTW=2 step is reached last.' if OPTW==2 else '.'),flush=True)
    try:
        if FPMODE=='land':
            if J.swd_try() is not None:
                try: lvl=J.rdp_of()
                except Exception: lvl=None
                raise SystemExit(f'[!] SWD attaches after a clean feed-cut power cycle (RDP byte 0x{(lvl or 0):02x}) - not starting from RDP2, abort')
            try: shot,ext,rdp=land(11,J.EXT_MIN,J.EXT_MAX,J.MAXSHOTS,'first')
            except LandMissed as e:
                print(f'[=] NO LAND in the first downgrade: {e}. Nothing else was tried.',flush=True); return
        else:
            if not R.swd_attach(): raise SystemExit('[!] SWD does not attach as the chip is (FPMODE=attach)')
            print('[.] FPMODE=attach: no glitch fired; reading the chip as it is.',flush=True)
        if 'fp' in PHASES:
            try:
                fingerprint_swd('A'); boot_path('A')
                if OPTW>=1: option_unlock_test('A')
            except Exception as e: print(f'[!] phase fp: {type(e).__name__}: {e}',flush=True)
        if 'bl' in PHASES:
            try:
                if not R.swd_attach(): raise RuntimeError('SWD will not attach for phase bl')
                boot1_check()
                if not R.swd_attach(): raise RuntimeError('SWD will not attach after the BOOT1 check')
                ok,brr=stub_start(stub,'S')
                if ok:
                    line=R.info_line(ser)
                    if line.startswith(b'INFO'): print('  '+line.decode(errors='replace').strip(),flush=True)
                    alive=True
                    for name,addr in (('main flash',0x08000000),('system memory',0x1FFF0000),('UID',0x1FFF7A10)):
                        state,val,alive=cpu_read(addr,name)
                        if not alive: print('  [!] stub lost - later reads skipped',flush=True); break
                    else:
                        if FETCH: fetch_test()
                if B0TEST: flashboot_test()
            except Exception as e: print(f'[!] phase bl: {type(e).__name__}: {e}',flush=True)
        if 'persist' in PHASES:
            try: persistence(stub)
            except Exception as e: print(f'[!] phase persist: {type(e).__name__}: {e}',flush=True)
        if 'sweep' in PHASES:
            try: sweep(stub)
            except SystemExit as e: print(f'[!] phase sweep: {e}',flush=True)
            except Exception as e: print(f'[!] phase sweep: {type(e).__name__}: {e}',flush=True)
        if OPTW==2:
            try: option_program_same(stub)
            except Exception as e: print(f'[!] OPTW=2 step: {type(e).__name__}: {e}',flush=True)
        print('[=] DONE. Everything above is a measurement; what it means is not decided by this script.',flush=True)
    finally:
        try:    # leave: BOOT0 high, BOOT1 high, feed CUT, target off, crowbar disarmed
            J.boot0(high=True); J.boot1(high=True); J.feed(cut=True); scope.io.target_pwr=False
            scope.io.glitch_lp=False; scope.io.glitch_hp=False
        except Exception as e: print(f'[!] cleanup: {type(e).__name__} {e}',flush=True)
        try: ser.close()
        except Exception: pass
        try: scope.dis()
        except Exception: pass

if __name__=='__main__':
    main()
