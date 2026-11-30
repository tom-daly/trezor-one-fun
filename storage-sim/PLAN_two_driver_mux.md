# PLAN — Two-Driver Mux Glitch Rig (CW→SELECT + Pico→EN)

**Written: 2026-11-29.** Supersedes the single-driver "CW holds SELECT during the
dwell" idea, which the hardware ruled out (see §7). Target rig for the two-glitch
ST-bootloader flash dump. Practice/rehearsal chip (known-answer.json).

---

## 0. Scope & safety (unchanged, still in force)
- **Measurement-only on the glitch node during firing.** Scope CH1 comes OFF VCAP
  before any real firing run (it damps the dip). Park it elsewhere.
- **NEVER put 3.3 V on VCAP (pin 31).** Only the mux X-output (via 10 Ω) and the
  chip's own LDO touch VCAP.
- **Firmware boot (BOOT0 low) can WIPE the seed** — stays hard-refused unless
  `G1_ALLOW_FW_BOOT=YES`. This plan never needs firmware boot: the dump goes
  through the ST **system bootloader** (BOOT0 high), not the Trezor firmware.
- Common ground across CW / scope / SWD / Pico / 1.19 V supply is mandatory.

---

## 1. Why two drivers (the core finding)

One pin cannot do both jobs, because the two jobs live on opposite power rails and
opposite timescales:

| Job | Timescale | Needs | Right tool |
|---|---|---|---|
| **The glitch dip** (SELECT→X0) | sub-ns, clock-synced | precise, fast, repeatable | **CW-Lite** |
| **Feed-cut for clean POR** (during power-off dwell) | ~ms, *held* | a level held while target power is OFF | **Pico** |

- **CW-Lite glitch output is sub-cycle** (`width` = % of one 5.2 ns clock; `clock_xor`).
  It is built to do the fast dip and **physically cannot hold a level** for a ms dwell.
- **CW tio pins die when `target_pwr=False`** (their buffers are powered from the
  target 3.3 V rail). Proven today: tio4 commanded HIGH still collapsed to 0 V the
  instant target power dropped — so no tio can hold EN during the dwell either.
- **The Pico is USB-powered**, independent of the target rail. Proven today: Pico
  3V3 on EN held 3.26 V and cut the feed clean (VCAP 1.16 → 0 V), 1:1, repeatable.

So: **CW does the glitch, Pico does the feed-cut.** Complementary, not redundant.

---

## 2. What is already validated on this bench (evidence, 2026-11-29)
- ✅ **Mux gate works:** EN high (3.2 V) → VCAP collapses to 0; EN low → VCAP 1.16.
  Caught toggling live 1:1 under hand control.
- ✅ **Pico 3V3 drives EN stiff enough** to switch the mux (3.26 V).
- ✅ **CW→SELECT produces the dip:** earlier scope runs, depth 12 → 0.54 V,
  depth 30 → ~0 V (that was the CW firing into pin 11).
- ✅ **tio4 is healthy** (0↔3.33 V) *when target is powered* — just unusable with
  power off.
- ❌ **tio4 cannot drive EN during the dwell** (unpowered buffer) — dead end, closed.

---

## 3. Signals / bill of materials
- **STM32F205 LQFP64** on Waveshare adapter. Key pins: **VCAP_1 = 31, VDD = 32,
  NRST = 7, BOOT0 = 60.** (Trust adapter silk + meter if it disagrees.)
- **MAX4619** triple SPDT analog mux (one switch used). Pins (from our rig doc):
  **A/SELECT = 11, X/COM = 14, X0 = 12, X1 = 13*, EN = 6, V+ = 16, GND = 8.**
  (*X1 is the other throw of the X switch — confirm pin 13 against the MAX4619
  datasheet before wiring; X0/12 and X/14 are confirmed.)
- **ChipWhisperer-Lite (CW1173).** Glitch SMA, tio1–tio4, 3.3 V switched target pwr.
- **Raspberry Pi Pico (RP2040)**, USB-powered. Drives EN; host-commanded over USB serial.
- **External 1.19 V / 0.04 A bench supply** = the VCAP feed (X1). On during the
  glitch, cut (by the mux) during the dwell.
- **ST-Link** on SWD for RDP readback. **Siglent SDS1202X-E** for verification only.

---

## 4. Wiring diagram (target rig)

```
                                   STM32F205 (LQFP64, Waveshare adapter)
                                   ┌───────────────────────────────────┐
  CW 3.3V (io.target_pwr) ────────►│ VDD   (pin 32)                    │
                              │     │                                   │
                              └────►│ (trigger tap) ──────► CW tio3     │  VDD-rise = arm anchor
                                    │                                   │
  CW tio1 ─────────────────────────►│ BOOT0 (pin 60)  = HIGH (sys boot)│
  CW tio2 ─────────────────────────►│ UART  (PA9/PA10) (glitch-2 only) │
  CW tio4 ─────────────────────────►│ NRST  (pin 7)   (optional)       │
                                    │                                   │
                        10 Ω        │                                   │
   MUX X (pin14) ──────/\/\/───────►│ VCAP  (pin 31) ◄── chip LDO       │
                                    └───────────────────────────────────┘

                 MAX4619 mux (one SPDT switch)
                 ┌───────────────────────────────┐
  1.19V feed ───►│ X1 (13*)                       │
                 │          X (14) ──10Ω──► VCAP  │
        GND ────►│ X0 (12)                        │
                 │                                 │
  CW glitch SMA ►│ A/SELECT (11)                  │   SELECT low = pass X1 (1.19V normal)
                 │                                 │   SELECT high= pass X0 (GND)  = DIP
  Pico GP14 ────►│ EN (6)                         │   EN low = mux ENABLED
   Pico 3V3 ────►│ V+ (16)                        │   EN high= mux DISABLED (feed cut)
        GND ────►│ GND (8)                        │
                 └───────────────────────────────┘

  Pico (RP2040), USB-powered, host-commanded:
     USB serial ◄─► host script     GP14 ──► EN(6)      GP15 ──► (optional VDD-sense)
```

**Polarity (confirm on bench, both are from known-good `fire_mux_test.py` / today):**
- SELECT **low = normal** (X1/1.19 V passed), SELECT **high = dip** (X0/GND). The CW
  `output='enable_only'` asserts SELECT high for `repeat` cycles = the dip.
- EN **low = enabled** (feed passes), EN **high = disabled** (feed cut, VCAP falls).

**Scope during firing:** CH1 **OFF** VCAP. Use CH2 for spot-checks on EN or SELECT
only, and pull it before a real landing run.

---

## 5. Control & firing sequence (host-orchestrated)

The host Python script owns both the CW (USB) and the Pico (USB serial). The slow
ms-scale power/feed choreography is host-timed; only the ns glitch is CW hardware-timed.

**Per downgrade attempt (glitch-1, RDP2→RDP1):**
```
  1. Idle/run:   target_pwr=ON,  EN=low (mux on), SELECT idle low  → VCAP = 1.19V
  2. Dwell:      Pico EN→HIGH  (feed cut)                          → VCAP falls to 0
                 CW target_pwr→OFF (cut VDD)
                 hold ~OFF_MS (start 2–5 ms)  → clean POR (no back-feed)
  3. Power-on:   CW target_pwr→ON
                 Pico EN→LOW  (feed restored)                      → VCAP = 1.19V
                 chip begins boot → reads option bytes / RDP
  4. Glitch:     CW armed on tio3 (VDD-rise); fires at ext_offset
                 SELECT→HIGH for `repeat` cycles → VCAP dips to X0 → corrupts RDP read
  5. Check:      SWD → OPTCR/RDP.  RDP==0xFF (RDP1) = downgrade LANDED.
  6. Sweep:      if not landed, step DEPTH (repeat) and ext_offset; repeat.
```

**Order discipline inside step 2/3 (matters for a clean POR):**
cut the **feed first (Pico EN high)**, *then* cut VDD; on restore bring **VDD up
first**, *then* feed (Pico EN low). This guarantees VCAP is never being fed while
VDD is down (the back-feed condition).

**Sweep strategy (from Grand's slides):** glitch-1 is **offset-independent, very
early, depth-critical, and never observed to wipe.** So **sweep DEPTH (voltage),
not offset.** Coarse ext_offset is fine.

**Glitch-2 (bootloader Read-Memory RDP bypass)** reuses the *same* rig; only the
trigger/timing changes (trigger on the 0x11 0xEE Read-Memory command over UART/tio2,
glitch the "protection active?" check). That is the risky glitch — do it only after
glitch-1 reliably lands RDP1. Details stay in `RDP1_TO_DUMP.md` / `FINDINGS.md`.

---

## 6. CW glitch config (known-good, from `fire_mux_test.py`)
```
  scope.clock.clkgen_freq   = 100e6
  g.clk_src='clkgen'; g.output='enable_only'; g.trigger_src='ext_single'
  g.width = 40 ; g.offset = -45 ; g.repeat = DEPTH ; g.ext_offset = EXT
  scope.io.glitch_lp = True ; scope.io.glitch_hp = False
  scope.trigger.triggers = 'tio3' ; scope.io.tio3 = 'high_z'   # VDD-rise anchor
  scope.io.tio1 = True                                         # BOOT0 HIGH (sys boot)
```
- `DEPTH` = `repeat` = the sweep knob (dip duration/severity). Start ~12, climb.
- `EXT` = ext_offset (coarse). Landing windows seen historically ~19000 and ~133000.
- SELECT idle level / any pull on pin 11 = whatever `fire_mux_test.py` already uses;
  reuse that config verbatim — it produced measured dips.

---

## 7. Why NOT the single-driver version (recorded so we don't revisit)
- "Let the CW hold SELECT at X0 through the dwell so the mux auto-cuts the feed" —
  **impossible on CW-Lite:** its glitch output is sub-cycle (`width` % of a 5.2 ns
  clock, `clock_xor`), designed for ns dips, cannot hold a ms level.
- A Husky (ns-resolution, holdable output) *could*; we don't have one.
- Alternative single-supply trick (derive the 1.19 V feed from the CW-switched 3.3 V
  so it auto-cycles with power) is elegant but needs an added regulator and is
  unbuilt/unverified. The two-driver rig uses only parts already validated today.

---

## 8. Pico firmware spec (to write)
Current `en_driver` **mirrors tio4** (GP15→GP14) — useless here, because tio4 dies
with target power. Respec to **host-commanded over USB serial**:
- USB CDC serial. On receiving `'1'` → GP14 HIGH (EN disable / feed cut);
  `'0'` → GP14 LOW (EN enable / feed pass). Echo state; LED mirrors GP14.
- Default on boot: GP14 LOW (mux enabled / feed on) so the chip runs normally if the
  host isn't driving it.
- Optional safety: a hardware VDD-sense on GP15 (through a divider) that forces EN
  HIGH whenever VDD is absent — belt-and-suspenders against back-feed if the host
  mis-sequences. Keep it OFF by default until the serial path is proven.
- Host drives EN in step 2/3 of §5; the Pico does no timing of its own.

---

## 9. Pre-fire verification checklist (run every build, target powered)
1. `scope.io.tio_states` toggles with tio4 (0,1,1,1)↔(0,1,1,0) — CW alive.
2. Pico serial: `'1'`→ scope shows EN=3.2 V & VCAP→0; `'0'`→ EN=0 & VCAP=1.16.
3. CW→SELECT: one armed fire with CH1 on VCAP (single-shot) shows a clean dip to
   ~X0; confirm depth tracks `repeat`. **Then take CH1 OFF VCAP.**
4. Dwell POR: run step 2/3 with SWD attached — confirm SWD/target actually resets
   (IDCODE re-reads) rather than limping on back-feed.
5. Only then: downgrade sweep.

---

## 10. Risks & open items
- **X1 pin number (13?)** — confirm against MAX4619 datasheet before wiring.
- **SELECT idle/pull** with the open-drain `glitch_lp` crowbar output driving a logic
  pin — reuse `fire_mux_test.py`'s exact config; verify SELECT idles low on the scope.
- **POR dwell length** — start 2–5 ms; shorten once confirmed. Too short = no POR.
- **Back-feed regression** — checklist step 4 is the guard. If VDD won't drop to ~0
  during the dwell, the feed isn't actually being cut (re-check EN sequencing).
- **CW SMA attenuation / cracked-jack suspicion** (from FINDINGS) — if dips look
  weak, suspect the CW SMA jack, not the mux.

---

## 11. Fallbacks (if the two-driver rig stalls)
- **Direct crowbar** (no mux): CW glitch SMA straight on VCAP still downgrades
  (SWD opens ~ext 133000) — partial but reliable; the `wiring-current.md` 2026-11-26
  rig. Good for proving the downgrade while the mux rig is debugged.
- **Full Pico Glitcher** (mkesenheimer's proven rig): Pico PIO drives both SELECT and
  EN, CW out entirely. Most work, but a known-good reference design.

---

*Update `wiring-current.md` when this rig is physically built.*
