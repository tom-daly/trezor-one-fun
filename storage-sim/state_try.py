#!/usr/bin/env python
"""state_try.py - catch downgrade lands and MEASURE, on this chip, what each landed state is. It names no cause.

WHY (2026-12-01 11:49): a land came up with FLASH_OPTCR = 0x0AAA5545, RDP byte 0x55. Every land before it
(2026-11-30 and the same morning) read 0x0FFFFFED, RDP byte 0xFF. PM0059: RDP 0xA5 is level 0, 0xCC is level 2,
ANY OTHER VALUE is level 1. So the 0x55 land is at level 1 as far as the flash controller's option register
says. Whether it differs from the 0xFF land in what a reader can do has never been measured. This measures it.

PER SHOT: power cycle (feed CUT, BOOT0 high), one glitch, 0x7F on the UART, then an SWD poll. SWD attaching at
all is a land (it never attaches at RDP2 - the control at the start checks that on this boot).

ON A LAND - the first WANT lands of each kind (kind = RDP byte of the option register: FF, 55, CC, other):
  1. over SWD, before anything is loaded: OPTCR read twice, FLASH_SR / FLASH_CR / FLASH_ACR, the boot-space
     remap register, RCC_CR, the core state; one read per region (SRAM, address 0, main flash, storage area,
     system memory, UID); BOOT1 (PB2) at the chip.
  2. the ST bootloader handshake on that boot (0x7F -> 0x79). If it answers: read-only commands, then STOP.
  3. the SRAM stub: the chip clock from the baud it measures; reads by the CPU from SRAM of the flash vector
     table, the storage area, the system memory and the UID; a CRC-checked 64-byte block of flash where the
     single reads work; a jump into the system memory (instruction fetch).
Lands beyond WANT of their kind are counted only (one line), so the ratio of kinds is measured too.

WHAT IT NEVER DOES: drive BOOT0 low; write flash or the option bytes (no unlock keys either); drive the Pico's
BOOT1 line high - the adapter's BOOT1 jumper is on GND, and a high on that line would fight it. It writes SRAM,
clock enables and debug registers only, and it resets the chip by the NRST pin.

Env: EXT_MIN(20150) EXT_MAX(20300) STEP(1) REPEAT(11) MAXSHOTS(3000) WANT(2 lands of each kind) FULLMAX(6)
Run (from storage-sim):
  ./livewrap.sh glitch-results/<date>_state_try.log /home/tdaly/.cwvenv/bin/python -u state_try.py
Stop: `kill -INT <pid>` - the cleanup runs (BOOT0 high, feed CUT, target off, crowbar off). Same end state normally.
"""
import os, time, struct, signal, chipwhisperer as cw
import fpb_jg_dump as J
import romstub_run as R
import state_probe as P          # cpu_read / fetch_test / stub_start / probe: helpers that were simulated on 11-30; its main() is not called
import bl_entry_test as B        # bl_sync / bl_report: the bootloader's read-only commands
R.LA=0
try: signal.signal(signal.SIGINT,signal.default_int_handler)   # a background launch inherits 'ignore' for SIGINT; restore it
except Exception: pass
NRST=J.NRST
EXT_MIN=int(os.environ.get('EXT_MIN','20150')); EXT_MAX=int(os.environ.get('EXT_MAX','20300'))
STEP=int(os.environ.get('STEP','1')); MAXSHOTS=int(os.environ.get('MAXSHOTS','3000'))
WANT=int(os.environ.get('WANT','2')); FULLMAX=int(os.environ.get('FULLMAX','6'))
FLASH=0x40023C00; ACR,SR,CR,OPTCR=(FLASH+o for o in (0x00,0x0C,0x10,0x14))
RCC_CR,RCC_AHB1ENR,RCC_APB2ENR=0x40023800,0x40023830,0x40023844
SYSCFG_MEMRMP=0x40013800; GPIOB_IDR=0x40020410
DHCSR,IDCODE=0xE000EDF0,0xE0042000
PROBES=[('SRAM 0x20000000',0x20000000),('address 0 (boot space)',0x00000000),
        ('main flash 0x08000000',0x08000000),('storage area 0x08008000',0x08008000),
        ('system memory 0x1FFF0000',0x1FFF0000),('UID 0x1FFF7A10',0x1FFF7A10)]
CPU_READS=(('flash vector table, initial SP',0x08000000),('flash vector table, reset vector',0x08000004),
           ('storage area',0x08008000),('system memory',0x1FFF0000),('UID',0x1FFF7A10))
scope=None; ser_g=None

def h(v): return 'unreadable' if v is None else f'0x{v:08x}'
def rd(a): return R.rd(a)
def wr(a,v): return R.wr(a,v)
def kind(rdp): return 'unreadable' if rdp is None else {0xFF:'FF',0x55:'55',0xCC:'CC'}.get(rdp,'other')
def text(v,err): return f'REFUSED ({err})' if err else h(v)+('   <- all ones' if v==0xFFFFFFFF else '   <- all zero' if v==0 else '')

GPIOA_IDR,GPIOB_PUPDR=0x40020010,0x4002040C
def clocks_on():
    """GPIOA, GPIOB and SYSCFG clocks, so the GPIO input registers and SYSCFG_MEMRMP read back (a gated peripheral reads as 0)."""
    wr(RCC_AHB1ENR,(rd(RCC_AHB1ENR) or 0)|0x00000003); wr(RCC_APB2ENR,(rd(RCC_APB2ENR) or 0)|0x00004000); time.sleep(0.01)
def pb2_level():
    """PB2 as found; a second call inside full_test adds what the chip's own pulls do to it (see pb2_with_pulls)."""
    v=rd(GPIOB_IDR)
    return 'unreadable' if v is None else 'LOW' if v>>2&1==0 else 'HIGH'
def pb2_with_pulls():
    """(PB2 as found, GPIOB_IDR, {pull: level}). PB2 under the chip's own pull-down, then pull-up, 20 ms each; the
    pull setting is put back. LOW under the pull-down = the pin was floating; still HIGH = it is held high from outside."""
    v=rd(GPIOB_IDR); lvl=lambda w: 'unreadable' if w is None else 'LOW' if w>>2&1==0 else 'HIGH'
    found=lvl(v); pulls={}; pup=rd(GPIOB_PUPDR)
    if pup is not None:
        for name,pull in (('pull-down',2),('pull-up',1)):
            wr(GPIOB_PUPDR,(pup&~(3<<4))|(pull<<4)); time.sleep(0.02); pulls[name]=lvl(rd(GPIOB_IDR))
        wr(GPIOB_PUPDR,pup)
    return found,v,pulls

def release():
    if J._dev is not None:
        try: J.swd_release()
        except Exception: pass

def full_test(tag,rdp,ext,shot):
    """Everything that is measured on one land. SWD attached when called; released here."""
    ser=ser_g; out={'rdp':rdp,'ext':ext,'shot':shot,'bl':False}
    print(f'==== FULL TEST [{tag}] land on shot {shot}, ext {ext} ({ext/100:.2f} us) ====',flush=True)
    try:
        o1,o2=rd(OPTCR),rd(OPTCR); sr,cr,acr=rd(SR),rd(CR),rd(ACR)
        rcc,idc,dh=rd(RCC_CR),rd(IDCODE),rd(DHCSR)
        ae,a2=rd(RCC_AHB1ENR),rd(RCC_APB2ENR); clocks_on(); mm=rd(SYSCFG_MEMRMP); b1,idr,pulls=pb2_with_pulls(); gpa=rd(GPIOA_IDR)
        print(f'  FLASH_OPTCR read twice: {h(o1)}  then  {h(o2)}    (PM0059 reset value 0x0FFFAAED)',flush=True)
        print(f'  FLASH_SR {h(sr)}   FLASH_CR {h(cr)}   FLASH_ACR {h(acr)}    (reset: 0x00000000, 0x80000000, 0x00000000)',flush=True)
        mode={0:'main flash',1:'system memory',2:'SRAM',3:'SRAM'}
        print(f'  SYSCFG_MEMRMP {h(mm)}   MEM_MODE = {mm&3 if mm is not None else "?"} -> {mode.get(mm&3,"?") if mm is not None else "?"} at address 0'
              f'    (RM0033 7.2.1: after reset these bits take the value selected by the BOOT pins)',flush=True)
        print(f'  RCC_CR {h(rcc)}  HSICAL=0x{(rcc or 0)>>8&0xFF:02x};  DBGMCU_IDCODE {h(idc)};  {R.core_state(dh) if dh is not None else "DHCSR unreadable"}',flush=True)
        print(f'  (GPIOB and SYSCFG clocks switched on by this script for the reads: RCC_AHB1ENR {h(ae)} -> {h(rd(RCC_AHB1ENR))}, RCC_APB2ENR {h(a2)} -> {h(rd(RCC_APB2ENR))})',flush=True)
        print(f'  BOOT1 (PB2) AT THE CHIP: {b1}   (GPIOB_IDR {h(idr)}; under the chip pull-down: {pulls.get("pull-down","?")}, under its pull-up: {pulls.get("pull-up","?")})',flush=True)
        if gpa is not None: print(f'  (check of the read method: GPIOA_IDR {h(gpa)} - PA13 SWDIO has an internal pull-up, PA14 SWCLK an internal pull-down after reset)',flush=True)
        out.update(o1=o1,o2=o2,sr=sr,cr=cr,mm=mm,b1=b1)
        print('  -- one SWD read per region --',flush=True)
        reads={}
        for name,addr in PROBES:
            v,err=P.probe(addr); reads[name]=(v,err)
            print(f'  {name:28s} 0x{addr:08x}: {text(v,err)}',flush=True)
        if J._dev is None: P.reattach()
        out['reads']=reads
        ok,rx,n=B.bl_sync(ser)
        print(f'  ST bootloader on this boot, 0x7F -> 0x79: {"ANSWERED  rx "+rx.hex() if ok else "no"}',flush=True)
        if ok:
            out['bl']=True; B.bl_report(ser); release(); return out
        if J._dev is None and not R.swd_attach():
            print('  [!] SWD will not attach for the stub step',flush=True); return out
        stub=open(R.STUB,'rb').read()
        up,brr=P.stub_start(stub,tag)
        if not up:
            out['stub']='silent'; print('  [.] the stub did not answer: no CPU-side measurement on this land',flush=True); release(); return out
        out['clock']=f'{brr*115200/1e6:.2f} MHz (brr {brr})'
        vals={}
        for name,addr in CPU_READS:
            state,val,alive=P.cpu_read(addr,name)
            vals[name]=(state,val)
            if not alive: print('  [!] the stub did not come back - later reads skipped',flush=True); break
        out['cpu']={k:(v[0] if v[0]=='OK' else 'FAULT') for k,v in vals.items()}
        if J._dev is not None: release()
        if vals.get('flash vector table, initial SP',(None,))[0]=='OK' and vals.get('flash vector table, reset vector',(None,))[0]=='OK':
            for name,addr in (('flash vector table',0x08000000),('storage area',0x08008000)):
                try:
                    d=R.read_block(ser,addr,64)
                    print(f'  CPU from SRAM, CRC-checked 64 bytes at {name} 0x{addr:08x}:',flush=True)
                    for i in range(0,len(d),16): print(f'      0x{addr+i:08x}: '+' '.join(f'{b:02x}' for b in d[i:i+16]),flush=True)
                    out['block']=out.get('block',[])+[f'{name} OK']
                except Exception as e:
                    print(f'  CPU from SRAM, 64 bytes at {name} 0x{addr:08x}: NO BLOCK - {type(e).__name__}: {str(e)[:200]}',flush=True)
                    out['block']=out.get('block',[])+[f'{name} FAILED']
                    if not R.stub_wait(scope,ser): print('  [!] the stub did not come back after the block read',flush=True); break
        try: P.fetch_test()
        except Exception as e: print(f'  [!] fetch test: {type(e).__name__}: {e}',flush=True)
    except Exception as e:
        print(f'  [!] full test stopped: {type(e).__name__}: {e}',flush=True)
    finally: release()
    return out

def summary_line(tag,o):
    g=lambda key: ('REFUSED' if o.get('reads',{}).get(key,(None,True))[1] else h(o['reads'][key][0])) if 'reads' in o else '?'
    cpu=o.get('cpu',{})
    return (f'STATE [{tag}] shot {o["shot"]} ext {o["ext"]}: OPTCR {h(o.get("o1"))} / {h(o.get("o2"))}  RDP byte 0x{o["rdp"] or 0:02x};'
            f' BOOT1 at the chip {o.get("b1")}; MEMRMP {h(o.get("mm"))}; clock {o.get("clock","-")};'
            f' bootloader 0x79 {"YES" if o.get("bl") else "no"} | SWD: flash {g("main flash 0x08000000")}, storage {g("storage area 0x08008000")}, system memory {g("system memory 0x1FFF0000")}, UID {g("UID 0x1FFF7A10")}'
            f' | CPU from SRAM: flash SP {cpu.get("flash vector table, initial SP","-")}, reset vector {cpu.get("flash vector table, reset vector","-")},'
            f' storage {cpu.get("storage area","-")}, system memory {cpu.get("system memory","-")}, UID {cpu.get("UID","-")}'
            +(f' | blocks: {", ".join(o["block"])}' if o.get('block') else '')+(f' | stub {o["stub"]}' if o.get('stub') else ''))

def main():
    global scope,ser_g
    _orig_boot1=J.boot1
    _orig_boot1(high=False)                                  # the Pico's line low, as the jumper is
    J.boot1=lambda high: print(f'[.] BOOT1 line: a request to drive it {"HIGH" if high else "low"} was not followed - it stays LOW (the jumper on GND governs pin 28)',flush=True)
    ser=J.ser_open(); ser.timeout=0.02; ser.write_timeout=0.5; ser_g=ser
    scope=cw.scope(); scope.clock.clkgen_freq=100e6          # clkgen FIRST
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
    P.scope=scope; P.ser_global=ser
    exts=list(range(EXT_MIN,EXT_MAX+1,STEP))
    print(f'[.] state_try: glitch width 40 / offset -45 / REPEAT {J.REPEAT}, ext {EXT_MIN}..{EXT_MAX} step {STEP} ({len(exts)} values), at most {MAXSHOTS} shots;'
          f' the first {WANT} lands of each kind (option-register RDP byte) get the full test, at most {FULLMAX} full tests.',flush=True)
    print('[.] never done by this script: BOOT0 low, a flash or option-byte write, the Pico BOOT1 line driven high.',flush=True)
    try:
        ok,rx,n=B.bl_sync(ser)
        print(f'[.] CONTROL, clean power cycle, no glitch, BOOT0 high: bootloader 0x79 = {"YES" if ok else "no"}  (rx {rx.hex() or "--"})',flush=True)
        if ok: B.bl_report(ser)
        if J.swd_try() is not None:
            raise SystemExit('[!] SWD attaches after a clean feed-cut power cycle - not starting from RDP2, abort')
        J.sig_anchor('vcap')
        nmiss=lands=nfull=0; done={}; allands=[]; results=[]
        for shot in range(1,MAXSHOTS+1):
            ext=exts[(shot-1)%len(exts)]
            setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False; time.sleep(J.OFF_MS/1000.)
            J.sig_arm(); g.ext_offset=ext; scope.arm(); scope.io.target_pwr=True
            try:
                if scope.capture(): nmiss+=1            # capture(): True = it timed out, i.e. no trigger
            except Exception: nmiss+=1
            time.sleep(0.03)
            ok,rx,n=B.bl_sync(ser,tries=1,wait=0.06)
            if ok:
                print(f'[***] THE BOOTLOADER ANSWERS: 0x7F -> 0x79 on shot {shot}, ext {ext} ({ext/100:.2f} us), no SWD involved  rx {rx.hex()} [***]',flush=True)
                B.bl_report(ser)
                if J.swd_try() is not None:
                    clocks_on(); print(f'  over SWD (not halted): OPTCR = {h(rd(OPTCR))};  PB2 = BOOT1 at the chip: {pb2_level()}',flush=True); release()
                else: print('  SWD does not attach while the bootloader runs.',flush=True)
                break
            if J.swd_try() is None:
                if shot%50==0: print(f'    ...{shot} shots, last ext {ext}  trigger missed {nmiss}/{shot}  lands {lands}  UART answers 0',flush=True)
                continue
            lands+=1
            o1,o2=rd(OPTCR),rd(OPTCR); rdp=None if o1 is None else (o1>>8)&0xFF
            clocks_on(); b1=pb2_level()
            k=kind(rdp)
            allands.append((shot,ext,k,b1))
            print(f'[+] LAND #{lands}: shot {shot}, ext {ext} ({ext/100:.2f} us), trigger missed {nmiss}/{shot}, OPTCR {h(o1)} / {h(o2)}'
                  f' (RDP byte 0x{rdp or 0:02x}, kind {k});  UART: no 0x79 on that boot;  PB2 = BOOT1 AT THE CHIP: {b1}',flush=True)
            if done.get(k,0)>=WANT or nfull>=FULLMAX:
                print(f'    (kind {k}: {done.get(k,0)} already tested; counted only)',flush=True); release(); continue
            done[k]=done.get(k,0)+1; nfull+=1
            try:
                out=full_test(f'kind {k} #{done[k]}',rdp,ext,shot)
                results.append((f'kind {k} #{done[k]}',out)); print('  '+summary_line(f'kind {k} #{done[k]}',out),flush=True)
            except SystemExit as e:
                print(f'  [!] full test: {e}',flush=True); release()
            print(f'[=] kinds tested so far: '+', '.join(f'{a} x{b}' for a,b in sorted(done.items()))+f'  ({nfull}/{FULLMAX} full tests)',flush=True)
            if all(done.get(c,0)>=WANT for c in ('FF','55')) or nfull>=FULLMAX:
                print('[=] stopping: both known kinds tested as often as wanted, or the full-test budget is used.',flush=True); break
        else: print(f'[=] end of shots: no more lands. Trigger missed {nmiss}/{MAXSHOTS}.',flush=True)
        print(f'[=] DONE: lands {lands} in {shot} shots; by kind: '+', '.join(f'{a}: {sum(1 for l in allands if l[2]==a)}' for a in sorted(set(l[2] for l in allands)))
              +';  BOOT1 at the chip on lands: '+', '.join(f'{a}: {sum(1 for l in allands if l[3]==a)}' for a in sorted(set(l[3] for l in allands))),flush=True)
        print('[=] every land (shot, ext, kind, BOOT1 at the chip): '+str(allands),flush=True)
        for t,o in results: print('  '+summary_line(t,o),flush=True)
    finally:
        try:    # leave: BOOT0 high, the Pico BOOT1 line low, feed CUT, target off, crowbar disarmed
            J.boot0(high=True); _orig_boot1(high=False); J.feed(cut=True); scope.io.target_pwr=False
            scope.io.glitch_lp=False; scope.io.glitch_hp=False
        except Exception as e: print(f'[!] cleanup: {type(e).__name__} {e}',flush=True)
        try: ser.close()
        except Exception: pass
        try: scope.dis()
        except Exception: pass

if __name__=='__main__':
    try: main()
    except KeyboardInterrupt: print('[=] stopped by hand (SIGINT); the cleanup in finally has run.',flush=True)
