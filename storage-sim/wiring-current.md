# RIG WIRING — CURRENT STATE (living file, update on every rewire)
**Last updated: 2026-12-02 (21:52): CHIP SWAP (owner, about 21:46) - CHIP 5 ("trezor chip 5") is in the socket now (was chip 2). No wire moved; routing unchanged. MEASURED 21:46-21:49, all read-only: (1) all five devices back on the bus at 21:46 (CW-Lite 2b3e:ace2, FTDI 0403:6001, Saleae 0925:3881, ST-LINK/V2, Pico 2e8a:000a); (2) chip 5's own bootloader answers 0x7F -> 0x79 in the BOOT0-high / BOOT1-low row and answers Read Memory WITH DATA and NO glitch; (3) FLASH_OPTCR 0x0FFFAAED over SWD = RDP byte 0xAA = **RDP LEVEL 0 (unprotected)**; DBGMCU_IDCODE 0x203F6411 (REV_ID 0x203F, as chip 4). Whole flash, OTP, UID and option bytes read over SWD in the bootloader row (swd_dump.py, 5 s; storage sectors read twice, IDENTICAL) -> chips/chip-5/. (The first opt_check.py at 21:47 did not get the debugger to attach in the flash row; the second at 21:49 did - a one-off after the swap.) **NO GLITCH WAS FIRED at chip 5; the runbook's UART-glitch steps 4-7 do not apply to an unprotected chip.** Offline 21:50-21:52: PIN search on chip 5's storage (crack_brute.py) - PIN FOUND at 62,675 tries; mnemonic recovered (chips/chip-5/CRACKED.txt). The live window's tail had died; window restarted 21:54 (FINDINGS 21:52-21:58). Rig left by the last script (21:49, opt_check.py): target off, BOOT0 high, BOOT1 low, feed CUT.** Earlier (21:45):
chip-2 UPDATE (21:45): DROPPED. Left in socket at RDP1 (clone, FW 1.12.1, empty storage) — NOT wiped. SWD RDP-downgrade no-op on the clone; UART bootloader unreachable (PA9/PA10 contact after swap) so no 0x92 wipe possible. Boot pins verified reaching chip via SWD. No wire moved.**
**Last updated: 2026-12-02 (21:1x): CHIP SWAP (owner) - CHIP 2 now in the socket (was chip 4). MEASURED read-only via dump_sysmem.py: SWD opens, IDCODE 0x2BA01477, DBGMCU 0x200F6411 (DEV_ID 0x411, REV_ID 0x200F = clone silicon), FLASH_OPTCR 0x0FFFFFED = RDP1 (RDP byte 0xFF, nWRP 0xFFF). Sysmem 0x1FFF0000 AP-faults (RDP1 debug-blocks flash/ROM). Prior RDP0 full 512KB dump on file (chips/chip-2, Nov 3): clone Trezor One, firmware 1.12.1, storage sectors 0x08008000/0x0800C000 ERASED (no wallet). No wire moved; routing unchanged (UART Read-Memory glitch wiring: tio1=UART-RX trigger, tio2=UART-TX tap, tio4=nRST, crowbar on VCAP, BOOT0=Pico GP12 / BOOT1=Pico GP13, UART via FTDI). Rig left: target off, BOOT0 high, BOOT1 low, feed CUT.**

**Last updated: 2026-12-02 (21:25, offline only - no wire moved, nothing sent to the rig): CHIP 4's AND CHIP 3's STORAGES ARE CRACKED. The "no PIN opens chip 4" of 21:05 was wrong: the tools hashed the UID's three words in memory order, the firmware hashes them reversed (FINDINGS 21:05-21:25). PINs and mnemonics: `chips/chip-4/CRACKED.txt`, `chips/chip-t3/CRACKED.txt`.** Earlier (21:05): NO RIG PROCESS RUNNING - the only job was the offline PIN-hypothesis sweep on chip 4's saved storage (CPU only, mirrored to the live window; stopped 21:13, it could not have hit). Chip 4's bootloader and firmware are non-official builds (FINDINGS 20:30-21:05). Rig state as left by the last script that ran (about 19:45; not read back since): target off, BOOT0 high, BOOT1 low, feed CUT. Earlier (19:46): RIG ON THE BUS since 19:40 (ChipWhisperer /dev/ttyACM0, ST-Link, FTDI /dev/ttyUSB0, Saleae analyzer, Pico /dev/ttyACM1 - bus 003). CHIP 4 ("trezor chip 4", the owner's name) in the socket with chip 3's wiring, MEASURED 19:40-19:44: BOOT0 / BOOT1 from the Pico both reach it (three boot rows + the bootloader answering 0x7F -> 0x79); crowbar on VCAP; CW tio4 = nRST; tio1 / tio2 = UART taps; scope probe off VCAP. CHIP 4 IS AT RDP LEVEL 0 (unprotected): FLASH_OPTCR 0x0FFFAAED. Its whole flash, OTP, UID and option bytes are dumped over SWD under `chips/chip-4/` (no glitch fired at it).** Earlier (13:22): THE TEST CHIP'S OPTION BYTES CHANGED IN TODAY'S STAGE-2 FIRING - FLASH_OPTCR 0x0FFFFFED (01:36) -> 0x0555FFED (13:19, `opt_check.py`): nWRP 0xFFF -> 0x555 = flash sectors 1, 3, 5, 7, 9, 11 WRITE-PROTECTED (sector 3 = the storage area's second NORCOW sector). RDP byte still 0xFF; reads unaffected; the debugger is still refused UID / OTP / option bytes / flash. Not undoable from here (the bootloader NACKs Write Unprotect at this RDP; I do not send unprotect). FIRING PAUSED 13:19 until the owner decides. Run `opt_check.py` before and after every firing run.** Earlier (11:30): **PROBES MOVED BY THE OWNER (~11:10), MEASURED 11:13 (`scope_probe_check.py`, the scope reading its own channels): Siglent CH1 is OFF VCAP (reads 0.00 V with the target on) and CH2 is on the HOST -> CHIP UART line (FTDI TX -> PA10: the scope saw the 0x7F sent - start bit 8.7 us, seven 1-bits 60.6 us). TRIG OUT -> CW tio3 stays cabled; the scope sits in AUTO, so it is not the anchor for anything right now (stage 2 triggers on CW tio1 = the same UART line). Stage 2 has been FIRING since 11:23 in this state (no probe on the crowbar node).** Earlier: **BENCH (owner, overnight and 10:40): the Pico drives BOTH boot pins again and both reach the chip: BOOT0 = GP12 (physical pin 16), BOOT1 = GP13 (physical pin 17). MEASURED 10:43: BOOT0 high + BOOT1 low -> the chip boots its SYSTEM BOOTLOADER at power-on (boot row 1, 0x7F -> 0x79); BOOT0 high + BOOT1 high -> the SRAM row (row 3); BOOT0 low -> flash (row 0).** Earlier: CW tio1 is on the UART RX line and tio2 on the UART TX line, both as CW inputs. Never drive tio1/tio2 on this wiring. The socketed chip is the owner's former RDP2 test chip, now at level 1 (option byte 0xFF since 2026-12-01 22:11).

Update this table whenever a wire moves. Identify pins by FUNCTION/label first (the
Waveshare adapter is silk-labeled NRST / BOOT0 / VDD / VCAP), chip pin # second.

## Golden rules (do not violate)
- **VDD = 3.3 V, SWITCHED by the CW** (`io.target_pwr`). Cycles off/on each power-cycle/blip.
- **VCAP (pin 31) = 1.2 V core**, chip's internal LDO. Only the crowbar and the 1.19 V feed
  touch it. **NEVER put 3.3 V on VCAP.**
- **1.19 V 0.04 A supply = VCAP core HOLD**, on VCAP (pin 31) ONLY, never VDD. Gated to VCAP
  through the MAX4619 mux; the Pico EN (GP14) cuts/holds it. CUT for the downgrade (clean POR),
  HELD for the re-glitch (SRAM retention through the blip).
- STM32F205 LQFP64 key pins: **VCAP_1 = pin 31, VDD = pin 32, NRST = pin 7, BOOT0 = pin 60.**
  (Trust adapter silk + meter if it disagrees.)

## CURRENT connections

| Signal / function | Chip pin | Wired to | Status |
|---|---|---|---|
| **VDD** (main 3.3 V) | 32 | CW 3.3 V (`io.target_pwr`) | NEEDED (switched) |
| **VCAP** (1.2 V core) | 31 | CW **glitch SMA** (crowbar) + chip LDO + 1.19 V feed (via mux) | NEEDED |
| **NRST** | 7 | **CW tio4** | NEEDED (also Siglent CH2 taps here) |
| **BOOT0** | 60 | **Pico GP12** (physical pin 16), push-pull, commanded by the scripts (`boot0()`) | NEEDED. **WORKS again (owner 01:30): 10:43 - commanded high the chip takes the system-memory row (BOOT1 low) or the SRAM row (BOOT1 high); commanded low, the flash row.** Between 2026-12-01 23:49 and 2026-12-02 01:30 it did not reach the chip (the adapter's BOOT0 jumper had been on GND) |
| **BOOT1** | PB2 / pad 28 | **Pico GP13 (physical pin 17)**, commanded by the scripts (`boot1()`); the owner wired it to the pin overnight | NEEDED for the bootloader row. **WORKS (owner 01:35): 10:43 - GP13 low -> pin 28 reads 0 and the chip boots its ROM; GP13 high -> pin 28 reads 1 and the chip takes the SRAM row.** Before that the pin floated HIGH for the whole campaign (the adapter jumper and the earlier wire never reached it) |
| **UART** (payload USART1) | PA9 = TX / PA10 = RX | chip TX → **FTDI RX** (+ **CW tio2** tap); **FTDI TX → PA10** (+ **CW tio1** tap, owner 2026-12-01 ~12:25) | bidirectional, 115200 8E1. Both legs verified by the owner 2026-11-30. **Both UART lines are now also on CW tio1 (the RX line, host -> chip) and tio2 (the TX line, chip -> host), as INPUTS to the CW ("so you can watch both"). Scripts must set tio1 and tio2 to `high_z` and never drive them: driving them would fight the FTDI or the chip.** `fpb_jg_dump.py`'s four leftover `tio1=True/False` lines (harmless while tio1 was disconnected) were changed to `high_z` at 12:28; the older `glitch*`/`fpb_diag*`/`set_rdp*` scripts still drive tio1/tio2 as BOOT pins - do not run them on this wiring |
| **GND** | — | common: CW / Pico / scope / SWD / supplies | NEEDED |
| **SWD** (SWDIO/SWCLK) | — | ST-Link | NEEDED (RDP readback + SRAM payload load) |

### Trigger anchor (Siglent TRIG OUT → CW tio3) — replaces the missing CW-Lite SAD
| Signal | Wired to | Role |
|---|---|---|
| Siglent **CH1** probe | VCAP (SMA-T glitch node) | downgrade anchor: trigger VCAP@0.6 V rising (feed CUT, POR). The ONLY probe allowed on the crowbar node (CLAUDE.md scope rule). **OFF VCAP since ~11:10 (owner) - correct for stage-2 firing; I had left it on for the 10:48 run. `bl_pulse_check.py` needs it back on VCAP while that check runs** |
| Siglent **CH2** probe | NRST (same node as tio4) | **ON THE HOST -> CHIP UART LINE (FTDI TX -> PA10) since ~11:10 (owner; measured 11:13): the time reference for `bl_pulse_check.py` (not run yet - it also needs CH1 on VCAP).** re-glitch anchor (where CH2 sat until 11:10): nRST rising @ **0.5 V** (early anchor, `reglitch_early.py`). The 1.5 V level is RETIRED: it sits ~33 µs behind the option-byte load (FINDINGS 2026-11-30 "ROOT-CAUSE CANDIDATE") |
| Siglent rear **TRIG OUT** (BNC) | **CW tio3** | the hardware anchor pulse → CW glitch `ext_single` fires off it |

### Pico RP2040 (en_driver firmware, /dev/ttyACM*)
| Pico GPIO | phys pin | Wired to | Role |
|---|---|---|---|
| GP14 | 19 | MAX4619 EN (mux) | feed CUT (EN high) / HELD (EN low) — `sig`/feed control |
| GP15 | 20 | target VDD (via ~1k) | VDD-sense (AUTO mode) |
| GP13 | 17 | **BOOT1 (pin 28 / PB2)** - reaches the chip since 2026-12-02 | `J` = high (SRAM row with BOOT0 high), `K` = low (bootloader row). The firmware boots LOW. Do not drive it high unless the SRAM row is wanted |
| GP12 | 16 | **BOOT0 (chip pin 60)** | BOOT0 hold (USB-powered, holds through the blip) |
| GP25 | — | onboard LED | mirrors EN |

### CW tio map (quick ref)
- tio1 = **UART RX line** (host TX -> chip PA10), CW input only, `high_z` (owner, 2026-12-01 ~12:25; was BOOT0 until 11-30, then OFF)
- tio2 = **UART TX line** (chip PA9 -> host RX), CW input only, `high_z`
- tio3 = **← Siglent TRIG OUT** (glitch trigger input)
- tio4 = **NRST** (pin 7)
- glitch SMA = crowbar on **VCAP** (pin 31)

### In-circuit supplies / boards
| Item | Status |
|---|---|
| CW 3.3 V (target_pwr) → VDD | IN |
| 1.19 V hold supply → VCAP via MAX4619 mux | IN (gated by Pico GP14 EN) |
| MAX4619 mux | IN (feed gate) |
| FTDI /dev/ttyUSB0 | bidirectional UART to USART1: OUT sends 0x55 to PA10, IN reads the greeting. Both legs proven FUNCTIONALLY on this RDP2 test chip 2026-11-30 (the joegrand payload answered 0x55 on 7 of 7 lands) |
| ST-Link (SWD) | IN |

## Trigger / glitch summary
- **Downgrade (glitch-1):** feed CUT → VCAP drops → clean POR. Siglent **CH1 VCAP@0.6 V rising**
  → TRIG OUT → tio3 → CW crowbar at **ext ~20226** (`enable_only`, `glitch_lp`, width 40,
  offset -45, repeat 11). Lands RDP1 ~500 shots, 100% trigger. Integrated in `fpb_jg_dump.land_rdp1`
  (USE_SIGLENT=1, `sig_anchor('vcap')`/`sig_arm()`).
- **Re-glitch (glitch-2):** feed HELD (SRAM survives). VCAP is flat → anchor on Siglent
  **CH2 nRST rising @0.5 V** → TRIG OUT → tio3 (`reglitch_early.py`; the 1.5 V level is retired —
  ~33 µs behind the option-byte load). Power-on-frame control on this anchor: RDP1 lands at
  **ext 13821**. **Feed-held re-glitch VERIFIED 2026-11-30 14:12: land at ext 15739**, REPEAT 11,
  5 ms blip, control-verified (window ~20 µs later than the power-on window; width and rate not
  yet measured). Status: `PLAN_to_first_dump.md` + FINDINGS "STEP 3".
- Readback: SWD → RDP == 0xFF means RDP1.

## AVAILABLE HARDWARE (full inventory — everything we have, wired or not)
Keep this complete and current. The rig can be changed/expanded, so we must know what we can reach for.

| Item | Model / ID | Role / capability | In circuit? |
|---|---|---|---|
| Glitcher | **ChipWhisperer-Lite** | `/dev/ttyACM0`; 4× tio GPIO, glitch SMA (crowbar), switched 3.3 V target supply (`target_pwr`), `ext_single` trigger. **No SAD trigger** (the gap the Siglent TRIG OUT fills) | YES |
| Oscilloscope | **Siglent SDS1202X-E** | `10.11.13.220` (VXI-11, direct eth `enx00e04c0001fb`/`scope-direct`); 2 analog ch + rear **TRIG OUT** = our hardware anchor | YES |
| Prog. bench PSU | **Korad KA3005D** (3005D) | programmable 0–30 V / 0–5 A over USB/serial; currently the **1.19 V VCAP hold feed**. **Programmable V ⇒ can modulate/ramp the feed** — directly relevant to giving the re-glitch a VCAP dip/recover edge without a cap | YES (1.19 V → VCAP via mux) |
| Timing/control MCU | **Raspberry Pi Pico (RP2040)** | `/dev/ttyACM*`; `en_driver` fw: GP14=mux EN, GP12=BOOT0, GP13=BOOT1, GP15=VDD-sense, GP25=LED. USB-powered → holds levels through blips | YES |
| SWD debugger | **ST-Link** (v2) | SWD (SWDIO/SWCLK); RDP readback + SRAM payload load (via `swd` lib) | YES |
| Analog mux | **MAX4619** | gates the 1.19 V feed to VCAP; Ron-limited (too weak to crowbar — gate only). **Its output lead sits on pin 31 (VCAP_1) permanently; with EN high (feed CUT) it is an open switch. It is needed for the feed-held blip only (owner 2026-12-01 ~14:55 asked whether it is needed now)** | YES |
| Pico Glitcher (mkesenheimer's glitcher) | — | **NOT on the bench and not being bought: out of stock (owner, 2026-12-01 ~14:45). Parts may be bought to recreate single circuits ("we need to be smart").** Candidate circuits, all open hardware: Grand/Wouters' MAX4619 fault-injection adapter (one MAX4619 channel, V_normal/V_glitch potentiometers, select input takes an active-low crowbar output), their crowbar glitcher (IRF8736T/DMG2302UK + gate driver + adjustable LDO), mkesenheimer's multiplexing stage (TS3A4751 + SN74LVC1G139) and Schmitt-trigger inputs | NO |
| UART bridge | **FTDI USB-serial** | `/dev/ttyUSB0`; payload UART 115200 **8E1** (both directions proven on this chip 2026-11-30). **2 pull-up resistors on its UART lines (owner, 2026-12-01 ~14:45: "we have 2 pull ups on the FTDI"); value not stated today - the 10-26 FINDINGS note says 10 kΩ** | YES |
| Logic analyzer | **fx2lafw LA** ("Saleae Logic" 0925:3881, sigrok-cli 0.7.2 / libsigrok 0.5.2) | passive on the UART lines: **D0 = host TX** (FTDI TX → PA10, reads HIGH idle), **D1 = chip TX** (PA9 → FTDI RX, reads LOW with the chip off), D2–D7 unconnected; cannot resolve ~32 ns glitch pulses. Used by `romstub_run.py` (LA=1) as ground truth on what the chip really sends | IN (passive) |
| Target | **STM32F205 — an RDP2 Trezor One chip of the owner's, used as a TEST chip** (owner, 2026-11-30 17:40; the seed-bearing device is saved until the approach is perfected; **not** the planted practice chip) | LQFP64. No known answer applies to it. Every clean boot runs the device firmware from flash (RDP2 forces it) | YES |
| Adapter | **Waveshare STM32 LQFP64** | silk-labeled NRST / BOOT0 / VDD / VCAP. **No crystal on it** (owner 2026-12-01: the firmware "needs external clock - see Grand's article"): the firmware's start-up stops without HSE. Grand's F2 socket board sits on a CW308 UFO (which can feed a clock) and carries a Pico | YES |
| Injection | **SMA-T on VCAP** + cables | crowbar inject + scope tap. NOTE: possibly cracked SMA jack (mV-scale glitch output — see `siglent-scope` skill) | YES |
| Host | **Linux PC** | `/home/tdaly/.cwvenv` (chipwhisperer, python-vxi11, PIL, mss) | — |

_Add any hardware not listed here — spare caps, a Schmitt trigger, series R, a second supply/scope channel, a Pico Glitcher build, etc. — the moment it's on the bench._

## History of this file
- 2026-12-02 (21:52): chip 5 in the socket (owner). Measured read-only: RDP level 0 (0x0FFFAAED), bootloader answers and
  reads flash without a glitch, whole flash + OTP + UID dumped over SWD (chips/chip-5/). No glitch fired. Offline PIN
  search 21:50-21:52: PIN found (62,675 tries), mnemonic recovered. Live window found dead (tail gone), restarted 21:54.
- 2026-12-02 (21:05): no wire moved. Chip 4's saved storage searched offline: no PIN of 1-6 places under the
  stock rules (salt = this chip's UID/OTP, 20000 / 10000 iterations). Chip 4's bootloader ("1.12.2") and firmware
  ("1.14.1", 974,276 bytes declared, cut off by the flash end) are non-official builds - see FINDINGS 20:30-21:05.
  An offline sweep of other hardware salts / iteration counts was started (`kdf_variant_sweep.py`); no rig process.
  -> 21:25: that "no PIN opens it" was WRONG - the tools hashed the UID words in memory order; the firmware order
  (0x1FFF7A18 word first) opens chip 4 with the owner's PIN and chip 3 with its PIN (FINDINGS 21:05-21:25).
- 2026-12-02 (19:46): rig connected 19:40 (hub). Chip 4 measured: RDP level 0 (0x0FFFAAED), boot pins reach it,
  whole flash read over SWD (chips/chip-4/). No glitch fired at chip 4.
- 2026-12-02 (19:42): OWNER (19:38): chip 4 in the socket where chip 3 was, no wire moved: BOOT0 / BOOT1 from the
  Pico, crowbar on VCAP, CW tio4 = nRST, CW tio1 / tio2 = UART RX / TX taps to the FTDI, scope probe off VCAP.
  Reported, not measured: the rig is off the USB bus (19:34, 19:40). Measure with opt_check.py and bl_plain.py first.
- 2026-12-02 (13:22): no wire moved. CHIP STATE CHANGED by today's stage-2 firing (about 19,200 shots, 01:37-13:19):
  `opt_check.py` reads FLASH_OPTCR 0x0555FFED (was 0x0FFFFFED at 01:36) = nWRP 0x555: sectors 1, 3, 5, 7, 9, 11
  write-protected. RDP byte unchanged. Firing paused; the owner decides. Storage dump so far: 752 bytes
  0x08008000..0x080082EF. Analyzer on D0/D1 is used for every data phase of a read.
- 2026-12-02 (11:30): OWNER (~11:10) "probes move do a check". MEASURED 11:13: CH1 off VCAP (0.00 V with the
  target on); CH2 on the host -> chip UART line (the 0x7F seen on it). Scope left AUTO / TDIV 200US / TRDL 0.
  New read-only tool `scope_probe_check.py` (what each probe is on). Stage 2 firing in this state since 11:23.
- 2026-12-02 (11:08): no wire moved. Stage 2 FIRED 10:48:11-10:52:28 with the CH1 probe on VCAP (577 shots, 0 ACK,
  68 no-answer; stopped on the owner's word "make sure that timing range is still correct"). Analyzer captures
  11:00-11:05 (`bl_window_check.py`, 3 x 40 exchanges, D0/D1, no glitch): command timing = October's. Analyzer row
  made exact (sigrok-cli 0.7.2). Rows above updated: CH1 must come off VCAP for stage-2 firing; CH2 requested on the
  host -> chip UART line for the scope half of the check (`bl_pulse_check.py`, written, not run).
- 2026-12-02 (10:47): OWNER (10:40): "I put the pico back on the boot pins gp12/boot0 gp3/boot1" and "I am ready to
  start stage 2". MEASURED 10:43: both Pico lines reach the chip - BOOT0 high + BOOT1 low: the bootloader ANSWERS
  (boot row 1); BOOT0 low: flash row, silent; BOOT1 high: SRAM row, pin 28 reads 1. Dry check 10:46 with the glitch
  FETs off: trigger on tio1 fires on the Read Memory command, the chip answers 1f 1f. STAGE 2 STARTED 10:46:41
  (bl_glitch_read.py through livewrap; log glitch-results/2026-12-02_bl_glitch.log): clkgen 166.67 MHz, enable_only,
  hp + lp, REPEAT 5-8 (30-48 ns) at random, window 179.5-183.0 us after the trigger edge, 1500 shots.
- 2026-12-02 (10:38): **MEASURED (owner, meter): BOOT0 and BOOT1 controls VERIFIED GOOD at the driver/wire level.**
  Ran `boot_toggle_check.py` (anti-phase, 5 s swap, 2 min). Owner reports both lines **swing 0↔3.3 V and swap
  correctly** on the meter. So: Pico **GP12 (BOOT0) and GP13 (BOOT1) drive push-pull rail-to-rail, correct
  polarity, and are NOT cross-wired**. Every Pico ack matched (B0=/B1=). IMPORTANT SCOPE: the owner measured the
  **free wire ends** (lines disconnected from the chip/adapter for the test), so this isolates the fault AWAY from
  the Pico and its wiring — it does NOT by itself prove the level reaches chip pin 60 / pad 28 once reconnected.
  The many earlier "BOOT0 not high at chip" / "BOOT1 no path to pad 28" notes below are therefore NOT a Pico-driver
  fault; the suspect is the wire→pin junction / pin seating. Next: reconnect, drive high, meter AT pins 60 & 28.
- 2026-12-02 (01:38): *** WITH THE RIG AS IT IS NOW, A PLAIN POWER-ON LANDS IN THE SYSTEM BOOTLOADER (no debugger, no
  glitch): 0x7F -> 0x79, Get (v3.1), Get ID 0x0411, Read Memory NACK. BOOT0 high at the chip, pin 28 held low
  (both after the owner's fixes of 01:30-01:35). Before any SRAM-row or flash-row work, remember: the chip now
  boots its ROM by default.
- 2026-12-02 (01:34): OWNER (01:30): "ok boot0 is fixed". MEASURED 01:32-01:34 after that:
  **BOOT1: pin 28 is now HELD LOW from outside** - it reads 0 at power-on (three of three) and the chip's own
  ~40 k pull-up cannot lift it (with pull-up 0, with pull-down 0). Since 2026-12-01 12:10 it had floated HIGH.
  So something to ground now reaches the pin (the adapter jumper or the Pico's GP13, commanded low throughout).
  **BOOT0: still NOT high at pin 60**: with the Pico commanding high the chip boots from FLASH at four of four
  power-ons (boot row 0, RCC_CFGR 0x00009400 = the firmware start-up); the bootloader does not answer 0x7F.
  bl_boot_test.py stopped at its BOOT0 check. The Pico's BOOT0 line is left LOW (B0=0) by me between runs.
  Next bench step asked of the owner: the adapter's BOOT0 jumper to the 3.3 V side (BOOT0 = 1 without the Pico).
- 2026-12-02 (01:05): OWNER (01:02): "boot0/1 are back on the pico pi." MEASURED 01:03-01:04 with the Pico answering
  (status MODE=MAN EN=1 B0=1 B1=0) and commanding BOOT0 high / BOOT1 low: the chip still boots from FLASH at every
  power-on (boot row 0, four of four; BOOT0 commanded low or high makes no difference) and pin 28 (PB2, input, no
  pulls) still reads HIGH. => neither line reaches the chip as wired now: BOOT0 is not high at pin 60 and BOOT1
  is not low at pin 28. The system bootloader did not answer 0x7F (01:03). The Pico firmware drives GP12 (physical
  pin 16) for BOOT0 and GP13 (physical pin 17) for BOOT1. Bench check needed: meter pin 60 and pin 28 while the
  Pico holds B0=1, B1=0; the adapter's BOOT0 jumper must not be on GND; the BOOT1 wire has to touch pin 28's own
  lead (the adapter's BOOT1 header never reached it).
- 2026-12-02 (00:58): MEASURED: BOOT0 is not high at the chip. With the Pico commanded high the chip boots from
  FLASH (boot row 0) at three of three power-ons and after NRST (2026-12-01 23:49 the same command gave the SRAM
  row). The adapter's BOOT0 jumper has been on GND since the evening (the Pico's GP12 has been driving into it) and
  chips were re-seated overnight. Owner to check: jumper position; pin 60 with a meter while the Pico commands high.
  The socket holds the changed test chip (REV 0x200F, RDP byte 0xFF, same start-up signature as 2026-12-01).
- 2026-12-01 (23:00): no wire moved. The hunt (22:08-22:15) fired about 300 shots; from about 22:11 on the TEST
  CHIP comes up with its debug port open on every clean power-on (FINDINGS 22:08-22:29). No glitch since 22:15.
  Rig idle: target off, BOOT0 line high, feed CUT, no process. The 1.19 V supply is still wired to pin 31 through
  the mux (EN high = open; the node measured 0.0 V with the chip off).
- 2026-12-01 (later): **BENCH (owner): adapter BOOT0 jumper put on GND — but pin 60 "continues to read
  HIGH on all attempts."** Explained: GP12 is a push-pull driver holding pin 60 high; a passive
  jumper-to-GND cannot override it. Logged the short hazard (GP12 high into a grounded jumper) and the
  firmware-is-the-only-lever fact on the BOOT0 row. Parallels the BOOT1 pin-28 no-path finding: the
  adapter's silk boot headers do not control the chip pins on this rig (BOOT0 owned by GP12; BOOT1
  pin 28 floating). Decisive test (pull jumper, GP12 low, probe pin 60) pending.
  **Owner, 2026-12-01 19:10 (to the soak session): "boot0 is controlled by the pico not me."** So BOOT0 is
  the Pico's (GP12, push-pull) on this rig; no jumper is part of how it is set. The soak is unaffected: in the
  24 lands after the entry above, the chip still took the system-memory row after the pin-28 reset, which needs
  BOOT0 high at pin 60.
- 2026-12-01 (15:00): no wire moved. Recorded (owner): 2 pull-ups on the FTDI's UART lines; Pico
  Glitcher not bought (out of stock), parts may be bought for single circuits; mux lead on pin 31 noted.
- 2026-11-30: **Pico `en_driver` fw: GP13 repurposed from the (disconnected) feed-restore TRIG to BOOT1.**
  New serial cmds `J`=BOOT1 high / `K`=BOOT1 low; boots LOW; `?` now reports `B1=`. `set_en()` no longer
  touches GP13 (it used to drive TRIG there). Built + flashed, verified J/K/B1 over USB. Physical GP13→PB2
  (pad 28) wire still needs moving off the board jumper.
- 2026-11-30: rewired to the Siglent TRIG OUT anchor rig. Feed (1.19 V + MAX4619 mux) BACK in
  circuit (Pico GP14 gates it). BOOT0 moved tio1→Pico GP12. tio3 moved from VDD/Pico-GP13 anchor
  to **Siglent rear TRIG OUT**. tio4=NRST. Siglent CH1=VCAP, CH2=NRST. See FINDINGS same date.
- 2026-11-26: direct-crowbar downgrade rig (mux + 1.19 V removed); trigger on VDD via tio3.
- 2026-11-30 (10:35, doc review): no wire moved — re-glitch status line refreshed (locate sweep
  null), CH1 scope-rule carve-out noted.
- 2026-11-30 (13:35): no wire moved — UART row now states both legs (owner-verified), re-glitch
  anchor level 1.5 V → 0.5 V (early anchor).
- 2026-11-30 (13:40): no wire moved — BOOT1 row/header corrected by measurement: GP13 is not
  reaching the chip's PB2 (reads HIGH in all states). Re-check at the chip lead pending.
- 2026-11-30 (19:05): no wire moved. UART rows corrected: both legs are proven functionally on
  THIS chip (the payload greets after 0x55 - it is built with AUTOBAUD - on 7 of 7 lands), not
  only on the stock chip. Long runs now go through `livewrap.sh` so the live window sees them.
- 2026-11-30 (20:40): no wire moved. Logic-analyzer row made exact: D0 = host TX, D1 = chip TX (idle
  levels measured with the chip off), driven by `romstub_run.py` from run 7 on as ground truth on the wire.
- 2026-12-01 (~11:40): **BENCH CHANGE (owner): the adapter's BOOT1 jumper is back on, GND side ("boot1 = 0").**
  BOOT1 row, Pico GP13 row and the header updated. Confirmation at the chip (PB2 on the first land) pending.
  -> MEASURED 12:01-12:09: PB2 still HIGH on 5/5 lands with the jumper on. The LOW does not reach pin 28.
  -> MEASURED 12:10-12:20: pin 28 is FLOATING (LOW under the chip's own pull-down, HIGH under its pull-up). No wire reaches it.
     It can still be made low from software in a landed state: the debugger drives PB2 low, then resets; the pad keeps
     its charge for ~300 ms and the BootROM then selects the system memory (boot1_float.py).
- 2026-12-01 (~12:25, owner): **CW tio1 moved to the UART RX line; tio2 stays on the UART TX line** ("so you can
  watch both"). UART row and tio map updated. `fpb_jg_dump.py` no longer drives tio1 (4 lines -> `high_z`).
  MEASURED 12:30: with tio1 as the trigger source the CW fires on a byte sent by the FTDI (both edges), not on an
  idle line. 12:40: an import-time guard in `fpb_jg_dump.py` refuses any attempt to drive tio1/tio2 (anything but
  `high_z` raises at that line) in every script that imports it. (The 11:21 note - `bl_entry_test.py` with the jumper
  still off read PB2 HIGH on 3/3 lands - belongs to the ~11:40 entry above.)
- 2026-12-01 (21:45): no wire moved. The soak is stopped (19:50). A landed state is being HELD powered for the
  part-by-part run of Joe Grand's flow (`jg_3b_run.py`): target on, BOOT0 high, feed CUT, crowbar off; no process
  has the CW open (the CW keeps the target power on by itself). The land ends when the target is powered off.
