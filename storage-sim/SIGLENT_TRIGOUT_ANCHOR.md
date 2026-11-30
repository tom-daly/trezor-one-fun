# Siglent TRIG OUT → CW tio3 : the VCAP/nRST hardware anchor

**Date:** 2026-11-29
**Why:** We lack the CW-Lite SAD trigger that Joe Grand's method uses to lock the
glitch onto the boot waveform. Every run anchored on an `ext_offset` guess
(VDD-rise) has failed: downgrade lands (option-byte read is on the slow LDO ramp
at ext≈133k), but the **re-glitch never greets** — 133k window and the early
~19k window both swept 100%-triggered and silent (run1, run4, run5). The offset
between our VDD-rise anchor and the real option-byte-load instant jitters by the
LDO delay (L) + NRST RC, which is exactly what SAD removes.

**Fix:** Use the Siglent SDS1202X-E as the hardware edge-trigger generator. Its
analog comparator fires **TRIG OUT** (rear BNC) the instant the chosen signal
crosses a set level — a jitter-free hardware anchor, the poor-man's SAD. Route
TRIG OUT → **CW tio3** (the CW's external glitch trigger). The glitch then fires
at a small, *stable* `ext_offset` after the REAL edge, not a guessed one.

---

## 1. Which edge to anchor on

The glitch must land when the chip reloads option bytes, i.e. just after it comes
out of reset. The signal whose timing *gates* that is the **core supply (VCAP)**,
not VDD — VCAP lags VDD by the LDO delay L, and L is the jitter. So:

| Stage | Feed | What moves | **Anchor signal** | Siglent trigger |
|---|---|---|---|---|
| (1) Downgrade | CUT | VCAP ramps 0→1.2 V (clean POR) | **VCAP rising** | CH1 ↑ ~0.6 V |
| (4) Re-glitch | HELD | VCAP held ~1.16 V (no ramp!) | **nRST release** | CH1 ↑ ~1.5 V on nRST |

Key subtlety: with the feed HELD the core never browns out, so **VCAP has no
rising edge during the blip** — you cannot anchor the re-glitch on VCAP. Anchor
it on **nRST release** instead (this is literally Joe's choice — his SAD pattern
is on the nRST signal). To get a clean nRST-release edge in the blip loop we must
*drive the reset with nRST* rather than rely on the power blip:
assert nRST low → release → chip reboots/reloads option bytes → TRIG OUT fires on
the nRST rising edge → glitch fires ext_offset later. SRAM survives (VCAP held),
option bytes reload (reset happened) → re-downgrade + payload intact.

So the clean unified plan: **Siglent CH1 on nRST** as the trigger source (works
for the re-glitch, the hard part), and optionally **move CH1 to VCAP for the
standalone downgrade** if we want to re-anchor stage 1 too (stage 1 already works
on VDD-rise, so this is optional polish).

---

## 2. Wiring

```
                    ┌───────────────────────────┐
  target nRST ──────┤ Siglent CH1 (trigger src) │   (also keep a scope eye here)
  (chip pin 7,      │                           │
   = CW tio4)       │ Siglent CH2  ── VCAP      │   (monitor; optional)
                    │                           │
                    │   rear  TRIG OUT  BNC  ●──┼──────► CW  tio3   (glitch ext trig in)
                    └───────────────────────────┘
```

- **Siglent CH1 probe → nRST** (chip pin 7). This is the SAME node as CW `tio4`;
  tee it (probe clips on, CW keeps its line). Ground the probe at the chip.
- **Siglent rear TRIG OUT (BNC) → CW tio3.** BNC-to-jumper. This REPLACES the
  Pico GP13 TRIG feed-restore anchor on tio3 — unplug GP13 from tio3, plug TRIG
  OUT in. (Pico GP14 EN and GP12 BOOT0 stay exactly as they are.)
- **Check the TRIG OUT level/polarity first** (see §4). It should be a 0→~3.3 V
  rising pulse into the CW's high-Z input; if it idles high / pulses low, set the
  CW trigger edge to match (`scope.trigger.triggers='tio3'` + edge).
- CH2 → VCAP (the SMA-T node) is only for watching; not required for the anchor.

---

## 3. Siglent config (SCPI, via scope.py / vxi11 @ 10.11.13.220)

Trigger on nRST rising through 1.5 V, NORM so it re-arms every reboot:

```python
inst.write('C1:TRA ON'); inst.write('C1:VDIV 1V'); inst.write('C1:CPL D1M'); inst.write('C1:OFST -1.5V')
inst.write('C1:TRSL POS')                 # rising = reset RELEASE
inst.write('TRSE EDGE,SR,C1,HT,OFF')      # HT = rising on C1
inst.write('C1:TRLV 1.5V')                # CHANNEL-EXPLICIT (bare TRLV no-ops!) ...
print(inst.ask('C1:TRLV?'))               # ... and READ IT BACK (see siglent-scope skill)
inst.write('TDIV 200NS'); inst.write('TRMD NORM')
```

**Enabling TRIG OUT itself may be a front-panel menu, not SCPI** on this model:
`Utility → Output (Aux/Cal) → set to "Trigger Out"` (not Pass/Fail). Verify once
on the bench; the SCPI name if it exists is untested here.

Reminders from the siglent-scope skill (both already cost us a session):
- **`C1:TRLV` channel-explicit + read back** — bare `TRLV` silently stays at 0 V.
- Prefer **NORM + repeated events** over SINGLE for transient capture.

---

## 4. Bench bring-up (do this BEFORE wiring into the chain)

1. **Confirm TRIG OUT fires.** Scope on nRST (CH1), TRMD NORM, level 1.5 V.
   Power-cycle the target a few times; CH1 should show the nRST ramp and the scope
   should trigger each time. Put a second scope channel / the CW on the rear TRIG
   OUT and confirm a clean pulse per trigger; **note its amplitude and polarity.**
2. **Confirm the CW sees tio3.** With TRIG OUT → tio3, in Python:
   `scope.trigger.triggers='tio3'`, arm, cause a reboot, check the CW triggered
   (capture()==False). Flip edge if it triggers on the wrong slope.
3. **Find the new ext_offset.** This is now SMALL and STABLE (time from nRST
   release to option-byte load), not the 133k guess. Sweep a tight range, e.g.
   `G_EXT2_MIN/MAX` over ~0..5000 in steps, REPEAT=11, and watch for RDP1/greet.
   Because the anchor is jitter-free, the landing window should be a few hundred
   ns wide, not the ~0.4 ms smear we've been fighting.

---

## 5. fpb_jg_dump.py changes

- The glitch already uses `trigger_src='ext_single'`, `triggers='tio3'`. Feeding
  TRIG OUT into tio3 means **no code change to the trigger path** — the CW just
  anchors on the Siglent pulse instead of the Pico GP13 pulse.
- In the stage-4 blip loop, **drive the reset with nRST** so TRIG OUT has an edge:
  replace / augment the `target_pwr` blip with an nRST pulse while the feed stays
  HELD (VCAP up): `setattr(scope.io,NRST,'gpio_low'); sleep(short); setattr(...,'high_z')`.
  Keep `feed(cut=False)` (held) and `boot0(high=True)` as they are.
- Re-tune `G_EXT2_MIN/MAX` to the new small window from §4.3; `G_REPEAT2=11`.
- Everything else (payload load, SWD, FPB arm, stage-5 flash-boot, dump) is unchanged.

---

## 6. Why this is the principled move

We have now swept both candidate windows (133k and ~19k) at 100 % trigger with
zero greet. The payload silence is not a window we haven't tried — it's that our
anchor doesn't track the option-byte-load instant tightly enough. The Siglent
TRIG OUT gives us a hardware edge on the actual signal, which is the capability
(SAD) the method assumes and the CW-Lite lacks. This is the one remaining path
that doesn't reduce to more offset-guessing.
