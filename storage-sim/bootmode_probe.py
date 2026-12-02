#!/usr/bin/env python
"""bootmode_probe.py - STEP 2 of PLAN_to_first_dump.md: baseline downgrade + the BOOT1 / boot-mode truth table.

ONLY the known-good downgrade glitch is fired (feed CUT, VCAP@0.6V Siglent anchor, REPEAT 11, SWD
oracle). On each SWD-confirmed land (chip behaving as RDP1, same power session) it measures, with
UART always probed BEFORE the debugger is attached:

 T0  does PB2 (BOOT1, pad 28) follow Pico GP13?  Every GPIO port's input register is read with
     GP13 low and then high, and the script reports which pins followed: PB2 = wire OK, another
     pin = wrong pad, none = open wire / bad socket contact / a stuck pin.
 T1  the glitched boot itself (BOOT0=1, BOOT1=0): does the system bootloader answer 0x7F -> 0x79?
     A quick probe on every shot (no SWD attached yet) + a house-style sync of up to 20 x 0x7F.
 T2  same power session, pin-NRST reset, BOOT0=1 BOOT1=0: bootloader sync again.
 T3  same power session, payload_f2.bin in SRAM, BOOT0=1 BOOT1=1, pin-NRST: SRAM boot?
     ("stage 1" greeting on UART, FP_CTRL EN over SWD).
 T4  control at RDP2 (after a power cycle): BOOT0=1, BOOT1=0 then 1: bootloader sync (expect none);
     SWD must not attach.
Each test also logs where the core is (S_HALT / S_SLEEP / S_LOCKUP, VTOR, and what address 0
aliases to).

RESULT OF THE FIRST RUN (2026-11-30 13:36, log glitch-results/2026-11-30_bootmode_probe.log):
3 lands in 148 shots, but PB2 read HIGH with GP13 low, high AND low -> GP13 was not reaching the
chip, every "BOOT1=0" test ran with BOOT1 high at the chip (SRAM boot from garbage), and the
system-bootloader question stayed UNTESTED. Rerun once the BOOT1 wire really reaches pin 28.

Env: LANDS(3) MAXSHOTS(2500) EXT_MIN(20050) EXT_MAX(20200) REPEAT(11) UART_WAIT_MS(30)
Run (from storage-sim, ~5-25 min; Ctrl-C is safe - cleanup runs):
  /home/tdaly/.cwvenv/bin/python -u bootmode_probe.py 2>&1 | tee glitch-results/2026-11-30_bootmode_probe.log
"""
import os, time, struct, chipwhisperer as cw
import fpb_jg_dump as J
NRST=J.NRST
LANDS=int(os.environ.get('LANDS','3')); MAXSHOTS=int(os.environ.get('MAXSHOTS','2500'))
EXT_MIN=int(os.environ.get('EXT_MIN','20050')); EXT_MAX=int(os.environ.get('EXT_MAX','20200'))
UWAIT=float(os.environ.get('UART_WAIT_MS','30'))/1000.
if EXT_MAX<EXT_MIN: raise SystemExit('EXT_MAX < EXT_MIN')

def uart_sync(ser,tries=20):
    """House-style bootloader sync (uart_rdp0_test.sync_bootloader): repeat 0x7F until 0x79."""
    rx=b''
    for i in range(tries):
        ser.reset_input_buffer(); ser.write(b'\x7f'); ser.flush()
        r=ser.read(4); rx+=r
        if r and 0x79 in r: return True,i+1,rx
        time.sleep(0.05)
    return False,tries,rx
def uart_get(ser):
    try:
        ser.reset_input_buffer(); ser.write(b'\x00\xff'); ser.flush(); time.sleep(0.05)
        gr=ser.read(32)
        if gr[:1]==b'\x79' and len(gr)>=3:
            n=gr[1]; c=gr[3:3+n]
            return f'Get: bootloader ver=0x{gr[2]:02x} cmds={c.hex()} ReadMem(0x11)_offered={0x11 in c}'
        return f'Get reply unexpected: {gr.hex() or "--"}'
    except Exception as e: return f'Get probe errored: {type(e).__name__}'
def payload_greet(ser,tries=12):
    out=b''
    for _ in range(tries):
        ser.reset_input_buffer(); ser.write(b'\x55'); ser.flush(); time.sleep(0.08)
        out=ser.read(64)
        if b'stage' in out: break
    return out
def quick_7f(ser):
    try:
        ser.reset_input_buffer(); ser.write(b'\x7f'); ser.flush(); time.sleep(0.03); return ser.read(4)
    except Exception: return b''
GPIO_IDR={'A':0x40020010,'B':0x40020410,'C':0x40020810,'D':0x40020C10}
def idr_scan():
    """Input-data register of every GPIO port, 16 bits each; None for a port that cannot be read."""
    out={}
    if J._dev is None:
        return {p:None for p in GPIO_IDR}
    try: J._dev.set_mem32(J.RCC_AHB1ENR, J._dev.get_mem32(J.RCC_AHB1ENR)|0x0000000F)   # clock GPIOA..GPIOD
    except Exception: pass
    for p,a in GPIO_IDR.items():
        try: out[p]=J._dev.get_mem32(a)&0xFFFF
        except Exception: out[p]=None
    return out
def nrst_pulse(scope):
    setattr(scope.io,NRST,'high_z'); time.sleep(0.02)
    setattr(scope.io,NRST,'gpio_low'); time.sleep(0.05); setattr(scope.io,NRST,'high_z'); time.sleep(0.15)
def where(tag):
    """What is the core doing, and what does address 0 point at? Only meaningful with the DP open."""
    if J._dev is None: print(f'  [{tag}] core: SWD not attached',flush=True); return
    try:
        dhcsr=J._dev.get_mem32(0xE000EDF0); vtor=J._dev.get_mem32(0xE000ED08)
    except Exception as e:
        print(f'  [{tag}] core: DHCSR/VTOR read failed ({type(e).__name__})',flush=True); return
    try: s0=J._dev.get_mem32(0x20000000)
    except Exception: s0=None
    try:                                    # last: a blocked read may leave the DP in a sticky-error state
        a0=J._dev.get_mem32(0x00000000); a1=J._dev.get_mem32(0x00000004)
        alias=f'addr0: SP=0x{a0:08x} reset=0x{a1:08x}'+('  == SRAM (SRAM boot)' if s0 is not None and a0==s0 else '')
    except Exception as e:
        alias=f'addr0 not debugger-readable ({type(e).__name__}) - not mapped to readable SRAM'
    # DHCSR: bit 17 S_HALT, bit 18 S_SLEEP, bit 19 S_LOCKUP. (The first run printed bit 25 =
    # S_FOLDEXC under the name S_LOCKUP - label bug, fixed 2026-11-30. PCSR read a constant
    # 0x40000000 here, so it is not logged.)
    print(f'  [{tag}] core: S_HALT={(dhcsr>>17)&1} S_SLEEP={(dhcsr>>18)&1} S_LOCKUP={(dhcsr>>19)&1} '
          f'VTOR=0x{vtor:08x}  {alias}',flush=True)

def main():
    payload=open(J.PAYLOAD,'rb').read()
    J.feed(cut=True); J.boot0(high=True); J.boot1(high=False)      # BOOT0 high for the whole run: never a BOOT0-low boot
    ser=J.ser_open(); ser.timeout=0.15; ser.write_timeout=0.5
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
    J.sig_anchor('vcap')
    exts=list(range(EXT_MIN,EXT_MAX+1)); rows=[]; ntrig=0; shot=0
    print(f'[.] STEP 2: downgrade on the VCAP anchor, window {EXT_MIN}..{EXT_MAX} step 1, REPEAT {J.REPEAT}, '
          f'feed CUT, BOOT0=1, BOOT1=0; lands wanted {LANDS}',flush=True)
    try:
        for shot in range(1,MAXSHOTS+1):
            ext=exts[(shot-1)%len(exts)]
            setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False; time.sleep(J.OFF_MS/1000.)
            J.sig_arm(); g.ext_offset=ext; scope.arm(); scope.io.target_pwr=True
            try:
                if not scope.capture(): ntrig+=1
            except Exception: pass
            time.sleep(UWAIT); quick=quick_7f(ser)                  # UART BEFORE any debugger attach
            got=False
            if J.swd_try() is not None:
                try: got=(J.rdp_of()==0xff)
                except Exception: got=False
            if not got:
                if shot%50==0: print(f'    ...{shot}  trig={ntrig}  lands={len(rows)}  '
                                     f'uart_quick_acks={sum(1 for r in rows if "79" in r["quick"])}',flush=True)
                continue
            print(f'\n[+] LAND #{len(rows)+1}: shot#{shot} ext={ext} trig={ntrig}/{shot}   '
                  f'UART quick probe BEFORE SWD attach: {quick.hex() or "no bytes"}',flush=True)
            R={'shot':shot,'ext':ext,'quick':quick.hex() or '-'}
            # ---- T0: is BOOT1 really driven at the chip? Scan EVERY GPIO port, not only PB2 ----
            s_low=idr_scan()                        # GP13 is LOW at this point
            J.boot1(high=True); s_high=idr_scan()   # GP13 HIGH
            J.boot1(high=False); b_low2=J.read_boot1()
            b2=lambda s: ('?' if s is None or s.get('B') is None else 'HIGH(1)' if (s['B']>>2)&1 else 'LOW(0)')
            followed=[f'{p}{i}' for p in GPIO_IDR for i in range(16)
                      if s_low.get(p) is not None and s_high.get(p) is not None and ((s_low[p]^s_high[p])>>i)&1]
            b_low=b2(s_low); b_high=b2(s_high)
            verdict=('WIRE OK: the pin that follows GP13 is PB2' if followed==['B2'] else
                     'WRONG PIN: GP13 is wired to '+' '.join(followed)+' instead of PB2 (LQFP64 pin 28)' if followed else
                     'NO GPIO follows GP13: open wire / bad socket contact, or PB2 is stuck HIGH')
            R['pb2']=f'{b_low} / {b_high} / {b_low2}'; R['followed']=','.join(followed) or 'none'
            print(f'  [T0] GP13 low -> PB2 {b_low}; GP13 high -> PB2 {b_high}; back low -> {b_low2}.  '
                  f'GPIO inputs that followed GP13: {", ".join(followed) or "none"}  => {verdict}',flush=True)
            # ---- T1: the glitched boot itself ----
            if 0x79 in quick:
                R['t1']='ACK on the first 0x7F (before SWD attach)'; print(f'  [T1] {R["t1"]}  {uart_get(ser)}',flush=True)
            else:
                ok,n,rx=uart_sync(ser); R['t1']=(f'ACK on try {n}' if ok else f'NO ACK ({n} tries)')+f', quick={quick.hex() or "-"}'
                print(f'  [T1] glitched boot, BOOT0=1 BOOT1=0, UART sync x{n}: {R["t1"]}  rx={rx.hex() or "-"}',flush=True)
                if ok: print(f'       {uart_get(ser)}',flush=True)
            where('T1')
            # ---- T2: pin reset in the same power session ----
            J.swd_release(); nrst_pulse(scope)
            ok,n,rx=uart_sync(ser); R['t2']='ACK on try %d'%n if ok else 'NO ACK (%d tries)'%n
            print(f'  [T2] pin-NRST reset (same power session), BOOT0=1 BOOT1=0, UART sync: {R["t2"]}  rx={rx.hex() or "-"}',flush=True)
            if ok: print(f'       {uart_get(ser)}',flush=True)
            if J.swd_try() is not None:
                try: print(f'       RDP after the pin reset = 0x{J.rdp_of():02x} (0xff = RDP1 held)',flush=True)
                except Exception as e: print(f'       RDP read failed: {type(e).__name__}',flush=True)
            where('T2')
            # ---- T3: SRAM boot with the payload ----
            R['t3']='skipped: SWD would not attach for the payload load'
            if J.swd_try() is not None:
                for i in range(0,len(payload),4):
                    J._dev.set_mem32(J.SRAM+i, struct.unpack('<I', payload[i:i+4].ljust(4,b'\0'))[0])
                rb=b''.join(struct.pack('<I',J._dev.get_mem32(J.SRAM+i)) for i in range(0,len(payload),4))[:len(payload)]
                print(f'  [T3] payload loaded @0x20000000 verify={"OK" if rb==payload else "MISMATCH"}; BOOT1 -> HIGH; pin-NRST',flush=True)
                J.boot1(high=True); J.swd_release(); nrst_pulse(scope)
                greet=payload_greet(ser); fpc=None; rdp3=None
                if J.swd_try() is not None:
                    try: fpc=J._dev.get_mem32(J.FP_CTRL); rdp3=J.rdp_of()
                    except Exception as e: print(f'       SWD read after T3 failed: {type(e).__name__}',flush=True)
                R['t3']=('stage greet' if b'stage' in greet else 'no greet')+f' {greet!r}'
                if fpc is not None: R['t3']+=f'  FP_CTRL=0x{fpc:08x} (EN={fpc&1}) RDP=0x{rdp3:02x}'
                print(f'  [T3] SRAM-boot test (BOOT0=1 BOOT1=1, payload in SRAM): {R["t3"]}',flush=True)
                where('T3')
            else: print(f'  [T3] {R["t3"]}',flush=True)
            J.boot1(high=False)
            # ---- T4: control at RDP2 ----
            J.swd_release(); scope.io.target_pwr=False; time.sleep(0.4); scope.io.target_pwr=True; time.sleep(0.4)
            if J.swd_try() is not None:
                try: print(f'  [T4] after the power cycle SWD STILL attaches (RDP=0x{J.rdp_of():02x}) - NOT back at RDP2!',flush=True)
                except Exception: print('  [T4] after the power cycle SWD still attaches - NOT back at RDP2!',flush=True)
                J.swd_release()
            else: print('  [T4] after the power cycle SWD does not attach -> chip is back at RDP2 (expected)',flush=True)
            for b1 in (False,True):
                J.boot1(high=b1); scope.io.target_pwr=False; time.sleep(0.4); scope.io.target_pwr=True
                ok,n,rx=uart_sync(ser); R['t4_%d'%b1]='ACK on try %d'%n if ok else 'NO ACK (%d tries)'%n
                print(f'  [T4] RDP2, BOOT0=1 BOOT1={1 if b1 else 0}, power-cycled, UART sync: {R["t4_%d"%b1]}  rx={rx.hex() or "-"}',flush=True)
                if ok: print(f'       {uart_get(ser)}',flush=True)
            J.boot1(high=False)
            rows.append(R)
            print(f'  [=] LAND #{len(rows)}: quick={R["quick"]} | PB2(low/high/low)={R["pb2"]} | T1 {R["t1"]} | T2 {R["t2"]} | '
                  f'T3 {R["t3"]} | T4@RDP2 B1=0: {R["t4_0"]}; B1=1: {R["t4_1"]}',flush=True)
            if len(rows)>=LANDS: break
    finally:
        try:    # leave: BOOT0 high, BOOT1 low, feed CUT, target off, crowbar disarmed
            J.boot1(high=False); J.feed(cut=True); scope.io.target_pwr=False
            scope.io.glitch_lp=False; scope.io.glitch_hp=False
        except Exception as e: print(f'[!] cleanup: {type(e).__name__} {e}',flush=True)
        try: ser.close()
        except Exception: pass
        try: scope.dis()
        except Exception: pass
    print(f'\n[=] STEP 2 RESULT: {len(rows)} land(s) in {shot} shots, {ntrig} triggers fired',flush=True)
    for i,R in enumerate(rows,1):
        print(f'    land {i}: shot {R["shot"]} ext {R["ext"]} quick={R["quick"]} PB2={R["pb2"]} followed-GP13={R.get("followed")} | T1 {R["t1"]} | T2 {R["t2"]} | '
              f'T3 {R["t3"]} | T4@RDP2 B1=0: {R["t4_0"]}; B1=1: {R["t4_1"]}',flush=True)

if __name__=='__main__':
    main()
