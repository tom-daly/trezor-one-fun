#!/usr/bin/env python
"""romstub_run.py - WAY 2, step 1: run the ROM stub on the downgraded chip and read the ROM out over UART.

One landed downgrade, then several boots from SRAM inside it (no blip, no second glitch, BOOT1 not driven):
  1. feed CUT, BOOT0 high (Pico): downgrade on the VCAP@0.6V Siglent anchor until SWD opens with
     RDP = 0xFF (fpb_jg_dump.land_rdp1); read PB2 (BOOT1) at the chip; one pin reset with the debugger
     detached and a fresh attach, as bootmode_probe.py did before the payload ever booted here (T2).
  2. CONTROL [A1]: load the joegrand payload, release the debugger, pin reset, send 0x55. Its autobaud
     waits for that byte - it does NOT greet unprompted (run 4 of 2026-11-30 tested it without 0x55 and
     wrongly called it a failure). Expect "Executing payload: stage 1!". Then disarm the FPB it has armed.
  3. STUB [B]: write bin/romstub.bin to 0x20000000 (with the core halted), zero its progress block,
     release, pin reset. The stub sends its banner at a FIXED rate first (right only if the chip clock is
     16 MHz; the FTDI never decoded it in run 6), then waits for a 0x55, measures the host's baud with
     SysTick the way the payload does, and sends the banner again at that rate, with "brr 0x.." in it.
     The host sends 0x55 every 200 ms from 300 ms on and looks for "brr 0x".
  4. whenever a boot stays silent: re-attach SWD WITH RETRIES, read the stub's progress markers (twice:
     a moving heartbeat = alive), its measured baud, FPB, boot alias, PB2, clock and UART registers,
     changed stub bytes, then halt the core for PC / SP / LR / xPSR and name the PC; then try the ST
     bootloader handshake.
  5. with the stub running: 'I' -> register line; the stub reads back its own first 16 B; 16 B of the ROM;
     then CMD_READCRC blocks of the system memory -> dumps/rom_stub_<base>.bin (git-ignored).
     Optional REGS=0x..,0x.. ('X') and JUMPS=0x..,0x.. ('J' + bootloader handshake).
  6. CONTROL AGAIN [A2]: the payload must still greet.
LOGIC ANALYZER (LA=1): during every boot of A1 and B the analyzer (sigrok, fx2lafw) records the two UART
lines - D0 = host TX, D1 = chip TX - and the host sends one 0x55 right before NRST goes low as a time
marker. [la-..] lines then state what was really on the chip's TX line: when each burst started relative
to NRST release, its bit width and baud, and its text decoded at that width. That is ground truth; the
FTDI's own decoding was garbled in run 6 while the stub provably ran.
The stub only reads. It writes no flash and no option bytes. The joegrand payload only greets.

Env: EXT_MIN(20050) EXT_MAX(20200) MAXSHOTS(2500) AB(1) ABA(1) ROMBASE(0x1FFF0000) ROMLEN(0x7800)
     BLOCK(0x100) REGS JUMPS WATCH_S(1.5) GRAND(0: 1 = after A2, one BOOT0-low pin reset with the FPB armed)
     LA(1: logic analyzer on during every boot) LA_SR(4000000) LA_S(1.8)
Run (from storage-sim, ~5-8 min; Ctrl-C is safe - cleanup runs; livewrap.sh tees the log and feeds the
live window):
  EXT_MIN=20050 EXT_MAX=20200 ./livewrap.sh glitch-results/<date>_romstub_runN.log \\
      /home/tdaly/.cwvenv/bin/python -u romstub_run.py
"""
import os, time, struct, zlib, subprocess, chipwhisperer as cw
import numpy as np
import fpb_jg_dump as J
NRST=J.NRST
ROMBASE=int(os.environ.get('ROMBASE','0x1FFF0000'),16); ROMLEN=int(os.environ.get('ROMLEN','0x7800'),16)
BLOCK=int(os.environ.get('BLOCK','0x100'),16)
AB=int(os.environ.get('AB','1')); ABA=int(os.environ.get('ABA','1')); WATCH=float(os.environ.get('WATCH_S','1.5'))
REGS=[int(x,16) for x in os.environ.get('REGS','').split(',') if x.strip()]
JUMPS=[int(x,16) for x in os.environ.get('JUMPS','').split(',') if x.strip()]
GRAND=int(os.environ.get('GRAND','0'))                 # 1 = after A2, one BOOT0-low pin reset with the FPB armed (opt-in)
STUB=os.path.join(J.HERE,'bin','romstub.bin'); DUMPS=os.path.join(J.HERE,'dumps')
LINEF=os.path.join(J.HERE,'bin','romstub.lines')
BANNER=b'ROMDUMP stub ready'; MEASURED=b'brr 0x'; GREET=b'stage 1'; POKE=b'\x55'
RUNTAG=time.strftime('%H%M%S')                  # logic-analyzer files keep their run: nothing is overwritten
MARK=0x20002000; MARKWORDS=26
SYST_CSR=0xE000E010; SYST_RVR=0xE000E014; SYST_CVR=0xE000E018
DHCSR=0xE000EDF0; DEMCR=0xE000EDFC; VTOR=0xE000ED08; DCRSR=0xE000EDF4; DCRDR=0xE000EDF8
FP_CTRL=0xE0002000; FP_REMAP=0xE0002004; FP_COMP0=0xE0002008
RCC_CR=0x40023800; RCC_CFGR=0x40023808; RCC_APB2ENR=0x40023844; SYSCFG_MEMRMP=0x40013800
GPIOA_MODER=0x40020000; GPIOA_PUPDR=0x4002000C; GPIOA_AFRH=0x40020024
USART1_SR=0x40011000; USART1_BRR=0x40011008; USART1_CR1=0x4001100C
STAGES={1:'reset entry reached',2:'memory cleared, vector table set',3:'clock on HSI',4:'peripheral clocks about to be enabled',
        5:'UART initialised',6:'fixed-rate banner sent',7:"waiting for the host's 0x55 (autobaud)",8:'baud measured, banner sent at it',
        9:'command received'}
# ---- logic analyzer: ground truth on the two UART lines (the FTDI's decoding of the stub was garbled in run 6) ----
LA=int(os.environ.get('LA','1')); LA_SR=int(os.environ.get('LA_SR','4000000')); LA_S=float(os.environ.get('LA_S','1.8'))
LA_DIR=os.path.join(J.HERE,'glitch-results','la')
OPS={1:'INFO line',2:"'X' word read",3:'CMD_READCRC block read',4:"'J' jump"}
CFSR_BITS=[(0,'memory-management fault: instruction access violation'),(1,'memory-management fault: data access violation'),
 (3,'memory-management fault: stacking error'),(7,'MMAR valid'),
 (8,'BUS FAULT: instruction bus error - a fetch was refused'),(9,'BUS FAULT: precise data bus error - a read/write was refused'),
 (10,'BUS FAULT: imprecise data bus error'),(12,'bus fault: stacking error'),(15,'BFAR valid'),
 (16,'usage fault: undefined instruction'),(17,'usage fault: invalid state'),(18,'usage fault: invalid PC load'),
 (19,'usage fault: no coprocessor'),(24,'usage fault: unaligned access'),(25,'usage fault: divide by zero')]
HFSR_BITS=[(1,'hard fault: vector table read failed'),(30,'hard fault: forced - escalated from another fault')]

def h(v): return 'unreadable' if v is None else f'0x{v:08x}'
def rd(a):
    try: return J._dev.get_mem32(a)
    except Exception: return None
def wr(a,v):
    try: J._dev.set_mem32(a,v); return True
    except Exception: return False
def swd_attach():
    """Attach with retries (ST-Link resets included). False if the debug port stays closed."""
    try: J.swd_open(12); return True
    except SystemExit: return False
def core_state(dh): return f'DHCSR={h(dh)} (S_HALT={(dh>>17)&1}, S_SLEEP={(dh>>18)&1}, S_LOCKUP={(dh>>19)&1})'

# ---- what a PC means ------------------------------------------------------------------------------------------
def load_lines():
    out={}
    try:
        for ln in open(LINEF):
            p=ln.rstrip('\n').split('\t')
            if len(p)>=3 and p[1]!='??':
                try: out[int(p[0],16)]=(p[1],os.path.basename(p[2]))
                except ValueError: pass
    except Exception: pass
    return out
LINES=load_lines()
STUBLEN=os.path.getsize(STUB) if os.path.exists(STUB) else 0
def where(pc):
    if pc is None: return '?'
    if pc&0xFFFFFFFE==0xFFFFFFFE: return f'{h(pc)} - an ALL-ONES address: the core was sent to 0xFFFFFFFF'
    a=pc&~1
    if 0x1FFF0000<=pc<0x1FFF8000: return f'SYSTEM MEMORY {h(pc)} - the ST BootROM / bootloader'
    if 0x08000000<=pc<0x08100000: return f'MAIN FLASH {h(pc)} - the device firmware'
    if 0x20000000<=pc<0x20020000:
        if a in LINES: return f'SRAM {h(pc)} = {LINES[a][0]} at {LINES[a][1]} (inside the stub)'
        if J.SRAM+0x300<=a<J.SRAM+STUBLEN: return f'SRAM {h(pc)} - inside the stub image, not at an instruction start'
        return f'SRAM {h(pc)} (the joegrand payload occupies 0x20000300-0x200007f7)'
    if pc>=0xE0000000: return f'{h(pc)} - core system space'
    if pc>=0x40000000: return f'{h(pc)} - a peripheral address'
    return f'{h(pc)} - unmapped'

def marker_text(m):
    if m[0] is None: return 'stub progress block (0x20002000) unreadable'
    if (m[0]&0xFFFFFF00)!=0x53545500:
        return (f'stub entry NOT reached: the progress word is still 0 (the host zeroed it before this boot)'
                if m[0]==0 else f'progress word is {h(m[0])}, not a stub stage - the stub never wrote it')
    st=m[0]&0xFF
    t=f'stub progress: stage {st} = {STAGES.get(st,"?")}; boots that reached the entry: {m[1]}; heartbeat {m[2]}'
    if len(m)>25 and m[24]:
        t+=f'; baud measured from the host: BRR={m[24]} ({m[25]} HCLK ticks per 8 host bits -> chip clock ≈ {m[25]*115200/8/1e6:.2f} MHz)'
    if m[21] is not None and (m[21]&0xFFFF0000)==0x4f500000:
        t+=f'; last operation started: {OPS.get(m[21]&0xFFFF,"?")} at {h(m[22])} length {h(m[23])}'
    if m[3]==1:
        t+=('\n    [diag] FAULT RECORD: exception=%s (3 hard, 4 memory-management, 5 bus, 6 usage) pc=%s lr=%s psr=%s r0=%s r1=%s r2=%s r3=%s r12=%s'
            % ((m[4],)+tuple(h(m[i]) for i in (5,6,7,8,9,10,11,12))))
        t+='\n    [diag]               cfsr=%s hfsr=%s mmfar=%s bfar=%s optcr=%s rcc_cfgr=%s rcc_cr=%s vtor=%s' % tuple(h(m[i]) for i in range(13,21))
        if m[13] is not None:
            names=[n for b,n in CFSR_BITS if m[13]>>b&1]; hn=[n for b,n in HFSR_BITS if (m[14] or 0)>>b&1]
            if names or hn: t+='\n    [diag]               decoded: '+'; '.join(names+hn)
        if m[13] is not None and m[13]>>15&1 and m[16] is not None:
            region=('the SYSTEM MEMORY (bootloader)' if 0x1FFF0000<=m[16]<0x1FFF7800 else 'the OTP area' if 0x1FFF7800<=m[16]<0x1FFF7A00
                    else 'the UID area' if 0x1FFF7A00<=m[16]<0x1FFF7B00 else 'main flash' if 0x08000000<=m[16]<0x08100000 else 'SRAM' if 0x20000000<=m[16]<0x20020000 else 'a peripheral' if m[16]>=0x40000000 else 'this address')
            t+=f'\n    [diag]               -> the refused access was to {region} at {h(m[16])}'
    return t
def uart_state(cr1,brr,a2):
    if cr1 is None: return 'USART1 unreadable'
    if cr1==0x340C and brr==0x8B: return '=> USART1 is set up 115200 8E1: a program that ran here initialised it'
    if cr1==0 and brr==0 and (a2 or 0)&0x10: return '=> USART1 clock on, USART1 itself untouched: that is the joegrand payload parked in autobaud(), waiting for 0x55'
    if cr1==0 and brr==0: return '=> USART1 never touched'
    return '=> USART1 in another state'

# ---- logic analyzer -------------------------------------------------------------------------------------------
def la_start(tag):
    """Start a capture of the two UART lines (D0 = host TX, D1 = chip TX); returns once samples are flowing.
    Passive inputs: nothing on the rig is driven. The capture lasts LA_S seconds; la_report() reads it."""
    os.makedirs(LA_DIR,exist_ok=True)
    csvp=os.path.join(LA_DIR,f'la_{RUNTAG}_{tag}.csv')
    f=open(csvp,'w')
    cmd=['sigrok-cli','--driver','fx2lafw','--config',f'samplerate={LA_SR}','--channels','D0,D1','--time',str(int(LA_S*1000)),'-O','csv']
    p=subprocess.Popen(cmd,stdout=f,stderr=subprocess.DEVNULL)
    t0=time.monotonic(); flowing=False
    while time.monotonic()-t0<2.0:
        if os.path.getsize(csvp)>0: flowing=True; break
        time.sleep(0.02)
    if not flowing: print(f'    [la-{tag}] NO samples flowing 2 s after starting the logic analyzer - this capture may be missing',flush=True)
    return p,f,csvp
def la_finish(p,f):
    try: p.wait(timeout=LA_S+10)
    except Exception:
        try: p.kill()
        except Exception: pass
    try: f.close()
    except Exception: pass
def la_edges(csvp):
    """Per channel: (sample index of each level change, level after it; index 0 is the first sample).
    The CSV has one 4-byte line per sample, 'd,d'. Raises if the layout is not that."""
    raw=open(csvp,'rb').read(); j=0
    while j<len(raw):
        k=raw.find(b'\n',j)
        if raw[j:j+1].isdigit(): break
        if k<0: raise ValueError('no data lines in the capture')
        j=k+1
    width=raw.find(b'\n',j)-j+1
    if width!=4 or raw[j+1:j+2]!=b',': raise ValueError(f'unexpected CSV line layout ({width} bytes per line)')
    n=(len(raw)-j)//4
    a=np.frombuffer(raw[j:j+n*4],dtype=np.uint8).reshape(n,4)
    out=[]
    for col in (0,2):
        ch=(a[:,col]!=48).astype(np.int8)
        idx=np.concatenate(([0],np.flatnonzero(np.diff(ch)!=0)+1))
        out.append((idx,ch[idx]))
    return out,n
def uart_decode(idx,val,bit):
    """8E1 decode from an edge list at a given bit width (samples): [(start sample, byte, parity ok, stop level)].
    Only a real 1->0 change is a start; the level the capture begins with is not an edge."""
    out=[]; cur=0
    def level(s):
        k=int(np.searchsorted(idx,s,side='right'))-1
        return int(val[k]) if k>=0 else int(val[0])
    for k in np.flatnonzero(val[1:]==0)+1:
        s=int(idx[k])
        if s<cur or level(s+bit*0.5)!=0: continue          # inside the previous frame, or not a start bit
        bits=[level(s+bit*(1.5+b)) for b in range(8)]
        par=level(s+bit*9.5); stop=level(s+bit*10.5)
        out.append((s,sum(b<<i for i,b in enumerate(bits)),(sum(bits)+par)%2==0,stop)); cur=s+int(bit*10.6)
    return out
def la_bit(idx,lo,hi):
    """Bit width in samples from the edges between lo and hi: the width that makes the most gaps whole
    multiples of it, the LARGEST such width on a tie, so a glitch narrower than a bit cannot win (the
    payload's greetings begin with a 0xFF artefact). Gaps longer than 12 widths are idle time and do not
    count. A width needs the support of at least 10 gaps and of half of the non-idle gaps, so the one
    big pause before a burst cannot define it. Returns (width, fit quality 0..1) or (None, 0)."""
    g=np.diff(idx); sel=(idx[:-1]>=lo)&(idx[1:]<=hi)&(g>0); g=g[sel].astype(float)
    if len(g)<6: return None,0.0
    cand=[]
    for gj in np.unique(g):                         # a bit is some whole fraction (1/1..1/12) of some gap
        for n in range(1,13):
            T=float(gj)/n; gg=g[(g>=0.5*T)&(g<=12*T)]       # a gap far below the width is a glitch, far above it idle
            if len(gg)<6: continue
            r=gg/T; ok=np.abs(r-np.round(r))<0.1
            if ok.sum()<max(10,0.5*len(gg)): continue
            cand.append((float(ok.mean()),T))
    if not cand: return None,0.0
    top=max(c for c,_ in cand)
    # the width, not a fraction of it: every width is also "fitted" by its halves, thirds... A short idle pause
    # inside a burst costs the true width a point or two, so take the LARGEST width that is nearly as good.
    good=[(sc,T) for sc,T in cand if sc>=max(0.9,top-0.05)]
    score,T=max(good,key=lambda x:x[1])
    gg=g[(g<=12*T)&(g>=0.5*T)]; r=gg/T; n=np.round(r); ok=(np.abs(r-n)<0.1)&(n>=1)
    return (float((gg[ok]*n[ok]).sum()/(n[ok]*n[ok]).sum()) if ok.any() else T), score
def la_report(tag,csvp,times):
    """What was really on the two lines. Origin: NRST release, located on the analyzer timeline through the
    marker byte the host sent just before pulling NRST low (host-timed, so +-2 ms). The 115200 decode of
    the chip line is this script's own model of a receiver - NOT what the FTDI reported (in run 6 no
    simple model reproduced the FTDI's bytes)."""
    try:
        edges,n=la_edges(csvp); (i0,v0),(i1,v1)=edges; sr=float(LA_SR)
        host=uart_decode(i0,v0,sr/115200.0)
        chip115=uart_decode(i1,v1,sr/115200.0)
        sm=host[0][0] if host else 0
        off=(times['r1']-times['m'])*1000.0 if (times.get('m') and host) else None
        rel=lambda s: ((s-sm)/sr*1000.0-off) if off is not None else None
        ms=lambda x: 'n/a' if x is None else f'{x:+.2f} ms'
        print(f'    [la-{tag}] {n/sr:.2f} s captured at {LA_SR/1e6:g} MS/s; host TX (D0): '
              +(' '.join(f'{b:02x}@{ms(rel(s))}' for s,b,_,_ in host[:14]) if host else 'nothing decoded at 115200')
              +'  (times are after NRST release)',flush=True)
        if off is None: print(f'    [la-{tag}] no time marker was found on D0: times below count from the first edge on D1',flush=True)
        early=lambda fr: any(x==0x55 and rel(s) is not None and rel(s)<0 for s,x,_,_ in fr)     # before NRST release = the marker
        if off is not None and early(chip115) and not early(host):
            print(f'    [la-{tag}] WARNING: the 0x55 marker is on D1, not on D0 - the two lines look swapped; read the lines below the other way round',flush=True)
        if len(i1)<2:
            print(f'    [la-{tag}] chip TX (D1): NO level change in the capture (level {int(v1[0])})',flush=True); return
        print(f'    [la-{tag}] chip TX (D1): level {int(v1[0])} at the start, {len(i1)-1} level changes, first at {ms(rel(int(i1[1])))}, '
              f'last at {ms(rel(int(i1[-1])))}',flush=True)
        cuts=[0]+[int(k) for k in np.flatnonzero(np.diff(i1)>int(0.004*sr))+1]+[len(i1)]       # bursts: gaps > 4 ms
        nb=0
        for bi in range(len(cuts)-1):
            a,b=cuts[bi],cuts[bi+1]
            if b-a<6: continue                                   # a few edges = crosstalk, not a transmission
            nb+=1
            T,fit=la_bit(i1,int(i1[a]),int(i1[b-1]))
            dec=uart_decode(i1[a:b],v1[a:b],T) if T else []
            at115=uart_decode(i1[a:b],v1[a:b],sr/115200.0)
            txt=''.join(chr(x) if 32<=x<127 else '.' for _,x,_,_ in dec)
            span=(int(i1[b-1])-int(i1[a]))/sr*1000
            print(f'      burst {nb}: {ms(rel(int(i1[a])))} .. {ms(rel(int(i1[b-1])))} ({span:.2f} ms), {b-a} edges'
                  +(f', bit {T/sr*1e6:.2f} us -> {sr/T:.0f} baud (fit {fit:.2f})' if T else ', no bit width found'),flush=True)
            print(f'        decoded at that bit width ({len(dec)} frames): '+' '.join(f'{x:02x}' for _,x,_,_ in dec[:48]),flush=True)
            print(f'        as text: {txt!r}',flush=True)
            print(f'        at 115200 by this script\'s model ({len(at115)} frames): '+' '.join(f'{x:02x}' for _,x,_,_ in at115[:48]),flush=True)
        if not nb: print('    [la-{tag}] chip TX (D1): no burst with 6 or more edges - the chip transmitted nothing decodable in this window'.format(tag=tag),flush=True)
    except Exception as e: print(f'    [la-{tag}] analysis failed: {type(e).__name__}: {e}',flush=True)

# ---- boots and captures ---------------------------------------------------------------------------------------
def pin_reset(scope):
    setattr(scope.io,NRST,'high_z'); setattr(scope.io,NRST,'gpio_low'); time.sleep(0.05); setattr(scope.io,NRST,'high_z')

def reset_capture(scope,ser,want,poke=None,seconds=WATCH,mark=False):
    """Hold NRST low 50 ms, release, record everything the UART delivers. Times are ms from the start of
    NRST-low, so 0-50 ms = while the chip was held in reset. poke: a byte sent every 200 ms from 300 ms on.
    mark: send one 0x55 on the host line right before NRST goes low - a time marker for the logic analyzer.
    Returns data, arrivals, hit, pokes, and the host-clock times (m = marker sent, r0 = NRST low, r1 = released)."""
    tm=None
    if mark:
        ser.write(POKE); ser.flush(); tm=time.monotonic()
    setattr(scope.io,NRST,'high_z'); setattr(scope.io,NRST,'gpio_low')
    t0=time.monotonic(); data=b''; arr=[]; hit=None; released=False; nextpoke=0.3; npoke=0; tr1=None
    while True:
        now=time.monotonic()-t0
        if not released:
            if now>=0.05:
                setattr(scope.io,NRST,'high_z'); released=True; tr1=time.monotonic(); ser.timeout=0.02
            else: ser.timeout=max(0.001,min(0.02,0.05-now))       # land exactly on the 50 ms mark
        c=ser.read(64)
        if c:
            arr.append((int((time.monotonic()-t0)*1000),len(c))); data+=c
            if want and hit is None and want in data: hit=int((time.monotonic()-t0)*1000)
        if hit is not None and time.monotonic()-t0>=hit/1000.+0.2: break     # let the line finish
        if poke and hit is None and now>=nextpoke:
            ser.write(poke); ser.flush(); npoke+=1; nextpoke+=0.2
        if now>=seconds: break
    return data,arr,hit,npoke,{'m':tm,'r0':t0,'r1':tr1}

def show_capture(tag,data,arr,hit,npoke,want_name,release_ms=50):
    print(f'    [{tag}] {want_name}: '+(f'{hit} ms after NRST-low = {hit-release_ms:.0f} ms after its release (NRST was low {release_ms:.0f} ms)' if hit is not None else 'never')
          +f'. UART delivered {len(data)} bytes'+(f'; 0x55 sent {npoke} times' if npoke else ''),flush=True)
    if data:
        print(f'    [{tag}] arrivals (ms:len): '+' '.join(f'{t}:{n}' for t,n in arr[:16])+(' ...' if len(arr)>16 else ''),flush=True)
        head=data[:120]
        print(f'    [{tag}] bytes: {head!r}'+(' ...' if len(data)>120 else ''),flush=True)
        during=sum(n for t,n in arr if t<=release_ms)
        print(f'    [{tag}] of those: while NRST was low {during} bytes, after its release {len(data)-during} bytes',flush=True)
    return hit is not None

def halt_core():
    """Halt the core so that nothing executes while its own code is being overwritten. True once S_HALT is set.
    (Run 5, 2026-11-30: the stub was written over the RUNNING joegrand payload; the derailed core
    scribbled on the fresh image and the readback did not match.) The core stays halted: the pin reset
    that follows every load starts it again."""
    try:
        wr(DEMCR,0); wr(DHCSR,0xA05F0003)                       # C_DEBUGEN | C_HALT, no vector catch
        for _ in range(100):
            dh=rd(DHCSR)
            if dh is not None and dh&0x00020000: return True
            time.sleep(0.005)
    except Exception: pass
    return False

def load_image(img,name):
    """Write an image to 0x20000000 with the core halted, read it back, rewrite what did not take (up to
    three passes) and abort - saying where - if it still does not match."""
    img=img.ljust((len(img)+3)//4*4,b'\0')
    if not halt_core(): print(f'    [load] {name}: the core did not halt - writing anyway',flush=True)
    words=[struct.unpack('<I',img[i:i+4])[0] for i in range(0,len(img),4)]
    bad=[]
    for attempt in (1,2,3):
        todo=range(len(words)) if attempt==1 or not bad else bad
        for i in todo: J._dev.set_mem32(J.SRAM+4*i,words[i])
        rb=[J._dev.get_mem32(J.SRAM+4*i) for i in range(len(words))]
        bad=[i for i in range(len(words)) if rb[i]!=words[i]]
        if not bad: break
        print(f'    [load] {name}: pass {attempt}: {len(bad)} of {len(words)} words read back wrong; first at '
              f'0x{J.SRAM+4*bad[0]:08x} (want {words[bad[0]]:08x}, read {rb[bad[0]]:08x})',flush=True)
        time.sleep(0.05)
    if bad:
        r=bad[0]; last=r; ranges=[]
        for i in bad[1:]:
            if i!=last+1: ranges.append((r,last)); r=i
            last=i
        ranges.append((r,last))
        print('    [load] wrong words at: '+' '.join(f'0x{J.SRAM+4*a:08x}..0x{J.SRAM+4*b:08x} ({b-a+1})' for a,b in ranges[:8])
              +(f' ... {len(ranges)} ranges' if len(ranges)>8 else ''),flush=True)
        raise SystemExit(f'[!] {name}: readback mismatch over SWD after {attempt} passes - abort')
    print(f'[+] {name} written to 0x{J.SRAM:08x} and read back ({len(img)} B; SP {words[0]:08x}, '
          f'reset vector {words[1]:08x}; core halted for the write)',flush=True)
    return img
def image_check(image):
    try:
        got=b''.join(struct.pack('<I',J._dev.get_mem32(J.SRAM+i)) for i in range(0,len(image),4))
        d=[i for i in range(len(image)) if got[i]!=image[i]]
        if not d: print(f'    [diag] image intact in SRAM ({len(image)} B, exactly as written)',flush=True); return
        ranges=[]; s=p=d[0]
        for i in d[1:]:
            if i!=p+1: ranges.append((s,p)); s=i
            p=i
        ranges.append((s,p))
        print(f'    [diag] {len(d)} of {len(image)} image bytes CHANGED in SRAM during the boot:',flush=True)
        for a,b in ranges[:10]: print(f'           0x{J.SRAM+a:08x}..0x{J.SRAM+b:08x} ({b-a+1} B)  now: {got[a:min(b+1,a+16)].hex()}',flush=True)
    except Exception as e: print(f'    [diag] image check failed: {type(e).__name__}: {e}',flush=True)

def core_regs():
    """Halt the core, read PC/SP/LR/xPSR/MSP/PSP/CFBP, resume. Returns (halted, registers)."""
    regs={}
    if J._dev is None: return False,regs
    try:
        wr(DEMCR,0); wr(DHCSR,0xA05F0003)                       # C_DEBUGEN | C_HALT, no vector catch
        halted=False
        for _ in range(100):
            if rd(DHCSR) is not None and rd(DHCSR)&0x00020000: halted=True; break
            time.sleep(0.005)
        if halted:
            for name,n in (('PC',15),('SP',13),('LR',14),('xPSR',16),('MSP',17),('PSP',18),('CFBP',20)):
                J._dev.set_mem32(DCRSR,n); time.sleep(0.003)     # read core register n into DCRDR
                for _ in range(100):
                    if rd(DHCSR) is not None and rd(DHCSR)&(1<<16): break
                    time.sleep(0.002)
                regs[name]=rd(DCRDR)
        return halted,regs
    finally:
        wr(DHCSR,0xA05F0000)                                    # resume; debug stays enabled, as the other scripts leave it

def boot_diag(tag,image,kind):
    """SWD attached after a boot that stayed silent. Nothing is disturbed until the last step (the halt for
    PC/SP/LR). Address 0 is read late: a blocked read can leave the port in a sticky-error state."""
    try:
        cr,cf,ae,a2=rd(RCC_CR),rd(RCC_CFGR),rd(J.RCC_AHB1ENR),rd(RCC_APB2ENR)
        print(f'    [diag] clocks as found: RCC_CR={h(cr)} RCC_CFGR={h(cf)} RCC_AHB1ENR={h(ae)} RCC_APB2ENR={h(a2)}',flush=True)
        dh=rd(DHCSR)
        if dh is not None: print(f'    [diag] core: {core_state(dh)}',flush=True)
        if kind=='stub':
            m=[rd(MARK+4*i) for i in range(MARKWORDS)]; time.sleep(0.05); beat2=rd(MARK+8)
            print(f'    [diag] {marker_text(m)}',flush=True)
            if m[0] is not None and (m[0]&0xFFFFFF00)==0x53545500:
                print('    [diag] heartbeat '+('MOVING - the stub is alive and executing right now' if beat2 is not None and beat2!=m[2]
                      else f'still (now {h(beat2)}) - the stub is not in its command loop'),flush=True)
        print(f'    [diag] FP_CTRL={h(rd(FP_CTRL))} FP_REMAP={h(rd(FP_REMAP))} FP_COMP0={h(rd(FP_COMP0))}  VTOR={h(rd(VTOR))}',flush=True)
        wr(J.RCC_AHB1ENR,(ae or 0)|0x00000007); wr(RCC_APB2ENR,(a2 or 0)|0x00004010); time.sleep(0.01)   # GPIOA..C, SYSCFG, USART1 clocks on
        idr=rd(J.GPIOB_IDR)
        print(f'    [diag] PB2 = BOOT1 at the chip: '+('?' if idr is None else ('HIGH' if idr>>2&1 else 'LOW'))+f'   (GPIOB_IDR={h(idr)})',flush=True)
        ga,gp,gaf=rd(GPIOA_MODER),rd(GPIOA_PUPDR),rd(GPIOA_AFRH); c1,br,sr=rd(USART1_CR1),rd(USART1_BRR),rd(USART1_SR)
        print(f'    [diag] GPIOA_MODER={h(ga)} PUPDR={h(gp)} AFRH={h(gaf)}  USART1 CR1={h(c1)} BRR={h(br)} SR={h(sr)}',flush=True)
        print(f'    [diag] {uart_state(c1,br,a2)}',flush=True)
        a0,a1=rd(0x00000000),rd(0x00000004)
        print(f'    [diag] boot alias: SYSCFG_MEMRMP={h(rd(SYSCFG_MEMRMP))}; address 0 reads {h(a0)} / {h(a1)}'
              +(f'; the image in SRAM starts {struct.unpack("<I",image[:4])[0]:08x} / {struct.unpack("<I",image[4:8])[0]:08x}'
                +(' -> address 0 ALIASES SRAM (the BootROM remapped it: an SRAM boot)'
                  if (a0,a1)==struct.unpack('<II',image[:8]) else ' -> address 0 does NOT alias the image in SRAM')
                if image else ''),flush=True)
        if image: image_check(image)
        halted,regs=core_regs()
        if halted:
            pc=regs.get('PC'); x=regs.get('xPSR'); c=regs.get('CFBP')
            print(f'    [diag] CORE HALTED AND READ: PC={h(pc)} SP={h(regs.get("SP"))} LR={h(regs.get("LR"))} xPSR={h(x)} '
                  f'MSP={h(regs.get("MSP"))} PSP={h(regs.get("PSP"))} CFBP={h(c)}',flush=True)
            print(f'    [diag] => the core is executing at: {where(pc)}',flush=True)
            if x is not None: print(f'    [diag]    xPSR: ISR number {x&0x1FF} (0 = thread mode), Thumb bit {x>>24&1}, I(flag/PRIMASK) {x>>31&1}',flush=True)
            if c is not None: print(f'    [diag]    CFBP (ARMv7-M layout): PRIMASK={c>>24&1} BASEPRI={c>>16&255} FAULTMASK={c>>8&1} CONTROL={c&3}',flush=True)
        else: print('    [diag] the core would not halt - no PC. (In lockup or sleeping? see S_ bits above.)',flush=True)
    except Exception as e: print(f'    [diag] failed: {type(e).__name__}: {e}',flush=True)
    finally: J.swd_release()

def fpb_disarm():
    print(f'    [fpb] before: CTRL={h(rd(FP_CTRL))} REMAP={h(rd(FP_REMAP))} COMP0={h(rd(FP_COMP0))}',flush=True)
    wr(FP_CTRL,0x00000002); wr(FP_REMAP,0); wr(FP_COMP0,0)
    print(f'    [fpb] disarmed: CTRL={h(rd(FP_CTRL))} REMAP={h(rd(FP_REMAP))} COMP0={h(rd(FP_COMP0))} '
          '(a left-armed comparator would catch the vector fetch of a later boot)',flush=True)

# ---- the stub over UART ---------------------------------------------------------------------------------------
def drain(ser,t=0.05):
    old=ser.timeout; ser.timeout=t
    try: return ser.read(4096)
    finally: ser.timeout=old
def read_block(ser,addr,n,timeout=1.0,tries=3):
    """CMD_READCRC through the stub. The 8-byte echo is located in the stream, so a banner printed just
    before the answer is harmless. Raises with the tail of what did arrive (a CRASH line shows up there)."""
    pat=struct.pack('<II',addr,n); buf=b''
    for attempt in range(1,tries+1):
        ser.timeout=0.05; ser.reset_input_buffer(); time.sleep(0.005)
        ser.write(b'\x04'+struct.pack('<II',addr,n)); ser.flush()
        buf=b''; t0=time.monotonic()
        while True:
            buf+=ser.read(256)
            i=buf.find(pat)
            if i>=0 and len(buf)-i>=12+n:
                data=buf[i+8:i+8+n]; crc=struct.unpack('<I',buf[i+8+n:i+12+n])[0]
                if zlib.crc32(data)!=crc: raise AssertionError(f'crc mismatch for 0x{addr:08x}+0x{n:x}')
                return data
            if time.monotonic()-t0>timeout: break
    raise TimeoutError(f'no CRC reply for 0x{addr:08x}+0x{n:x} after {attempt} tries; got {len(buf)} B; tail: {buf[-220:]!r}')
def info_line(ser):
    ser.timeout=0.05; ser.reset_input_buffer(); time.sleep(0.005); ser.write(b'I'); ser.flush()
    buf=b''; t0=time.monotonic(); i=-1
    while time.monotonic()-t0<1.5:
        buf+=ser.read(256); i=buf.find(b'INFO')
        if i>=0 and b'\n' in buf[i:]: return buf[i:buf.index(b'\n',i)+1]
    return b''
def xreg(ser,addr):
    ser.timeout=0.03; ser.reset_input_buffer(); time.sleep(0.005); ser.write(b'X'+struct.pack('>I',addr)); ser.flush()
    time.sleep(0.03); buf=drain(ser,0.02); time.sleep(0.01); buf+=drain(ser,0.02)
    return struct.unpack('>I',buf[-4:])[0] if len(buf)>=4 else None

# ---- the ST bootloader ----------------------------------------------------------------------------------------
def bl_sync(scope,ser):
    """Is the chip in the ST system bootloader? Pin reset now (BOOT0 is high), then 0x7F -> 0x79: every 60 ms
    for the first 1.5 s (the bootloader may listen for a limited time right after reset), then every 400 ms
    up to 4 s. Returns (answered, tries, ms after the reset, bytes received)."""
    if scope is not None: pin_reset(scope)
    time.sleep(0.02)
    r=b''; t0=time.monotonic(); nxt=0.0; n=0
    while True:
        now=time.monotonic()-t0
        if now>=nxt:
            if now>4.0: return False,n,int(now*1000),r
            ser.timeout=0.03; ser.reset_input_buffer(); ser.write(b'\x7f'); ser.flush(); n+=1
            nxt=now+(0.06 if now<1.5 else 0.4)
        r+=ser.read(64)
        if 0x79 in r: return True,n,int(now*1000),r
def bl_report(scope,ser,why):
    ok,n,ms,r=bl_sync(scope,ser)
    if ok:
        print(f'[***] THE CHIP IS IN THE ST SYSTEM BOOTLOADER: 0x7F answered with 0x79 (try {n}, {ms} ms into the handshake; rx {r.hex()}) - {why} ***',flush=True)
        ser.reset_input_buffer(); ser.write(b'\x00\xff'); ser.flush(); time.sleep(0.1)
        g=drain(ser,0.1)
        if g[:1]==b'\x79' and len(g)>=3:
            print(f'[***] Get -> bootloader version 0x{g[2]:02x}, commands {g[3:3+g[1]].hex()} (Read Memory 0x11 offered: {0x11 in g[3:3+g[1]]})',flush=True)
        else: print(f'[***] Get -> {g.hex() or "--"}',flush=True)
        return True
    print(f'[.] bootloader handshake: no 0x79 in {n} tries over {ms} ms ({why})',flush=True)
    return False

# ---- the phases -----------------------------------------------------------------------------------------------
def payload_uart(tag):
    """With SWD attached while the joegrand payload runs after its greeting: the BRR its autobaud measured.
    It is HCLK ticks per host bit, so it is the chip's clock in MHz x 1e6 / 115200 - whatever the clock is."""
    b=rd(USART1_BRR); c=rd(USART1_CR1)
    print(f'    [{tag}] the payload UART as its autobaud left it: CR1={h(c)} BRR={h(b)}'
          +(f' = {b} HCLK ticks per host bit -> chip clock ≈ {b*115200/1e6:.2f} MHz' if b else '')
          +f'   SysTick CSR={h(rd(SYST_CSR))} RVR={h(rd(SYST_RVR))}',flush=True)

def control(scope,ser,tag):
    """The joegrand payload must greet after 0x55. SWD is attached; it is released here."""
    load_image(open(J.PAYLOAD,'rb').read(),f'[{tag}] control payload')
    J.boot1(high=True); J.swd_release()
    la=la_start(tag) if LA else None                   # AFTER the 1.3 s release: the capture is only LA_S long
    data,arr,hit,npoke,t=reset_capture(scope,ser,GREET,poke=POKE,mark=True)
    ok=show_capture(tag,data,arr,hit,npoke,'"stage 1" greeting',(t['r1']-t['r0'])*1000)
    if ok: print(f'[+] [{tag}] CONTROL PASSES: the landed state boots a payload from SRAM (greet {data[data.find(GREET)-2:data.find(GREET)+24]!r})',flush=True)
    else: print(f'[!] [{tag}] CONTROL FAILS: the payload did not greet although 0x55 was sent',flush=True)
    if la:
        p,f,csvp=la; la_finish(p,f); la_report(tag,csvp,t)
    return ok

def stub_boot(scope,ser,img,tag):
    """SWD is attached; released here. True as soon as the banner arrives (the stub sends it at a fixed rate
    first, then - after measuring the host's 0x55 - at the measured rate)."""
    load_image(img,f'[{tag}] stub')
    for i in range(MARKWORDS): J._dev.set_mem32(MARK+4*i,0)           # progress markers start clean
    J.boot1(high=True); J.swd_release()
    la=la_start(tag) if LA else None
    data,arr,hit,npoke,t=reset_capture(scope,ser,MEASURED,poke=POKE,mark=True)
    ok=show_capture(tag,data,arr,hit,npoke,'banner at the MEASURED baud (sent after the stub saw a 0x55)',(t['r1']-t['r0'])*1000)
    if ok: print(f'[+] [{tag}] THE STUB IS RUNNING AND ITS BANNER DECODES: {data[max(0,data.find(BANNER)-1):data.find(BANNER)+44]!r}',flush=True)
    else: print(f'[!] [{tag}] no banner decoded by the FTDI (the logic analyzer says what was on the wire)',flush=True)
    if la:
        p,f,csvp=la; la_finish(p,f); la_report(tag,csvp,t)
    return ok

def stub_wait(scope,ser):
    """Pin reset back into the stub (it is in SRAM); True as soon as the banner arrives."""
    data,arr,hit,npoke,t=reset_capture(scope,ser,MEASURED,poke=POKE,mark=True)
    return hit is not None

def grand_step6(scope,ser):
    """OPT-IN (GRAND=1). A2 has just greeted: stage 1 is running and has armed the FPB (measured in run 5:
    CTRL=0x261, REMAP=0x20000020, COMP0=5, i.e. the vector word at 0x00000004 is replaced by _stage2+1).
    Grand's step 6: BOOT0 low, pin reset, 0x55 -> "stage 2". Watch it, then read what the chip did
    (PC, FPB still armed?, boot alias). Ends with BOOT0 high again."""
    J.boot0(high=False)
    data,arr,hit,npoke,t=reset_capture(scope,ser,b'stage 2',poke=POKE,mark=True)
    ok=show_capture('G',data,arr,hit,npoke,'"stage 2" greeting (BOOT0 low, FPB armed)',(t['r1']-t['r0'])*1000)
    if swd_attach(): boot_diag('G',None,'payload')
    else: print('    [G] SWD will not attach after that flash boot',flush=True)
    J.boot0(high=True)
    print(('[***] STAGE 2 RAN AFTER A BOOT0-LOW RESET: Grand\'s step 6 works on this rig' if ok else
           '[.] [G] no stage 2 after the BOOT0-low reset (Step 4a again); the diagnostic above says where the core is'),flush=True)
    return ok

def rom_phase(scope,ser,stub):
    line=info_line(ser)
    if line.startswith(b'INFO'): print(f'[+] (4) {line.decode(errors="replace").strip()}',flush=True)
    else: print(f'[!] (4) no INFO line (got {line!r}): the host -> chip UART leg (FTDI TX -> PA10) is the first suspect',flush=True)
    try:
        t=read_block(ser,J.SRAM,16)
        print('[+] (4) self-test: the stub read back its own first 16 bytes '+(f'correctly: {t.hex()}' if t==stub[:16] else f'WRONG: {t.hex()} (want {stub[:16].hex()})'),flush=True)
    except Exception as e: print(f'[!] (4) self-test read failed: {e}',flush=True)
    try:
        head=read_block(ser,ROMBASE,16)
        print(f'[+] (4) THE CPU READS THE SYSTEM MEMORY: 0x{ROMBASE:08x}+16 = {head.hex()}',flush=True)
    except Exception as e:
        print(f'[!] (4) THE STUB DID NOT RETURN THE FIRST ROM BYTES - a read of the system memory fails in this state:\n    {e}',flush=True)
        return False
    if ROMLEN<=0x10: return True
    out=bytearray(); bad=None; nblocks=(ROMLEN+BLOCK-1)//BLOCK; restarts=0
    for bi in range(nblocks):
        off=bi*BLOCK; n=min(BLOCK,ROMLEN-off); addr=ROMBASE+off; blk=None
        for attempt in (1,2):
            try:
                blk=read_block(ser,addr,n,timeout=2.0); break
            except Exception as e:
                print(f'  [!] block @0x{addr:08x} failed (attempt {attempt}): {e}',flush=True)
                if attempt==2 or not stub_wait(scope,ser): raise RuntimeError('the stub did not come back')
                restarts+=1
        out+=blk
        if bi%8==0 or bi==nblocks-1:
            print(f'    block {bi+1}/{nblocks}  @0x{addr:08x}  total {len(out)} B  stub restarts {restarts}',flush=True)
    os.makedirs(DUMPS,exist_ok=True)
    fp=os.path.join(DUMPS,f'rom_stub_{ROMBASE:08x}.bin'); open(fp,'wb').write(bytes(out))
    nonff=sum(1 for b in out if b!=0xFF)
    print(f'[+] (4) ROM read: {len(out)} of 0x{ROMLEN:x} bytes, non-FF {nonff} -> {fp}',flush=True)
    print('    first words: '+' '.join(f'{w:08x}' for w in struct.unpack('<%dI'%(min(len(out),64)//4),bytes(out[:64]))),flush=True)
    if nonff<len(out)//20: print('[!] almost all bytes are FF - that looks like a masked read, not a ROM',flush=True)
    return True

def main():
    stub=open(STUB,'rb').read()
    if stub[4:8]!=struct.pack('<I',0x20000301): raise SystemExit(f'[!] {STUB}: reset vector is not 0x20000301 - rebuild (make -C romstub)')
    ser=J.ser_open(); ser.timeout=0.02; ser.write_timeout=0.5    # short timeout: arrival timestamps stay fine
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
    J.feed(cut=True); J.boot0(high=True); J.boot1(high=True)      # BOOT0 stays HIGH for the whole run
    setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False; time.sleep(0.3)
    scope.io.target_pwr=True; time.sleep(0.3)           # feed-cut POR -> the chip must be at RDP2
    if J.swd_try() is not None:
        try: lvl=J.rdp_of()
        except Exception: lvl=None
        J.swd_release()
        scope.io.target_pwr=False; scope.io.glitch_lp=False; scope.io.glitch_hp=False; scope.dis()
        raise SystemExit(f'[!] SWD attaches after a feed-cut power cycle (RDP={lvl!r}) - not starting from RDP2, abort')
    print(f'[.] romstub: stub {len(stub)} B, {len(LINES)} addresses mapped; control payload {os.path.basename(J.PAYLOAD)}; '
          f'downgrade window {J.EXT_MIN}..{J.EXT_MAX}, REPEAT {J.REPEAT}, feed CUT, BOOT0=1; then ROM 0x{ROMBASE:08x}+0x{ROMLEN:x} in {BLOCK}-byte blocks',flush=True)
    res={}
    try:
        # ---- 1. downgrade ----
        J.land_rdp1(scope)                              # SystemExit if it does not land
        J.read_boot1()                                  # prints its own line
        # ---- 1b. as bootmode_probe.py T2: one pin reset with the debugger detached, then a fresh attach ----
        J.swd_release(); pin_reset(scope); time.sleep(0.5)
        if not swd_attach():
            print('[!] SWD will not attach after the first pin reset: the glitched state did not survive it',flush=True); return
        try: rdp=J.rdp_of()
        except Exception: rdp=None
        print(f'[.] RDP after the pin reset = 0x{rdp:02x}' if rdp is not None else '[.] RDP after the pin reset: unreadable',flush=True)
        # ---- 2. control [A1] ----
        if AB:
            res['A1']=control(scope,ser,'A1')
            if not res['A1']:
                if swd_attach(): boot_diag('A1',None,'payload')
                else: print('[!] SWD will not attach after the control boot: the chip left the glitched RDP1 state',flush=True)
                bl_report(scope,ser,'control payload did not greet')
                print('[.] the control failed, but the stub is tried anyway: its diagnostic is the point of this run',flush=True)
            else:
                if not swd_attach():
                    print('[!] SWD will not attach after the control boot: cannot load the stub',flush=True); return
                payload_uart('A1')
                fpb_disarm()
        # ---- 3. the stub [B] ----
        variants=[('B',stub)]            # run 6 showed the stack pointer is not a factor, so [C] is retired
        for tag,img in variants:
            if not swd_attach():
                print(f'[!] SWD will not attach before [{tag}]',flush=True); break
            res[tag]=stub_boot(scope,ser,img,tag)
            if res[tag]: break
            if swd_attach(): boot_diag(tag,img,'stub')
            else: print('    [diag] SWD will NOT attach after that boot (12 tries): the debug port is closed -> the chip left the glitched RDP1 state',flush=True)
            if bl_report(scope,ser,f'[{tag}] stub did not start'):
                print('[=] DONE - in the system bootloader: the bootloader route, reached without a second glitch',flush=True); return
        # ---- 5. ROM ----
        if res.get('B') or res.get('C'):
            ser.timeout=0.1
            try: res['ROM']=rom_phase(scope,ser,stub)
            except (SystemExit,Exception) as e: print(f'[!] ROM phase stopped: {type(e).__name__}: {e}',flush=True)
            if not res.get('ROM') and swd_attach():
                boot_diag('ROM',stub,'stub')                # the stub's own fault record, straight from SRAM
            for a in REGS:
                v=xreg(ser,a); print(f'[.] X 0x{a:08x} = '+('no answer' if v is None else f'0x{v:08x}'),flush=True)
            for a in JUMPS:
                if not stub_wait(scope,ser): print(f'[!] cannot reach the stub for jump 0x{a:08x}',flush=True); break
                ser.reset_input_buffer(); time.sleep(0.005); ser.write(b'J'+struct.pack('>I',a)); ser.flush()
                msg=drain(ser,0.1); time.sleep(0.3)
                ok,n,ms,r=bl_sync(None,ser)             # no reset here: the jump itself must lead into the bootloader
                print(f'[J] jump 0x{a:08x}: stub said {msg!r}; bootloader sync -> '+('*** 0x79 ACK ***' if ok else f'no ACK (rx {r.hex() or "-"})'),flush=True)
        # ---- 6. control again [A2] ----
        if ABA and AB:
            if swd_attach(): res['A2']=control(scope,ser,'A2')
            else: print('[!] SWD will not attach for the closing control',flush=True)
        if GRAND and res.get('A2'): res['G']=grand_step6(scope,ser)
        print('[=] DONE. Verdicts: '+'  '.join(f'{k}={"PASS" if v else "FAIL"}' for k,v in res.items())+
              ('  (no verdict recorded)' if not res else ''),flush=True)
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
    main()
