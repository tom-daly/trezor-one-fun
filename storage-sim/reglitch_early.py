#!/usr/bin/env python
"""reglitch_early.py - re-glitch anchored EARLIER on the nRST ramp.

MEASURED 2026-11-30 (bootframe_por.py: feed-cut POR, 6/6, no glitch): VCAP snaps up at t=0; nRST is
released at +4us and reaches 0.2 / 0.5 / 1.0 / 1.5V at +18 / +59 / +133 / +235us. The downgrade
lands at t=0 + ~202us. So the option-byte load happens ~33us BEFORE nRST reaches 1.5V, and every
feed-held re-glitch shot so far (ext >= 0 from nRST@1.5V) fired >= ~163us after its target.

MODE=por  (positive control): feed CUT, full power cycle, anchor nRST@LVL. Should land RDP1 near
          ext ~ (202 - t_nRST@LVL)*100   (LVL 0.2 -> ~18400, 0.5 -> ~14300, 1.0 -> ~6900).
          Proves this anchor reaches the target before the feed-held sweep spends an hour.
MODE=blip (the experiment): feed HELD, power blip, anchor nRST@LVL, the retune_reglitch oracle
          (SWD RDP==0xFF) + its no-glitch control.

Glitch settings = the proven downgrade ones (clkgen 100MHz, enable_only, glitch_lp, width 40,
offset -45, REPEAT). Per shot the run logs whether the CW saw the trigger ('.' hit / 'x' miss),
whether the SCOPE triggered ('S'/'A') and the CW hit latency after power-on. CONTROL RESULT
2026-11-30 (MODE=por, LVL=0.5, feed CUT): RDP1 LANDED at ext 13821, shot 822 - the option-byte
load IS reachable from this anchor (it sits at ~ext -3800 from nRST@1.5V). The scope's trigger
fires ~5.4us after nRST crosses the level (hysteresis on the slow ramp).

Env: MODE(blip) LVL(0.5) EMIN(0) EMAX(30000) STEP(50) REPEAT(11) SHOTS(1) MAXSHOTS(0 = one pass)
     BLIP_MS(5) OFFMS(200) LANDS(1 = stop at the first land; >1 = keep sweeping, collect N lands)
     HAMAFTER(0 = no hammer; >0 = after the sweep, hammer the last landed ext for that many shots)
GUARD (added after run C1, whose land happened while the Pico sat in BOOTSEL): the Pico's status
line is checked at start and every 100 shots; MODE/EN/BOOT0/BOOT1 not as configured -> abort.
Run: /home/tdaly/.cwvenv/bin/python reglitch_early.py
RUN C1 (2026-11-30 11:35-11:50, before this guard): MODE=blip LVL=0.5 11800..15800 step 10.
  Shots 1-~2490 with the Pico alive (feed HELD, BOOT0=1, BOOT1=0 jumper): 0 lands in 6.2 passes.
  Pico put into BOOTSEL at 11:48:53 -> EN + BOOT0 floating; ~80 shots later a land at ext 15650
  (control-verified transient RDP1). Conditions of that land UNDEFINED -> not evidence either way.
  Step 10 was also too coarse to call the first part null (~80 in-band hits over 6 passes).
"""
import os, time, vxi11, chipwhisperer as cw
import fpb_jg_dump as J
NRST=J.NRST
MODE=os.environ.get('MODE','blip').lower()
if MODE not in ('por','blip'): raise SystemExit('MODE must be por or blip')
LVL=float(os.environ.get('LVL','0.5'))
EMIN=int(os.environ.get('EMIN',0)); EMAX=int(os.environ.get('EMAX',30000))
STEP=int(os.environ.get('STEP',50)); REPEAT=int(os.environ.get('REPEAT',11))
SHOTS=int(os.environ.get('SHOTS',1)); MAXSHOTS=int(os.environ.get('MAXSHOTS','0'))
BLIP=float(os.environ.get('BLIP_MS','5'))/1000.; OFFMS=int(os.environ.get('OFFMS',200))
HAMAFTER=int(os.environ.get('HAMAFTER','0'))
LANDS=int(os.environ.get('LANDS','1'))            # keep sweeping after each land until LANDS lands
POR=(MODE=='por')
PRED={0.2:18400,0.5:14300,1.0:6900,1.5:-3300}          # power-on-frame estimate, ext @100MHz

def anchor(s):
    # one VXI-11 link; TRLV channel-explicit AND read back (bare TRLV silently no-ops)
    s.write('C2:TRA ON'); s.write('C2:VDIV 1V'); s.write('C2:CPL D1M'); s.write('C2:OFST -1.65V')
    s.write('C2:TRSL POS'); s.write('TRSE EDGE,SR,C2,HT,OFF'); s.write(f'C2:TRLV {LVL}V'); time.sleep(0.2)
    got=s.ask('C2:TRLV?').strip()
    try: g=float(got.split()[-1].rstrip('V'))
    except Exception: g=None
    if g is None or abs(g-LVL)>0.05: raise SystemExit(f'[!] C2:TRLV set {LVL}V but read back {got} - abort')
    print(f'[.] anchor = nRST (C2) rising @ {g}V  ({s.ask("TRSE?").strip()})',flush=True)
def arm(s): s.write('TRMD SINGLE'); time.sleep(0.09)   # re-armed every shot, as sig_arm does

def main():
    s=vxi11.Instrument(J.SIG_IP); anchor(s)
    scope=cw.scope(); scope.clock.clkgen_freq=100e6     # clkgen FIRST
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
    scope.io.tio1=True; scope.io.tio2='high_z'; setattr(scope.io,NRST,'high_z')
    J.feed(cut=True); J.boot0(high=True); J.boot1(high=False)   # BOOT0 high: never a firmware boot
    scope.io.target_pwr=True; time.sleep(0.3)
    if not POR: J.feed(cut=False)                       # HELD only while the target is powered
    # GUARD: the Pico must keep holding exactly this state for the whole run
    pico_want=('MODE=MAN','EN=%d'%(1 if POR else 0),'B0=1','B1=0')
    def pico_status():
        p=J._pico(); p.reset_input_buffer(); p.write(b'?'); p.flush(); time.sleep(0.12)
        ack=p.read_until(bytes([10])).strip().decode(errors='replace')
        return ack, all(w in ack for w in pico_want)
    ack,ok=pico_status()
    print(f'[.] pico status: {ack}   (run requires {" ".join(pico_want)})',flush=True)
    print('[.] NOTE (measured 2026-11-30 13:36, bootmode_probe.py): GP13 does not reach the chip -> '
          'BOOT1 floats HIGH at the chip whatever B1 says. Re-check after the BOOT1 wire is fixed.',flush=True)
    if not ok: raise SystemExit(f'[!] Pico not in the required state ({ack}) - abort before firing')
    exts=list(range(EMIN,EMAX+1,STEP))
    if not exts: raise SystemExit('empty ext list')
    state={'ntrig':0,'pat':'','sc':'','dt':[],'ext':None,'lands':[]}; landed=False
    print(f'[.] MODE={MODE} feed={"CUT (power cycle %dms)"%(OFFMS) if POR else "HELD (blip %.1fms)"%(BLIP*1000)}'
          f'  window {EMIN}..{EMAX} step {STEP} ({len(exts)} pts)  REPEAT={REPEAT}'
          f'  {"MAXSHOTS=%d (cycles)"%(MAXSHOTS) if MAXSHOTS>0 else "%d shots/ext"%(SHOTS)}'
          f'  power-on-frame estimate for this level: ext ~{PRED.get(LVL)}',flush=True)

    def rdp_is_1():
        if J.swd_try() is None: return False
        try: return J.rdp_of()==0xff
        except Exception: return False
    def noglitch_blip():
        setattr(scope.io,NRST,'high_z')
        scope.io.target_pwr=False; time.sleep(BLIP); scope.io.target_pwr=True; time.sleep(0.05)
    def shoot(ext):
        arm(s); g.ext_offset=ext; scope.arm()
        setattr(scope.io,NRST,'high_z'); scope.io.target_pwr=False
        time.sleep(OFFMS/1000. if POR else BLIP)
        scope.io.target_pwr=True; t1=time.monotonic()   # core comes up / VDD returns -> nRST ramp -> TRIG OUT
        fired=False
        try: fired=(not scope.capture())                 # capture()==False -> trigger fired
        except Exception: pass
        dt=(time.monotonic()-t1)*1e3                     # ms from power-on to capture done
        state['sc']+= 'S' if s.ask('TRMD?').strip().endswith('STOP') else 'A'   # did the SCOPE trigger?
        if fired: state['ntrig']+=1; state['dt'].append(dt); state['ext']=ext
        state['pat']+= '.' if fired else 'x'
        time.sleep(0.03)
        if not rdp_is_1(): return False
        if POR:
            print(f'[+] RDP1 LANDED on the nRST@{LVL}V anchor  ext={ext} ({ext/100:.2f}us after nRST@{LVL}V)  '
                  f'trig={state["ntrig"]}',flush=True); return True
        # CONTROL (false-positive guard, = retune_reglitch): a NO-GLITCH blip must revert RDP1->RDP2
        J.swd_release(); noglitch_blip()
        if rdp_is_1():
            raise SystemExit(f'[!] FALSE-POSITIVE GUARD at ext={ext}: a NO-GLITCH blip stayed RDP1 -> '
                             'the blip is not reverting the chip; result invalid, investigate before trusting any land.')
        print(f'[+++] RE-DOWNGRADE LANDED ext={ext} ({ext/100:.1f}us after nRST@{LVL}V)  trig={state["ntrig"]}  '
              '(verified: no-glitch blip reverts to RDP2) <-- feed-held re-glitch WORKS on the early anchor',flush=True)
        return True
    def report(n):
        ack,ok=pico_status()
        if not ok: raise SystemExit(f'[!] PICO STATE CHANGED mid-run ({ack}) - results after the last report are invalid')
        p=state['pat'][-100:]; q=state['sc'][-100:]; d=state['dt'][-100:]
        both=sum(1 for a,b in zip(p,q) if a=='x' and b=='S'); neither=sum(1 for a,b in zip(p,q) if a=='x' and b=='A')
        early=sum(1 for a,b in zip(p,q) if a=='.' and b=='A')
        lat=(f'CW hit latency ms min/med/max={min(d):.1f}/{sorted(d)[len(d)//2]:.1f}/{max(d):.1f}' if d else 'no CW hits')
        print(f'    ...{n}  trig={state["ntrig"]}/{n}  CW[{p}]',flush=True)
        print(f'          scope[{q}]  scope-trig-but-CW-missed={both}  scope-no-trig={neither}  CW-trig-scope-no={early}  {lat}  {time.strftime("%H:%M:%S")}',flush=True)
        print(f'          pico[{ack}]',flush=True)
    try:
        if MAXSHOTS>0:
            for shot in range(1,MAXSHOTS+1):
                if shoot(exts[(shot-1)%len(exts)]):
                    landed=True; state['lands'].append((shot,state['ext']))
                    print(f'[+] LAND #{len(state["lands"])}: shot {shot}  ext {state["ext"]}  (cumulative triggers {state["ntrig"]})',flush=True)
                    if len(state['lands'])>=LANDS: break
                if shot%100==0: report(shot)
        else:
            n=0
            for i,ext in enumerate(exts,1):
                for _ in range(SHOTS):
                    n+=1
                    if shoot(ext): landed=True; break
                if landed: break
                if i%40==0: report(n)
        if not landed:
            print(f'[=] no {"RDP1 land" if POR else "re-downgrade"} across {EMIN}..{EMAX} at nRST@{LVL}V '
                  f'(trig={state["ntrig"]}).',flush=True)
        else:
            L=state['lands'] or [(0,state['ext'])]      # the single-pass branch does not append
            print(f'[=] LANDS: {len(L)} in {L[-1][0]} shots, {state["ntrig"]} triggers fired  '
                  f'exts={[e for _,e in L]}  shots={[s for s,_ in L]}',flush=True)
        if landed and HAMAFTER>0 and not POR:
            # measure the land rate AT the landed ext (each land re-runs the no-glitch control)
            le=state['ext']; n0=state['ntrig']; l2=0; ack,_=pico_status()
            print(f'[.] hammering the landed ext={le} for {HAMAFTER} more shots (pico: {ack})',flush=True)
            for shot in range(1,HAMAFTER+1):
                if shoot(le): l2+=1
                if shot%50==0:
                    ack,ok=pico_status()
                    if not ok: raise SystemExit(f'[!] PICO STATE CHANGED mid-hammer ({ack}) - rate invalid')
                    print(f'    hammer ext={le} ...{shot}/{HAMAFTER} lands={l2} fired={state["ntrig"]-n0}/{shot}  pico[{ack}]',flush=True)
            print(f'[=] HAMMER ext={le}: {l2} lands / {HAMAFTER} shots ({state["ntrig"]-n0} triggers fired)',flush=True)
    finally:
        # always leave: feed CUT, target off, crowbar disarmed
        try:
            J.feed(cut=True); scope.io.target_pwr=False
            scope.io.glitch_lp=False; scope.io.glitch_hp=False
        except Exception as e: print(f'[!] cleanup: {type(e).__name__} {e}',flush=True)
        try: scope.dis()
        except Exception: pass

if __name__=='__main__':
    main()
