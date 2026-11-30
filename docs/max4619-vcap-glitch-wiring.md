# MAX4619 VCAP Glitch Injector — Bare-Chip Wiring (SHELVED, revisit later)

Status: **parked 2026-11-23.** Worked out the full bare-IC build, then shelved it —
it was blocking on an always-on V+ rail the rig can't supply, and it does **not**
address the current real blocker (stage2 silent on BOOT0-low NRST, a software/boot
sequencing problem). Pick this up only if the downgrade needs finer injection control.
When we do, the 5 V problem is solved in two minutes with a USB charger (see below).

## What it is / why

MAX4619 = triple SPDT analog switch (we use ONE channel, "X"). It replaces the bare
CW crowbar on VCAP with a **mux between two voltages**:

- **X1 = VNORMAL** (held core level, ~1.19 V) — connected to VCAP in idle.
- **X0 = VGLITCH** (dip level) — connected to VCAP during the glitch window.
- **X  = common** — the wire to VCAP (pin 31).
- **A = select**, driven by the CW Glitch SMA (open-drain, active low):
  - A HIGH (idle, held by pull-up) -> X<->X1 (VNORMAL, held)
  - A LOW  (CW crowbar fires)      -> X<->X0 (VGLITCH, dip)

Advantage over the plain crowbar: it **holds VCAP between glitches without the stiff
source fighting the crowbar** (the external-PSU-through-10Ω setup fights it; the mux
disconnects the hold during the dip). That is the *only* real win — injection quality,
not SRAM-hold (the NRST pivot already removes the SRAM-hold need) and not glitch-2
(Grand uses no read-time glitch). So this is a refinement, not on the critical path.

## Pinout + connections (16-pin, notch up between 16 and 1)

```
          ___ ___
   Y1  1 |   U   | 16  V+    -> ALWAYS-ON 5V (USB), 0.1uF pin16->GND at the chip
   Y0  2 |       | 15  Y     -> leave open
   Z1  3 |       | 14  X     -> COM: 10Ω -> VCAP (pin 31)      *** OUTPUT ***
   Z   4 |       | 13  X1    -> VNORMAL  (~1.19 V, bench PSU)
   Z0  5 |       | 12  X0    -> VGLITCH  (start = GND; later a tunable dip source)
   EN  6 |       | 11  A     -> CW Glitch SMA center + 1k pull-up to V+
   NC  7 |       | 10  B     -> GND
   GND 8 |_______|  9  C     -> GND
```

| Pin | Name | Connect to |
|-----|------|------------|
| 16  | V+   | **always-on 5 V** (USB charger/port), + 0.1 µF to GND at the chip |
| 8   | GND  | common ground (CW pin 2 or 19, PSU return, target GND) |
| 6   | EN   | GND (keeps the switch enabled) |
| 11  | A    | CW **Glitch SMA** center; **1 kΩ pull-up to V+** |
| 13  | X1   | **VNORMAL** ~1.19 V (bench PSU) + 1 µF/0.1 µF to GND |
| 12  | X0   | **VGLITCH**: tie to **GND** to start (hard crowbar); later a trimmed dip |
| 14  | X    | COM -> **10 Ω -> VCAP pin 31** |
| 9   | C    | GND |
| 10  | B    | GND |
| 1,2,3,5 | Y1,Y0,Z1,Z0 | GND (unused channel inputs tied off) |
| 4,7,15  | Z,NC,Y      | leave open |

## Power sourcing — the gotcha that shelved this

**V+ MUST be always-on** (independent of `io.target_pwr`). The mux has to stay powered
while target power is cut, or the VNORMAL hold dies at the exact moment it's needed.

Sources investigated 2026-11-23:
- **CW pins 1/20 ("5 V", VUSB):** *Not connected on the CW-Lite* — wired only on the
  CW-Pro. Reads 0 V. Dead pad. (NewAE 20-pin connector docs.)
- **CW pins 3/18 (3.3 V):** real, but **switched by `io.target_pwr`** → collapses during
  the power-gap. Unusable for V+. (Fine as GND source: pins 2/17/19.)
- **ST-Link VDD:** read **~0.9 V** standalone → not a driven supply on this unit. Unusable.
- **ST-Link VAPP:** target-voltage *sense* input, not a supply. Do not use.
- **USB 5 V (charger / computer port / power bank):** ✅ always-on, plenty for V+ (chip
  draws µA; the VCAP fight current comes from VNORMAL, not V+). **This is the answer.**
- **Bench-PSU 2nd channel (3.3–5 V):** ✅ if the supply is multi-output.

Lower V+ (3.3–4 V) is in spec (MAX4619 = 2–5.5 V) and works; only tradeoff is higher
switch Ron → a slightly softer crowbar. 5 V = sharpest glitch.

## Rails needed (summary)
- **V+**: always-on 5 V (USB). Pull-up A → same rail.
- **VNORMAL**: bench PSU 1.19 V (≈40 mA fight current; low-impedance source required).
- **VGLITCH**: GND to start; a trimpot-off-5V + cap, or 2nd PSU channel, for a soft dip.

## Bring-up (target NOT connected until step 7)
1. Seat chip, shortest possible leads (breadboard parasitics blunt the edge — move to
   protoboard/dead-bug if the downgrade won't land).
2. V+ (pin16, 0.1µF→GND), GND rail (pin8). Tie EN/B/C and Y0/Y1/Z0/Z1 to GND.
3. Power V+ only: meter pin16 = 5 V, pin8 = 0 V.
4. VNORMAL → X1 (13): meter = 1.19 V. VGLITCH: X0 (12) → GND.
5. CW Glitch SMA → A (11); 1 kΩ A→V+. CW idle: meter A ≈ V+ (pulled up).
6. **Function check at X (14):** idle ≈ 1.19 V (X↔X1). Force CW glitch low (or ground A
   by hand): X snaps to ≈ 0 V (X↔X0=GND). Proves the switch works.
7. Only now: X (14) → 10 Ω → VCAP pin 31. Power target VDD (via `io.target_pwr`),
   confirm normal boot with VCAP ~1.19 V before arming any glitch.

## CW config (unchanged from the crowbar rig)
`output='enable_only'`, `glitch_lp=True`, `glitch_hp=False`, trigger `tio3`,
clkgen 100 MHz set FIRST. CW now drives the adapter's select instead of VCAP directly.

## Reference
- Grand MAX4619 adapter: `docs/archive/stm32-fault-injection/hardware/max4619-fault-injection-adapter/`
  (schematic shows the same single-X-channel wiring, LT3082 pots for VNORMAL/VGLITCH,
  R4 100 Ω pull-up, EN→GND).
- CW 20-pin pinout: https://chipwhisperer.readthedocs.io/en/latest/Capture/20-pin-connector.html
