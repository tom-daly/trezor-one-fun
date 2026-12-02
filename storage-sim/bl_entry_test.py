#!/usr/bin/env python
"""bl_entry_test.py - the published stage 1 ("does the stock bootloader answer after a glitched boot?")
on this chip.  (The question of 2026-12-01: "we get SWD but not UART - why?")

WHAT THE PUBLISHED WORK SAYS (all three in docs/archive/):
  Kraken      "by glitching at approximately 170us into BootROM execution it is possible to re-enable JTAG and
              SWD ... a voltage glitch at approximately 180us into BootROM execution will re-enable the integrated
              BootROM bootloader with the same behavior as the Bootloader at RDP Level 1".
              The bootloader row needs BOOT0 high AND BOOT1 low AT THE CHIP.
  mkesenheimer the bootloader-access glitch "is positioned 10us later" than the SWD glitch; success is judged
              ONLY by the bootloader answering (init_bootloader: 0x7F -> 0x79). Read-only commands then.
  VoidStar    (ChipWhisperer, VCAP crowbar like ours) trigger on the RESET line, glitch 194-197.5 us later,
              width 40, offset -45, REPEAT 20; they lost days to triggering before the reset line had risen.
  => two things a bootloader land needs that a SWD land does not: BOOT1 low at the chip, and a glitch instant
     about 10 us later than the SWD one. Neither was ever tried on this chip before this script.

WHAT THIS SCRIPT DOES PER SHOT (BOOT0 = Pico HIGH for the whole run; BOOT1 = whatever is at pin 28):
  1. power cycle (feed CUT) and fire one glitch (width 40, offset -45, REPEAT 11 unless set), ext counted
     from ANCHOR = 'vcap' (Siglent CH1, core rail rising through 0.6 V: the frame of our +201 us land) or
     'nrst' (Siglent CH2, reset line rising through LVL volts);
  2. UART FIRST, nothing else touched: 0x7F, listen; stop at 0x79;
  3. only if the UART stayed silent: SWD poll. SWD attaching at all counts as a land (it never attaches at
     RDP2 - the control at the start checks that on this boot). On a land: read PB2 = BOOT1 AT THE CHIP and
     the option register.
       PB2 HIGH -> the chip was asked to boot from SRAM, not from the bootloader (a LOW is not reaching pin 28).
       PB2 LOW  -> BOOT1 was low, yet no 0x79 on that boot: release SWD, ONE pin reset (BOOT0 high), listen again.
  If the bootloader answers: Get, Get ID, Get Version & Read Protection status, then Read Memory of 4 bytes
  at 0x08000000 WITHOUT any glitch (the manual's Level 1 answers NACK). Then SWD (no halt): OPTCR, PB2.
  No glitch is ever combined with a bootloader command here.

NOTE ON THE BOOT1-LOW ROW: on every earlier land the chip took the SRAM row (BOOT1 read HIGH), so the
firmware never ran in a downgraded state. With BOOT1 low, a land that does NOT end in the bootloader may
fall through to a firmware boot. On this test chip that could cost its storage; on the real device this row
has to be proven on the test chip first (the Trezor firmware wipes its storage when it finds the
protection lowered).

Env: EXT_MIN(20100) EXT_MAX(20400) STEP(1) REPEAT(11) MAXSHOTS(1500) ANCHOR(vcap|nrst) LVL(1.5, volts, nrst only)
     LANDS(3: stop after that many silent lands on which BOOT1 reads HIGH at the chip; lands with BOOT1 LOW
           never stop the sweep)
  our +201/202 us land with BOOT1 low:  ./livewrap.sh <log> <python> -u bl_entry_test.py   (20100..20400, 301 values)
  from the reset line, as published:    ANCHOR=nrst LVL=1.5 EXT_MIN=0 EXT_MAX=45000 STEP=10 MAXSHOTS=4500 ...
Run (from storage-sim):
  ./livewrap.sh glitch-results/<date>_bl_entry.log /home/tdaly/.cwvenv/bin/python -u bl_entry_test.py
End state: BOOT0 high, feed CUT, target off.
"""
import os, time, struct, signal, chipwhisperer as cw
import fpb_jg_dump as J
import romstub_run as R
R.LA=0
try: signal.signal(signal.SIGINT,signal.default_int_handler)   # a background launch inherits 'ignore' for SIGINT; restore it so the cleanup runs
except Exception: pass
NRST=J.NRST
OPTCR=J.OPTCR; RCC_AHB1ENR=J.RCC_AHB1ENR; GPIOB_IDR=J.GPIOB_IDR
MAXSHOTS=int(os.environ.get('MAXSHOTS','1500')); LANDS=int(os.environ.get('LANDS','3'))
EXT_MIN=int(os.environ.get('EXT_MIN','20100')); EXT_MAX=int(os.environ.get('EXT_MAX','20400'))   # lands measured: 20100-20219 (11-30), 20231-20270 (12-01)
STEP=int(os.environ.get('STEP','1'))
ANCHOR=os.environ.get('ANCHOR','vcap').lower(); LVL=float(os.environ.get('LVL','1.5'))

def h(v): return 'unreadable' if v is None else f'0x{v:08x}'
def rd(a): return R.rd(a)
def wr(a,v): return R.wr(a,v)

def set_anchor():
    """The Siglent edge that starts the CW's ext_offset count (TRIG OUT -> tio3). Level set AND read back:
    the bare TRLV silently no-ops on this firmware (cost a bench session 2026-11-29)."""
    if ANCHOR=='vcap': J.sig_anchor('vcap'); return
    if ANCHOR!='nrst': raise SystemExit(f'[!] ANCHOR={ANCHOR}: use vcap or nrst')
    s=J._sigdev()
    s.write('C2:TRA ON'); s.write('C2:VDIV 1V'); s.write('C2:CPL D1M'); s.write('C2:OFST -1.65V')
    s.write('C2:TRSL POS'); s.write('TRSE EDGE,SR,C2,HT,OFF'); s.write(f'C2:TRLV {LVL}V'); time.sleep(0.2)
    try: got=float(s.ask('C2:TRLV?').strip().split()[-1].rstrip('V'))
    except Exception: got=None
    if got is None or abs(got-LVL)>0.05: raise SystemExit(f'[!] Siglent C2:TRLV set {LVL}V but read back {got} -> trigger level wrong, abort')
    print(f'[.] Siglent anchor = nRST (C2) rising @ {got} V ({s.ask("TRSE?").strip()}) - every ext below is counted from the reset line crossing that level',flush=True)

# ---- the ST bootloader on USART1 (AN3155: 8 data bits, even parity, 1 stop) ---------------------------------
def bl_sync(ser,tries=3,wait=0.15):
    """0x7F until the bootloader answers 0x79. Returns (answered, bytes received, tries)."""
    rx=b''
    for i in range(tries):
        ser.timeout=0.01; ser.reset_input_buffer(); ser.write(b'\x7f'); ser.flush()
        t0=time.monotonic()
        while time.monotonic()-t0<wait:
            rx+=ser.read(64)
            if 0x79 in rx: return True,rx,i+1
            time.sleep(0.005)
    return False,rx,tries
def bl_xfer(ser,out,n,wait=0.4):
    """Send `out`, then read up to n bytes for `wait` seconds."""
    ser.timeout=0.02; ser.write(out); ser.flush()
    buf=b''; t0=time.monotonic()
    while len(buf)<n and time.monotonic()-t0<wait: buf+=ser.read(n-len(buf))
    return buf
def bl_report(ser):
    """Read-only bootloader commands. Every reply is printed as received."""
    try:
        g=bl_xfer(ser,b'\x00\xff',32,wait=0.6)                          # Get: ACK, N, version, N+1 command bytes, ACK
        if len(g)>=5 and g[:1]==b'\x79' and len(g)>=5+g[1]: print(f'  Get                -> version 0x{g[2]:02x}, commands {g[3:4+g[1]].hex()}',flush=True)
        else: print(f'  Get                -> {g.hex() or "--"}',flush=True)
        g=bl_xfer(ser,b'\x02\xfd',8)                                    # Get ID: ACK, N (=1), 2 bytes (MSB first), ACK
        if len(g)>=5 and g[:1]==b'\x79': print(f'  Get ID             -> 0x{g[2]:02x}{g[3]:02x}',flush=True)
        else: print(f'  Get ID             -> {g.hex() or "--"}',flush=True)
        g=bl_xfer(ser,b'\x01\xfe',8)                                    # Get Version & Read Protection status: ACK, version, RDP, N (=0), ACK
        if len(g)>=5 and g[:1]==b'\x79': print(f'  Version/RDP status -> version 0x{g[1]:02x}, RDP byte as the bootloader sees it: 0x{g[2]:02x}'
              +('  (0xA5 = protection not active)' if g[2]==0xA5 else '  (any other value = protection active)'),flush=True)
        else: print(f'  Version/RDP status -> {g.hex() or "--"}',flush=True)
        r=bl_read(ser,0x08000000,4)
        print(f'  Read Memory 0x08000000, 4 bytes, NO glitch -> {r}',flush=True)
    except Exception as e: print(f'  [!] bootloader commands: {type(e).__name__}: {e}',flush=True)
def bl_read(ser,addr,n):
    a=struct.pack('>I',addr)
    r=bl_xfer(ser,b'\x11\xee',2,wait=0.1)                              # Read Memory
    if r[:1]==b'\x1f': return 'NACK to the Read Memory command'
    if r[:1]!=b'\x79': return f'unexpected reply to Read Memory: {r.hex() or "none"}'
    r=bl_xfer(ser,a+bytes([a[0]^a[1]^a[2]^a[3]]),2,wait=0.1)      # AN3155: the four address bytes, then their XOR
    if r[:1]==b'\x1f': return f'NACK to the address {addr:#010x}'
    if r[:1]!=b'\x79': return f'unexpected reply to the address: {r.hex() or "none"}'
    r=bl_xfer(ser,bytes([n-1,0xFF^(n-1)]),2,wait=0.1)              # number of bytes to read, minus one; then its complement
    if r[:1]==b'\x1f': return 'NACK to the byte count'
    d=bl_xfer(ser,b'',n,wait=1.0)
    return f'ACK, {len(d)} byte(s): {d.hex()}'

# ---- the chip -------------------------------------------------------------------------------------------
GPIOB_PUPDR=0x4002040C
def boot1_at_chip():
    """PB2 = BOOT1 as the chip sees it: as found, then with the chip's own pull-down on it, then with its own
    pull-up (each for 20 ms; the pull setting is put back). A pin that reads LOW under the pull-down was floating;
    one that still reads HIGH is held high from outside. GPIOB clock on first, or IDR reads 0."""
    wr(RCC_AHB1ENR,(rd(RCC_AHB1ENR) or 0)|0x00000002); time.sleep(0.01)      # GPIOB clock, or IDR reads 0
    v=rd(GPIOB_IDR); lvl=lambda w: 'unreadable' if w is None else 'LOW' if w>>2&1==0 else 'HIGH'
    found=lvl(v); pulls={}
    pup=rd(GPIOB_PUPDR)
    if pup is not None:
        for name,pull in (('pull-down',2),('pull-up',1)):
            wr(GPIOB_PUPDR,(pup&~(3<<4))|(pull<<4)); time.sleep(0.02); pulls[name]=lvl(rd(GPIOB_IDR))
        wr(GPIOB_PUPDR,pup)
    return found, v, pulls
def swd_land():
    """(swd_open, RDP byte). SWD attaching at all is the land: on this chip it never attaches at RDP2.
    The RDP byte is reported, not judged: 0xCC with SWD open would be the published kind of land (the
    BootROM's check fooled, the option register itself intact); 0xFF is what our +201 us glitch gives."""
    if J.swd_try() is None: return False,None
    try: r=J.rdp_of()
    except Exception: r=None
    return True, r
def kind(rdpb):
    if rdpb is None: return ''
    return '  <- the option register still holds 0xCC (RDP2): a different state from the +201 us one' if rdpb==0xCC else ''

def main():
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
    J.feed(cut=True); J.boot0(high=True); J.boot1(high=False)      # BOOT0 = 1 for the whole run; the Pico's BOOT1 line LOW
    setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False; time.sleep(0.3)
    scope.io.target_pwr=True; time.sleep(0.3)
    exts=list(range(EXT_MIN,EXT_MAX+1,STEP))
    print(f'[.] bl_entry_test: BOOT0 high, glitch width 40 / offset -45 / REPEAT {J.REPEAT}, ext {EXT_MIN}..{EXT_MAX} step {STEP}'
          f' ({len(exts)} values, {exts[0]/100:.2f}..{exts[-1]/100:.2f} us), at most {MAXSHOTS} shots;'
          f' the bootloader is asked 0x7F after every shot, before anything else',flush=True)
    print('[.] no glitch is ever combined with a bootloader command; the commands sent are Get, Get ID, Get Version & RDP status and Read Memory only.',flush=True)
    try:
        # control: a clean power cycle at RDP2 with BOOT0 high. PM0059: at Level 2 booting from system memory is not allowed.
        ok,rx,n=bl_sync(ser)
        print(f'[.] CONTROL, clean power cycle, no glitch, BOOT0 high: bootloader 0x79 = {"YES" if ok else "no"}  (rx {rx.hex() or "--"})',flush=True)
        if ok: bl_report(ser)
        if J.swd_try() is not None:
            raise SystemExit('[!] SWD attaches after a clean feed-cut power cycle - not starting from RDP2, abort')
        set_anchor(); g.repeat=J.REPEAT
        nmiss=lands=hi=lo=0; log=[]                                 # nmiss = shots on which the trigger did not arrive
        for shot in range(1,MAXSHOTS+1):
            ext=exts[(shot-1)%len(exts)]
            setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False; time.sleep(J.OFF_MS/1000.)
            J.sig_arm(); g.ext_offset=ext; scope.arm(); scope.io.target_pwr=True
            try:
                if scope.capture(): nmiss+=1        # capture(): True = it timed out, i.e. no trigger (ChipWhisperer 6.0.0 docstring)
            except Exception: nmiss+=1
            time.sleep(0.03)
            ok,rx,n=bl_sync(ser,tries=2,wait=0.12)
            if ok:
                print(f'[***] THE BOOTLOADER ANSWERS: 0x7F -> 0x79 on shot {shot}, ext {ext} ({ext/100:.2f} us), trigger missed {nmiss}/{shot}  rx {rx.hex()} [***]',flush=True)
                bl_report(ser)
                if J.swd_try() is not None:
                    b1,v,pulls=boot1_at_chip()
                    print(f'  over SWD (not halted): OPTCR = {h(rd(OPTCR))} (RDP byte 0x{(rd(OPTCR)>>8)&0xFF:02x});  PB2 = BOOT1 at the chip: {b1}  {pulls}',flush=True)
                    J.swd_release()
                else: print('  SWD does not attach while the bootloader runs.',flush=True)
                break
            landed,rdpb=swd_land()
            if not landed:
                if shot%50==0: print(f'    ...{shot} shots, last ext {ext}  trigger missed {nmiss}/{shot}  SWD lands {lands}  UART answers 0',flush=True)
                continue
            lands+=1
            b1,v,pulls=boot1_at_chip()
            o=rd(OPTCR)
            print(f'[+] SWD LAND #{lands}: shot {shot}, ext {ext} ({ext/100:.2f} us), trigger missed {nmiss}/{shot}, OPTCR = {h(o)}'
                  f' (RDP byte 0x{rdpb or 0:02x}){kind(rdpb)};  UART: no 0x79 on that boot;  PB2 = BOOT1 AT THE CHIP: {b1}'
                  f' (GPIOB_IDR {h(v)}; under the chip pull-down: {pulls.get("pull-down","?")}, under its pull-up: {pulls.get("pull-up","?")})',flush=True)
            J.swd_release(); log.append((ext,rdpb,b1,pulls.get('pull-down')))
            if b1=='HIGH':
                hi+=1
                print('    -> BOOT1 reads HIGH at the chip: by RM0033 p.58 that is the SRAM-boot row, not the bootloader row.'
                      ' A LOW is not reaching pin 28.',flush=True)
                if hi>=LANDS:
                    print(f'[=] stopping: {hi} lands, BOOT1 HIGH at the chip every time - the bootloader row was never entered.',flush=True); break
            elif b1=='LOW':
                lo+=1
                setattr(scope.io,NRST,'high_z'); setattr(scope.io,NRST,'gpio_low'); time.sleep(0.05); setattr(scope.io,NRST,'high_z')
                ok2,rx2,n2=bl_sync(ser)
                print(f'    -> BOOT1 reads LOW at the chip, and the landing boot gave no 0x79. After ONE pin reset (BOOT0 high, no glitch):'
                      f' bootloader 0x79 = {"YES" if ok2 else "no"}  (rx {rx2.hex() or "--"})',flush=True)
                if ok2:
                    print(f'[***] THE BOOTLOADER ANSWERS AFTER THE PIN RESET (land was ext {ext}) [***]',flush=True); bl_report(ser); break
        else: print(f'[=] end of the sweep: no bootloader answer in {MAXSHOTS} shots (trigger missed {nmiss}/{MAXSHOTS}).',flush=True)
        print(f'[=] DONE: SWD lands {lands} (BOOT1 HIGH at the chip on {hi}, LOW on {lo}); lands by ext (ext, RDP byte, BOOT1): {log}',flush=True)
    finally:
        try:    # leave: BOOT0 high, feed CUT, target off, crowbar disarmed
            J.boot0(high=True); J.feed(cut=True); scope.io.target_pwr=False
            scope.io.glitch_lp=False; scope.io.glitch_hp=False
        except Exception as e: print(f'[!] cleanup: {type(e).__name__} {e}',flush=True)
        try: ser.close()
        except Exception: pass
        try: scope.dis()
        except Exception: pass

if __name__=='__main__':
    try: main()
    except KeyboardInterrupt: print('[=] stopped by hand (SIGINT); the cleanup in finally has run.',flush=True)
