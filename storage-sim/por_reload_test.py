#!/usr/bin/env python
"""por_reload_test.py - THE ground-truth gating test for the whole re-glitch path:
does a FEED-HELD blip actually reload the option bytes (reboot the core)?

  1. downgrade to RDP1 (feed CUT, VCAP anchor) - the proven stage-1.
  2. confirm SWD open + RDP==0xFF.
  3. feed HELD, detach SWD, do a NO-GLITCH power blip (target_pwr off/on).
  4. reconnect SWD and read RDP.

Result:
  SWD reconnects + RDP==0xFF  -> STILL RDP1: the feed-held blip did NOT reload OBL
     (feed holds the core above its POR threshold). Re-glitch is impossible as-is;
     need VCAP to DROOP (lower Korad feed into a core-POR-but-SRAM-safe valley, or cap).
  SWD does NOT reconnect       -> reverted to RDP2: the blip DID reload OBL (core rebooted).
     Re-glitch window was the overnight problem, not "no reboot". (Disambiguate dead vs
     RDP2 by re-running a clean feed-cut downgrade afterwards.)

Env: BLIP_MS(5) NBLIP(3)  (+ land_rdp1 env: EXT_MIN/MAX etc. from fpb_jg_dump defaults)
Run: /home/tdaly/.cwvenv/bin/python por_reload_test.py
"""
import os, time, chipwhisperer as cw
import fpb_jg_dump as J
NRST=J.NRST; BLIP=float(os.environ.get('BLIP_MS',5))/1000.; NBLIP=int(os.environ.get('NBLIP',3))

def main():
    J.feed(cut=True); J.boot0(high=True)
    scope=cw.scope(); scope.clock.clkgen_freq=100e6
    for _ in range(30):
        if scope.clock.adc_locked: break
        time.sleep(0.2)
    try: scope.clock.adc_src='clkgen_x1'; scope.clock.reset_adc(); time.sleep(0.3); scope.adc.timeout=0.5
    except Exception: pass
    scope.adc.samples=24400; scope.adc.offset=0; scope.adc.basic_mode='rising_edge'; scope.adc.decimate=10
    g=scope.glitch; g.clk_src='clkgen'; g.output='enable_only'; g.trigger_src='ext_single'
    g.width=40; g.offset=-45; g.repeat=J.REPEAT
    scope.io.glitch_lp=True; scope.io.glitch_hp=False
    scope.trigger.triggers='tio3'; scope.io.tio3='high_z'
    scope.io.tio1=True; scope.io.tio2='high_z'; setattr(scope.io,NRST,'high_z')
    scope.io.target_pwr=True; time.sleep(0.3)

    print('[.] (1) downgrade to RDP1 (feed CUT, VCAP anchor) ...',flush=True)
    try: J.land_rdp1(scope)
    except SystemExit as e:
        print('[!] could not land RDP1 - cannot run the test:',e,flush=True); return
    rdp0=J.rdp_of()
    print(f'[+] landed, RDP=0x{rdp0:02x} (expect ff)',flush=True)
    if rdp0!=0xff: print('[!] not RDP1 after land - abort'); return

    # (3) feed HELD, detach SWD, NO-GLITCH blip(s)
    J.feed(cut=False)
    J.swd_release()
    for k in range(NBLIP):
        setattr(scope.io,NRST,'high_z')
        scope.io.target_pwr=False; time.sleep(BLIP); scope.io.target_pwr=True; time.sleep(0.1)
    print(f'[.] did {NBLIP} NO-GLITCH feed-held {BLIP*1000:.0f}ms blips',flush=True)

    # (4) reconnect + read RDP
    dev=None
    for i in range(16):
        if J.swd_try() is not None: dev=J._dev; break
        if i in (5,9): J.usbreset_stlink(); time.sleep(1.0)
        else: time.sleep(0.3)
    if dev is None:
        print('[+++] SWD did NOT reconnect -> REVERTED to RDP2: the feed-held blip DID reload OBL '
              '(core rebooted). => overnight failure was the WINDOW, not "no reboot". Re-glitch is viable; locate the window.',flush=True)
    else:
        rdp1=J.rdp_of()
        if rdp1==0xff:
            print('[***] STILL RDP1 after feed-held blip -> OBL did NOT reload. The feed holds the core '
                  'above its POR threshold, so the re-glitch has nothing to corrupt. FIX: make VCAP DROOP '
                  '(lower Korad feed into a core-POR-but-SRAM-safe valley, or cap for the blip phase).',flush=True)
        else:
            print(f'[?] SWD reconnected but RDP=0x{rdp1:02x} (not ff) - unexpected; investigate.',flush=True)
    J.feed(cut=False); scope.io.target_pwr=False
    try: scope.dis()
    except Exception: pass

if __name__=='__main__':
    main()
