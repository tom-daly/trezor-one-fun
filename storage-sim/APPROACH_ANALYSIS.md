# Approach Analysis — Our Rig vs. Grand/Wouters and mkesenheimer

**Written: 2026-11-29 (evening).** Status at time of writing: two-driver mux rig built and
running (`combined_downgrade.py`), Pico VDD-sense AUTO feed gating confirmed working
(VCAP 1.17 V powered / −0.02 V cut), tio3 anchor fires 100% — but **~7,000 shots today,
zero RDP1 lands** (ext 19200–19450 @ depths 2–8 and 14–38; ext 132900–133600 @ depths
11/18/25). This document re-reads both published approaches and identifies what our rig
does differently — and why.

Local copies of the sources (all quotes below are from these files):

- Grand/Wouters REcon 2026: `~/trezor-btc/docs/archive/stm32-fault-injection/`
  — `slides/failure_not_an_option_recon2026.pdf`, `notebooks/cwwrapper_vfi.py`,
  `notebooks/3b_stm32_f2_attack_vfi.ipynb`, `hardware/max4619-fault-injection-adapter/README.md`
- mkesenheimer: `~/trezor-btc/docs/archive/`
  — `kesenheimer-stm32f2-bootloader-memread-mux.py`, `kesenheimer-README_FLASH_DUMP.md`,
  `mkesenheimer-pico-glitcher-v2.md`

---

## TL;DR

**Our mux topology and oracle are sound — both are designs the published research itself
uses. The one thing our rig does that neither researcher does is anchor the glitch on
VDD-rise.** Both published rigs self-anchor on the core-supply/boot event itself
(VCAP-rise edge, or a SAD pattern match on the power trace), which makes the
VDD→VCAP delay L irrelevant. Anchoring on VDD bakes L into every offset; L is
unmeasured, rig-dependent, and chip-dependent — and it shifted both of today's swept
windows off target. The fix is a one-wire re-anchor, after which the expected window is
~192 µs after the anchor ± ~500 ns, a sweep of ~1,000 shots — not a 21,000-count hunt.

---

## 1. Side-by-side

| | Grand/Wouters (F2 VFI, REcon 2026) | mkesenheimer (F205, findus/Pico Glitcher) | Us today |
|---|---|---|---|
| Glitch timer | CW **Husky**, clkgen 200 MHz, glitch clk `pll` | RP2040 **PIO** (ns resolution) | CW-**Lite**, clkgen 100 MHz |
| **Trigger anchor** | NRST/power trace → **SAD pattern match** on a characterized mid-boot point (200-sample reference, threshold 60) | **VCAP rising edge** on EXT1, adjustable **Schmitt trigger**, threshold calibrated once | **VDD rise** (tio3) |
| Glitch delay from anchor | ext_offset 1000–2000 (narrow, characterized) | **188.9–189.5 µs default**; found 191.75–197.16 µs across 4 chips | blind: 19200 / 133000 / proposed 19k–40k |
| Glitch shape | LP-MOSFET out through **SLP-10.7+ low-pass filter** onto VCAP; "width" = repeat 60–100 | Mux → GND, **100–150 ns**, TS3A4751 (~1 Ω, <5 ns) | Mux → GND via SELECT, 20–380 ns, ~30 Ω total path |
| VCAP supply during stage-1 | chip's own LDO (no external feed on F2 rig) | chip's own LDO — mux initial state **floating** (VI2); 1.2 V feed only in stage-2 | external 1.19 V feed via mux + 10 Ω, Pico AUTO gates EN |
| Power-off dwell per shot | **1.5 ms** (`sleep(0.0015)`) | ~50 ms | 100–200 ms |
| Per-shot choreography | arm → pwr off → 1.5 ms → pwr on → capture → JTAG check | disable_vtarget → arm → enable_vtarget → block → UART check | pwr off → dwell → arm → pwr on → capture → SWD check |
| Oracle | raw JTAG IDCODE + `jlink.connect('STM32F205RG')` | **bootloader UART sync ACK** (0x7F → 0x79) | SWD ST-Link, `rdp==0xff` |
| Sweep style | random (offset, width) within a narrow characterized box | random delay within a ~600 ns band | grid sweep over huge ext ranges |
| BOOT0 | `io.pdic = True` (CW308) | reset into bootloader | tio1 high |
| Discipline | every experiment logged/plotted; 50+ F2 samples, "100+ million total glitches", 100% success | every shot into a database, parameter-space plots | text logs, not plottable |

Notes on the table:

- Grand's F2 **VFI** rig is the Husky + LPF photo in the slides; their MAX4619 board is
  the F4 VFI path. For F2 their primary downgrade method is EMFI (ChipSHOUTER + CNC),
  where — per the slides — "probe location and voltage are important, **offset from
  trigger is not**", and it's "very early, likely before the ROM bootloader even starts."
- Their MAX4619 adapter README: "The default configuration expects a **crowbar output
  (active low)** on the Glitch In SMA connector… In order to use a logic level signal
  (active high)… remove R4 and swap the values of V_normal and V_glitch." Our rig
  (active-high `enable_only` driving SELECT, V_normal = 1.19 V on X1, V_glitch = GND on
  X0) is equivalent to their R4-removed configuration. **Our injector class is
  published-and-endorsed.**
- mkesenheimer's stage-1 does **not** feed VCAP externally: the script comments say
  "VI2 must not be connected, leave floating for voltage measuring with EXT1 input" and
  `change_config_and_reset("mux_vinit", "VI2")` — the mux idles into a floating pin
  (chip LDO supplies the core), and the mux only injects the GND dip. The 1.2 V feed
  (VI1) appears in **stage-2** (`arm_multiplexing(..., "VI1")`, "initial voltage is
  VI1 = 1.2V").

---

## 2. The window physics (three independent measurements agree)

The F2 RDP2→RDP1 downgrade event lands a fixed delay after the **core supply rises**:

| Source | Window after VCAP rise |
|---|---|
| mkesenheimer script defaults (`--delay 188_900 189_500`) | 188.9–189.5 µs |
| mkesenheimer found params, 4 chips (t1–t4) | 191.75, 192.14, 193.04, 196.57–197.16 µs |
| mkesenheimer README prose | "approximately 180µs after the V_CAP line rises" |
| Our old pinhole window (ext 19200–19450, measured in an earlier trigger configuration) | 192.0–194.5 µs |

Cluster: **~188–197 µs after VCAP-rise**, with a per-chip spread of ~5 µs — each chip
needs its own ~200–700 ns-wide sub-window (his t3 window is 700 ns total). At our
10 ns/count that's **20–70 counts wide**.

Also from mkesenheimer's README, the reason none of this transfers to a VDD anchor:
"the voltage output on the VCAP line is **delayed approximately 150ms** after the device
is powered on" (his rig). Ours was ~1.1 ms (LDO soft-start, crowbar era) and is an
unmeasured µs-scale value in the fed rig. L varies by rig AND by chip — both published
designs are structured so L never enters the timing math.

---

## 3. Why both of today's windows missed — the L arithmetic

With a VDD-rise anchor, the actual VCAP-relative delay of each shot is `ext·10ns − L`:

```
   VDD rise (tio3 trigger, t=0)
      │
      │◄── L (unmeasured: Pico reaction + RC, µs-scale in fed rig)
      │
      ▼
   VCAP rises
      │
      │◄── ~192 µs  ──  THE WINDOW (three sources agree)
      ▼
   option bytes / RDP read  ← glitch must land here
```

- **Pinhole 19200–19450** → fired at (192−L) µs after VCAP-rise → **L µs too early**.
- **133k window** → fired at (1331−L) µs after VCAP-rise → **~1.1 ms too late** (that
  number was solved for the LDO-only crowbar rig, where L ≈ 1139 µs; FINDINGS:
  "ext~133100 (~192us after reset-release/VCAP-up)").
- The real window sits at ext ≈ **19200 + L·100** — in the unswept gap just above
  19450 (if L is single-digit µs, just a few hundred counts past the pinhole's edge).

The "real window is in the untested middle" conclusion from today is directionally
right, but the research says the robust resolution is **not** a wider bracket — it's
removing L from the equation by re-anchoring.

---

## 4. Load-bearing facts from the sources

1. **Nobody anchors on VDD-rise.** mkesenheimer triggers on the VCAP rising edge
   (Schmitt on EXT1); Grand pattern-matches a stable point in the NRST/power trace
   (SAD). The window-hunting problem we fought today does not exist in either design.
2. **L is a documented landmine.** 150 ms on his rig, ~1.1 ms on our crowbar rig, µs-ish
   in the fed rig. Rig- and chip-dependent — never anchored on.
3. **Windows are hundreds of ns wide, per-chip.** His four chips: 160–700 ns windows,
   5.4 µs spread between them. A coarse stride (our proposed step 25 = 250 ns) can hop
   an entire window.
4. **"Offset-independent" is an EMFI-only finding.** The slides say it for the F2 *EMFI*
   downgrade; their own VFI takeaways say the opposite: "Requires **stable triggering
   and a precise offset**… We used our custom MAX4619 board." PLAN_two_driver_mux.md's
   "sweep DEPTH, not offset — coarse ext_offset is fine" imported the wrong slide into
   a VFI rig.
5. **Our injector and oracle are sound; the depth-11 fears are probe-damped.** The dip
   floors that made depth ~11 look weak (0.54 V at repeat 12, 2026-11-29 scope runs)
   were measured **with the probe on VCAP** — our own FINDINGS: "a probe there
   (~15–20 pF) damps the glitch." Unloaded, depth 11–15 is plausibly effective.
   (Caveat: at ~30 Ω our dip path is ~30× weaker than his ~1 Ω TS3A4751 — keep depths
   25–36 in the sweep regardless.)

---

## 5. Discrepancies vs. our current assumptions (do not re-import these)

- **"Depth 11 is the proven depth"** — proven for the *direct crowbar* (a hard
  low-impedance short), not for the mux dip. The mux's own measured floors:
  0.54 V @ 12, 0.02 V @ 30 (probe-damped). Treat depth as an open sweep variable, and
  note the asymmetry: too-deep costs one shot (each shot starts with a clean POR),
  too-shallow wastes a whole run silently.
- **"Sharp 5 V dip"** — nothing in this rig produces 5 V anywhere; mux V+ is Pico 3V3,
  measured floors 0.54/0.02 V. Scrub from the model.
- **"trig = N/N proves the glitch fires"** — it proves only the tio3 VDD-rise anchor
  fired. Whether SMA→SELECT→VCAP actually dips in the current post-rewire config has
  never been observed in-sequence (last verified pre-AUTO; SMA jack is a flagged
  crack-suspect). One `combined_dip_scope.py` shot (CH2/VDD-anchored, sidesteps the
  finicky VCAP-rise triggering) closes this hole.
- **"19200 and 133000 are competing windows"** — they are the *same* window seen from
  different anchors with different L (see §3).

---

## 6. Recommendations (priority order)

1. **Re-anchor tio3 from the VDD rail to the feed-restore event — the Pico's EN line
   (GP14).** One wire. EN is a clean 3.3 V digital edge (no CMOS-threshold problem,
   which is why a bare tio on the 1.2 V VCAP node is unreliable), and its falling edge
   (feed restore) leads VCAP-rise by only the stable sub-µs RC charge. Then:
   **sweep ext ≈ 19200 ± 500 counts, step 1–2, DEPTHS 11–30** — ~1,000 shots, minutes
   not hours. The ±500 is justified by mkesenheimer's 4-chip spread (191.75–197.16 µs
   ⇒ our 19200 counts sits mid-cluster).
   - Fancier, more faithful option: a Schmitt trigger on VCAP feeding tio3 — exactly
     his EXT1 design; the bare Pico could even provide it.
2. **If staying VDD-anchored:** measure L once (one `combined_dip_scope.py` capture,
   CH1=VCAP/CH2=VDD, read the rise offset from the screen), then sweep
   `19200 + L·100 ± 300` at step 1. Works, but it's the fragile path both papers design
   away from — L drifts with wiring/temperature/chip.
3. **Before any sweep, one 60-second dip-verification shot** (see §5, bullet 3). If the
   dip is electrically dead, every sweep is firing blanks.
4. **If the re-anchored sweep still fails:** align stage-1 with mkesenheimer — float the
   mux during stage-1 (LDO supplies the core, no external feed), use the feed only for
   stage-2. Our fed stage-1 is a deviation from his recipe; it produces deep-enough dips
   (0.02 V @ 30) but is the next variable to eliminate.
5. **Stage-2 (already proven on this bench, 2026-11-03), for reference:** his band is
   105.45–105.8 µs after the readmem command, length 10–30 ns; "A shorter glitch length
   proved to be better in this case as it seems to be less invasive."
6. **Logging discipline both papers share and we lack:** per-shot CSV
   (`ext, depth, rdp, trig`) → parameter-space plots. Text logs can't be plotted;
   we're flying without the one visualization both researchers call essential
   ("2000+ images/plots").
7. **Reserve paths** (unchanged): direct crowbar positive control (needs feed held off —
   Pico MANUAL, EN high — `glitch_hp=True`, rep 11, ext ~133k, i.e. the 2026-11-26 rig,
   not just moving the SMA); full Pico Glitcher adoption (mkesenheimer's rig handles
   power, feed, mux, trigger and timing in one PIO — the complete escape from CW+bench
   fragility).

---

## 7. Tooling caveats (current `combined_downgrade.py`, as of this writing)

- **`EXT_STEP` is dead config** — read from env, never used; the sweep always steps 1.
  A command with `EXT_STEP=25 EXT_MIN=19000 EXT_MAX=40000 SHOTS_PER=2520` actually fires
  ext 19000–21519, single pass — while the log header still prints "ext 19000-40000".
  Fix or account for it before interpreting any "wide scan" log.
- `MAXSHOTS` is not enforced in `sweep()` (total = `len(DEPTHS) × SHOTS_PER`).
- Exit code is 0 whether the sweep lands or not.
- Depth 9–13 was never swept at the old pinhole (2–8 and 14–38 were) — a blind spot
  only if the window turns out to be inside it.

---

## 8. Bottom line

Our two-driver mux rig is a legitimate hybrid of both published designs: the injection
topology matches Grand's own MAX4619 adapter, the feed/mux concept matches mkesenheimer,
and the SWD oracle is equivalent to Grand's JTAG one. The single structural deviation is
the VDD-rise anchor — and today's ~7,000 wasted shots are almost entirely that one
wire's fault. Re-anchor to the feed-restore/VCAP event, re-run the small sweep at
~19200 ± 500, and the rig should be operating inside the published parameter space
instead of hunting for it.
