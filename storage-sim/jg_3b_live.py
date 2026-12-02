#!/usr/bin/env python
"""jg_3b_live.py - the remaining parts of Joe Grand's flow ON A LAND THAT IS ALREADY HELD POWERED.

The glitcher is NOT opened here (opening it may cut the target power and end the land). Only the debug port, the
UART and the Pico are used. The one difference from jg_3b_run.py / the approach document: the warm reset of step 5
is a SYSRESETREQ written through the debug port (the debugger is attached for that write alone and released at
once, C_DEBUGEN left 0), not an NRST pulse - the NRST pin is driven by the glitcher, which has no process here.
On 2026-11-28 both reset types gave the same result in a land of the common kind.

Order, as in storage-sim/joe-fpb-approach.md:
  0. look at the land as found (reads only: FPB registers, boot row, core, SRAM, USART1);
  4. release the debugger fully (DEMCR = 0, C_DEBUGEN = 0, close, ST-Link USB reset); then one 0x55: the payload
     greets once per boot, so a greeting here means the release itself reset the chip;
  5. BOOT0 low + reset -> the flash-boot row -> 0x55 -> "stage 2"? Then look (FPB registers after the reset, the
     boot row, the core, SRAM, USART1);
  6. if stage 2 greeted: reads over CMD_READCRC - SRAM (known), UID, OTP, the two storage sectors - then HOLD.
  If step 5 is silent: CONTROL (BOOT0 high + reset with the FPB armed: stage 2 in the SRAM row), then the VARIANT
  of 2026-11-15 (two comparators, a two-word table in unused SRAM) and step 5 again; if it greets, step 6.
  End: BOOT0 high and a reset into the SRAM row (stage 2 again), so the land is left usable.

Never: a flash or option-byte write, the Pico's BOOT1 line, tio1/tio2.
Run (from storage-sim):  ./livewrap.sh glitch-results/<date>_jg3b_live.log /home/tdaly/.cwvenv/bin/python -u jg_3b_live.py
"""
import os, time, traceback, zlib
import fpb_jg_dump as J
import jg_3b_run as G
from jg_3b_run import look, step4, step5, step6, control_sram_row, variant_two_vectors, reset_and_greet

class LiveRig(G.Rig):
    """The rig of jg_3b_run.py without the glitcher."""
    def open(self):
        self.ser=J.ser_open(); self.ser.timeout=0.05; self.ser.write_timeout=0.5
        G.F.ser=self.ser
        print('[.] live land: the glitcher is not opened; debug port, UART and Pico only.',flush=True)
    def nrst(self):
        """The warm reset of the document's step 5, from the debug port instead of the NRST pin."""
        if not self.attach(): raise RuntimeError('the debug port does not attach: no reset is possible without the glitcher')
        self.wr(G.DEMCR,0); self.wr(G.DHCSR,0xA05F0000)
        J.sysreset()
        self.release()                                     # no debugger attached while the payload runs
    def close(self):
        try: J.boot0(high=True)
        except Exception as e: print(f'[!] cleanup (BOOT0): {type(e).__name__} {e}',flush=True)
        try: self.ser.close()
        except Exception: pass
        print('[.] the land stays powered (the glitcher still holds the target power on); BOOT0 is high.',flush=True)

def back_to_sram_row(r,payload):
    print('\n[.] putting the chip back into the SRAM row (BOOT0 high + reset): stage 2 should answer again.',flush=True)
    reset_and_greet(r,'nrst',b'stage 2','SRAM row again')

def run_live(r):
    payload=open(J.PAYLOAD,'rb').read()
    print(f'[.] Joe Grand\'s flow, the remaining parts, on the land that is held: his payload {len(payload)} B (CRC32 {zlib.crc32(payload):08x}).'
          f'  {time.strftime("%F %T")}',flush=True)
    r.open()
    G.KEEP[0]=True
    d=look(r,'as found',payload)
    if not d: print('[!] the debug port does not attach: the land is gone.',flush=True); G.KEEP[0]=False; return
    alive=r.mem(G.SRAM,len(payload))==payload
    print(f'[{"+" if alive else "!"}] his payload is in SRAM: {"yes, byte for byte" if alive else "NO - the land is not the one this script expects"}',flush=True)
    if not alive: G.KEEP[0]=False; return
    step4(r)
    got=r.greet(b'stage',tries=2,wait=0.15)
    print(f'    0x55 after the release: {got!r}  -> {"the release RESET the chip (stage 1/2 greeted again)" if got else "no reset: nothing came back"}',flush=True)
    hit,d=step5(r,payload,tag='(5, reset by SYSRESETREQ)')
    if hit:
        step6(r,payload); r.hold('stage 2 greeted in the flash-boot row'); return
    print('[!] (5) RESULT: no stage 2 in the flash-boot row with his payload (SYSRESETREQ).',flush=True)
    control_sram_row(r,payload)
    ok,f=variant_two_vectors(r,payload)
    if ok:
        hit,d=step5(r,payload,tag='(5, two-vector remap, reset by SYSRESETREQ)',variant=True)
        if hit:
            step6(r,payload); r.hold('stage 2 greeted in the flash-boot row with the two-vector remap'); return
    print('[!] (5) RESULT: no stage 2 in the flash-boot row with the two-vector remap either.',flush=True)
    back_to_sram_row(r,payload)
    G.KEEP[0]=False

if __name__=='__main__':
    try: os.remove(G.STOPF)
    except OSError: pass
    rig=LiveRig()
    try: run_live(rig)
    except KeyboardInterrupt: print('\n[.] interrupted',flush=True); G.KEEP[0]=False
    except Exception:
        traceback.print_exc(); G.KEEP[0]=False
    finally: rig.close()
