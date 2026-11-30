# RIG WIRING — CURRENT STATE (living file, update on every rewire)

**Last updated: 2026-11-30** — Siglent TRIG OUT anchor rig + Pico (EN/BOOT0/BOOT1) + VCAP feed back in circuit. BOOT1 jumper REMOVED: pad 28 is now Pico GP13 only (`J`=high/`K`=low), so BOOT0-high + BOOT1-low deterministically selects the ROM system bootloader.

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
| **BOOT0** | 60 | **Pico GP12** (phys pin 16) | NEEDED (Pico holds high=SRAM-boot / low=flash-boot through blip) |
| **BOOT1** | PB2 / pad 28 | **Pico GP13** (phys pin 17) — jumper REMOVED 2026-11-30, pad 28 is GP13-only | firmware drives GP13 (`J`=high/`K`=low, boots LOW). BOOT0-high + BOOT1-low = ROM system bootloader; BOOT0-high + BOOT1-high = SRAM boot |
| **UART** (payload USART1) | PA9 = TX / PA10 = RX | chip TX → **FTDI RX** (+ CW tio2 passive tap); **FTDI TX → PA10** | bidirectional, 115200 8E1. Both legs verified by the owner 2026-11-30 — the FTDI TX → PA10 leg survived the Siglent rewire |
| **GND** | — | common: CW / Pico / scope / SWD / supplies | NEEDED |
| **SWD** (SWDIO/SWCLK) | — | ST-Link | NEEDED (RDP readback + SRAM payload load) |

### Trigger anchor (Siglent TRIG OUT → CW tio3) — replaces the missing CW-Lite SAD
| Signal | Wired to | Role |
|---|---|---|
| Siglent **CH1** probe | VCAP (SMA-T glitch node) | downgrade anchor: trigger VCAP@0.6 V rising (feed CUT, POR). The ONLY probe allowed on the crowbar node (CLAUDE.md scope rule) |
| Siglent **CH2** probe | NRST (same node as tio4) | re-glitch anchor: nRST rising @ **0.5 V** (early anchor, `reglitch_early.py`). The 1.5 V level is RETIRED: it sits ~33 µs behind the option-byte load (FINDINGS 2026-11-30 "ROOT-CAUSE CANDIDATE") |
| Siglent rear **TRIG OUT** (BNC) | **CW tio3** | the hardware anchor pulse → CW glitch `ext_single` fires off it |

### Pico RP2040 (en_driver firmware, /dev/ttyACM*)
| Pico GPIO | phys pin | Wired to | Role |
|---|---|---|---|
| GP14 | 19 | MAX4619 EN (mux) | feed CUT (EN high) / HELD (EN low) — `sig`/feed control |
| GP15 | 20 | target VDD (via ~1k) | VDD-sense (AUTO mode) |
| GP13 | 17 | **BOOT1 (PB2 / pad 28)** | BOOT1 hold (USB-powered). Firmware drives it (`J`=high, `K`=low; boots LOW). Jumper removed 2026-11-30 — pad 28 is GP13-only, so GP13 now governs BOOT1. Was the old feed-restore TRIG (disconnected when TRIG OUT took tio3) |
| GP12 | 16 | **BOOT0 (chip pin 60)** | BOOT0 hold (USB-powered, holds through the blip) |
| GP25 | — | onboard LED | mirrors EN |

### CW tio map (quick ref)
- tio1 = **OFF** (was BOOT0; moved to Pico GP12)
- tio2 = UART TX (passive tap; CW high_z)
- tio3 = **← Siglent TRIG OUT** (glitch trigger input)
- tio4 = **NRST** (pin 7)
- glitch SMA = crowbar on **VCAP** (pin 31)

### In-circuit supplies / boards
| Item | Status |
|---|---|
| CW 3.3 V (target_pwr) → VDD | IN |
| 1.19 V hold supply → VCAP via MAX4619 mux | IN (gated by Pico GP14 EN) |
| MAX4619 mux | IN (feed gate) |
| FTDI /dev/ttyUSB0 | IN (greet reader, proven on stock RDP1) |
| ST-Link (SWD) | IN |

## Trigger / glitch summary
- **Downgrade (glitch-1):** feed CUT → VCAP drops → clean POR. Siglent **CH1 VCAP@0.6 V rising**
  → TRIG OUT → tio3 → CW crowbar at **ext ~20226** (`enable_only`, `glitch_lp`, width 40,
  offset -45, repeat 11). Lands RDP1 ~500 shots, 100% trigger. Integrated in `fpb_jg_dump.land_rdp1`
  (USE_SIGLENT=1, `sig_anchor('vcap')`/`sig_arm()`).
- **Re-glitch (glitch-2):** feed HELD (SRAM survives). VCAP is flat → anchor on Siglent
  **CH2 nRST rising @0.5 V** → TRIG OUT → tio3 (`reglitch_early.py`; the 1.5 V level is retired —
  ~33 µs behind the option-byte load). Power-on-frame control on this anchor: RDP1 lands at
  **ext 13821**. A feed-held land is NOT yet verified (run C1 inconclusive). Status:
  `PLAN_to_first_dump.md` + FINDINGS "CURRENT STATE OF KNOWLEDGE".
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
| Analog mux | **MAX4619** | gates the 1.19 V feed to VCAP; Ron-limited (too weak to crowbar — gate only) | YES |
| UART bridge | **FTDI USB-serial** | `/dev/ttyUSB0`; payload greet reader 115200 **8E1** (proven on a stock RDP1 chip) | YES |
| Logic analyzer | **fx2lafw LA** | UART TX/RX only; cannot resolve ~32 ns glitch pulses | available/parked |
| Target | **STM32F205** (Trezor One practice chip) | LQFP64; known answers in `known-answer.json` | YES |
| Adapter | **Waveshare STM32 LQFP64** | silk-labeled NRST / BOOT0 / VDD / VCAP | YES |
| Injection | **SMA-T on VCAP** + cables | crowbar inject + scope tap. NOTE: possibly cracked SMA jack (mV-scale glitch output — see `siglent-scope` skill) | YES |
| Host | **Linux PC** | `/home/tdaly/.cwvenv` (chipwhisperer, python-vxi11, PIL, mss) | — |

_Add any hardware not listed here — spare caps, a Schmitt trigger, series R, a second supply/scope channel, a Pico Glitcher build, etc. — the moment it's on the bench._

## History of this file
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
