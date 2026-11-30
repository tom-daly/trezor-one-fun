# Overnight run — 2026-11-30 (01:07–04:29 EST)

> **CORRECTION (post-review).** The "Conclusion: need a cap" below is OVERCLAIMED and
> superseded. What the run actually shows: *nothing lands at 220–360 µs on a 66%-firing
> nRST anchor* — not a method verdict. Three holes: (1) the window's +287 µs provenance
> was the boot-dip that Exp-1 showed is noise; (2) anchor fired only ~66–73% (state
> attempted-vs-fired); (3) the oracle guard never fired, so this CANNOT distinguish
> "wrong window" from "chip never rebooted" — and whether the feed-held blip even PORs
> (VDD sags only ~0.9 V) is UNTESTED and is the real gating unknown. Also: a *permanent*
> cap breaks stage-1 (caps damp the crowbar, FINDINGS 11-28) — the cap is for the blip
> phase only. Next step = two 5-min scope captures (POR-verify; crowbar-with-cap), not a
> sweep or a hardware commitment. See FINDINGS 2026-11-30 (cont).

**Goal:** make the **re-glitch (Grand's downgrade2)** land with the feed HELD, using only
software (no hardware change), by finding a usable trigger anchor. Two experiments.

**Background / why this was needed:** The downgrade (stage 1) works perfectly on the new
Siglent TRIG OUT → tio3 anchor (VCAP@0.6V rising, ext ~20226, 100% trigger, lands in ~500
shots). The re-glitch must fire during a power blip while the feed is HELD so the SRAM payload
survives — but a held active feed pins VCAP flat, so there is **no VCAP-rise edge** to anchor on.
The crowbar itself works fine feed-held (dips VCAP to −0.24 V), so this is purely an **anchor**
problem, not a glitch problem.

---

## Experiment 1 — VCAP reboot-dip anchor (bring-up only) → DEAD

Idea: the chip draws current when it boots, dipping VCAP ~48 mV at ~+287 µs after nRST. If the
scope could trigger on that dip, it'd be a tight anchor right at the OBL.

- **Script:** `vcapdip_bringup.py`
- **Config:** Siglent C1 (VCAP) **falling** trigger @ **1.16 V**, C1 VDIV 20 mV (zoomed), feed HELD,
  blip 5 ms; armed *during* the stable VDD-off window (so the LDO→feed handoff dip is past and the
  reboot dip is the first falling edge).
- **Result:** triggered **12/12**, BUT the screenshot (`2026-11-30_vcapdip.png`) shows VCAP is just
  **~25 mV of noise with no distinct dip** — the 48 mV "dip" is within the noise floor. The 12/12 are
  **noise triggers** (random timing), not a real edge. **Not a usable anchor. Not hammered.**

## Experiment 2 — nRST anchor exhaust → DEFINITIVELY NEGATIVE

Idea: nRST rises with VDD on the power blip; anchor on nRST@1.5 V (C2). Known risk: nRST@1.5 V is
~287 µs upstream on a slow RC pull-up ramp, decoupled from the power-up that drives OBL → jitter.
This run was to *prove* whether it can ever land.

- **Scripts:** `retune_reglitch.py` (hammer mode, **verified oracle**) driven by an orchestrator
  (`overnight_nrst.sh`, was in scratchpad — logic preserved below).
- **Per-run config:** feed HELD, Siglent nRST anchor (C2 rising @ 1.5 V), window **ext 22000–36000
  step 50** (281 pts), **cycle-hammer MAXSHOTS=8000** per blip, 90-min timeout each.
- **Verified oracle (false-positive guard):** on any provisional RDP1, it detaches SWD, does a
  **no-glitch control blip**, and only reports a land if the control confirms the chip reverts to
  RDP2 (hard-stops with `FALSE-POSITIVE GUARD` if a no-glitch blip stays RDP1). So no stale-RDP1
  can be mistaken for a re-downgrade.
- **Blips swept:** 3, 5, 1.5, 10 ms.

### Results

| blip | glitches fired | result |
|---|---|---|
| 3 ms | 5284 | NO land |
| 5 ms | 5428 | NO land |
| 1.5 ms | 5209 | NO land |
| 10 ms | 5868 | NO land |
| **total** | **~21,789** | **0 re-downgrades** |

`RESULT: no-land`. (Downgrade, for reference, lands in ~500 glitches on the VCAP anchor.)

---

## Conclusion

Both software anchor paths are exhausted. The re-glitch needs a **tight VCAP-rise edge**, which an
active voltage feed cannot provide (it holds VCAP flat). Only a **cap on VCAP** gives both the SRAM
retention *and* the VCAP dip/recover edge — which is exactly why Joe's board has caps there.

**Next (hardware, with user):** add a cap on VCAP. Then the re-glitch reuses the **same VCAP@0.6 V
anchor and ext ~20226 as the downgrade** (already working at 100% trigger rate), so it should fall
into place quickly once the edge is restored.

## Artifacts
- `2026-11-30_overnight_summary.txt` — per-blip one-liners + RESULT
- `2026-11-30_nrst_blip{3,5,1.5,10}.log` — full per-run logs
- `2026-11-30_vcapdip.png` — exp-1 screenshot (VCAP = noise, no dip)
- Scripts in `storage-sim/`: `vcapdip_bringup.py`, `retune_reglitch.py`; Siglent helpers in
  `fpb_jg_dump.py` (`sig_anchor`/`sig_arm`, `USE_SIGLENT`).

### Orchestrator logic (overnight_nrst.sh — scratchpad, now gone)
```bash
for BLIP in 3 5 1.5 10; do
  EMIN=22000 EMAX=36000 STEP=50 MAXSHOTS=8000 BLIP_MS=$BLIP \
    timeout 5400 python retune_reglitch.py > nrst_blip${BLIP}.log 2>&1
  grep -q 'RE-DOWNGRADE LANDED'  nrst_blip${BLIP}.log && break   # stop on land
  grep -q 'FALSE-POSITIVE GUARD' nrst_blip${BLIP}.log && break   # stop to investigate
done
```
