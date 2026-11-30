# PROJECT MAP — Trezor One RDP1 glitch campaign

Index of what this project is, where everything lives, and the lessons paid for in bench time.
**Keep this maintained as we go** (see CLAUDE.md "LIVING DOCS"). Last updated **2026-11-30 13:40**.
The status block below is a snapshot — refresh it from `storage-sim/FINDINGS.md` "CURRENT STATE OF
KNOWLEDGE" whenever the blocker moves.

---

## What we are working toward
Recover the seed from the **owner's own locked Trezor One** (PIN lost) by dumping its flash,
legitimately. Rehearsal is done on a **practice board** (`storage-sim/known-answer.json`) with
known PIN/UID/salt before the live device.

**Current method:** Joe Grand's **RDP2→RDP1 downgrade + SRAM-payload flash dump**, on the
**Siglent TRIG OUT → tio3** hardware anchor rig (replaces the CW-Lite's missing SAD trigger).
- **Downgrade (RDP2→RDP1): WORKING** — VCAP@0.6 V anchor, window 19700–20500 (landed at ext 20100,
  20219, ~20226), ~500 shots to a land.
- **CURRENT BLOCKER: the re-glitch (Grand's downgrade-2)** — re-downgrade during a feed-held power
  blip so the SRAM payload survives.
  - **Anchor finding (measured in the power-on boot):** the nRST@1.5 V level every re-glitch run
    used sits ~33 µs *behind* the option-byte load, so the ~32,000 null shots at REPEAT 11 and 30
    were aimed too late to tell us anything. An early anchor, **nRST@0.5 V**, lands the downgrade
    (control: ext 13821).
  - **A feed-held land on the early anchor is not verified yet.** Run C1 is inconclusive: its one
    land came while the Pico sat in BOOTSEL, so the feed and BOOT0 were undefined.
  - **Plan in progress:** `storage-sim/PLAN_to_first_dump.md` — six steps, one at a time, your go
    at each gate. Steps 0–1 done; step 2 (baseline + BOOT1 truth table) is next.
- **Fallback**, proven on an already-RDP1 chip but not rehearsed here (the practice chip is at
  RDP2): the per-byte UART-crowbar Read Memory bypass,
  `storage-sim/rdp1_glitch_campaign_full_mem_dump.py`. It assumes a different wiring (tio3 =
  UART-tap trigger, tio1 = BOOT0).
- **Full current status → `storage-sim/FINDINGS.md` "CURRENT STATE OF KNOWLEDGE".**

## Start here (new-agent reading order)
1. **`CLAUDE.md`** — governance: the "scientific experiment" principle, mandatory-doc rules, rig/safety basics.
2. **`storage-sim/wiring-current.md`** — the LIVE wiring + full hardware inventory. (Do NOT trust `rig.md`'s tio map — it's stale.)
3. **`storage-sim/known-answer.json`** — the practice board's expected PIN/UID/salt. Nothing checks the chip against it (see Safety): make sure by eye that the practice board is the one on the bench.
4. **`storage-sim/FINDINGS.md`** — the golden bible: read the top **CURRENT STATE OF KNOWLEDGE**, then the most recent dated entries. Don't read all ~6000 lines.
5. The working scripts below.

## Living docs (maintained EVERY session)
| File | Role |
|---|---|
| `CLAUDE.md` | governance, principles, safety, doc-maintenance rules |
| `PROJECT.md` (this) | project map / index |
| `storage-sim/wiring-current.md` | **authoritative** live wiring + hardware inventory |
| `storage-sim/FINDINGS.md` | golden bible: chronological log + top CURRENT-STATE summary |
| `storage-sim/PLAN_to_first_dump.md` | **the approved plan** to a verified practice-chip dump: steps, gates, status table, step log |
| `storage-sim/rig.md` | historical rig ref — **TIO map STALE** (banner-flagged), defer to wiring-current |
| `storage-sim/SIGLENT_TRIGOUT_ANCHOR.md` | design note for the current TRIG OUT anchor (2026-11-29); its offsets predate the 11-30 land |
| `storage-sim/APPROACH_ANALYSIS.md` | our rig vs the published approaches (2026-11-29); its status notes describe the mux-injector rig, since abandoned |
| `storage-sim/PLAN_two_driver_mux.md` | two-driver mux-injector plan (2026-11-29) — **superseded**: the mux is now only the 1.19 V feed gate, the CW crowbar injects directly |
| `storage-sim/README.md` | 2026-10-30 overview of the per-byte (now fallback) method — wiring/params stale, banner-flagged |
| `docs/RECOVERY_PLAN.md` | plan as of 2026-10-30/31 — **not maintained**; superseded by FINDINGS CURRENT STATE |
| `docs/archive/` | frozen copies of the published methods (Grand/Wouters REcon 2026; mkesenheimer incl. `kesenheimer-README_FLASH_DUMP.md`) |

## Current working files (scripts)
| File | Role |
|---|---|
| `storage-sim/fpb_jg_dump.py` | **the main Grand chain**: downgrade → load payload → re-glitch → UART dump. Houses `sig_anchor`/`sig_arm` (Siglent anchor), `land_rdp1` (verified), `feed`/`boot0` (Pico), USE_SIGLENT/USE_FEED. Uses `serialfind.py`, `bin/payload_f2.bin`, the venv `swd` lib. **No practice guard** (see Safety). |
| `storage-sim/retune_reglitch.py` | re-glitch locate/hammer (feed HELD, nRST anchor, **verified oracle** w/ no-glitch control). Does not set BOOT0. |
| `storage-sim/retune_por.py` | downgrade window sweep (VCAP anchor, POR reboot) |
| `storage-sim/test_downgrade.py` | standalone `land_rdp1` run (downgrade only) |
| `storage-sim/jitter_measure.py` | anchor-jitter measurement (proved nRST anchor tight, on blips that trigger) |
| `storage-sim/capture_por.py` | scope the feed-held blip (nRST/VCAP reset shape) |
| `storage-sim/por_reload_test.py` | ground-truth: does the feed-held blip reload the OBL (reboot)? — **yes** (FINDINGS 2026-11-30) |
| `storage-sim/reglitch_early.py` | **re-glitch on the early nRST@0.5 V anchor** (`MODE=por` control / `MODE=blip`); Pico-state guard; `HAMAFTER` land-rate hammer |
| `storage-sim/bootframe_por.py` | scope-only: where nRST sits when VCAP comes up (the measurement behind the anchor finding) |
| `storage-sim/trig_miss_diag.py` | scope-only: does the scope itself miss triggers (it does not) |
| `storage-sim/reglitch_scope.py`, `vcapdip_bringup.py`, `vcap_anchor_check.py`, `trigout_test.py`, `retune_measure.py` | 11-29/30 bring-up and scope checks for the TRIG OUT anchor |
| `storage-sim/sram_remanence_test.py`, `downgrade_verify.py` | 11-29 checks: do SRAM and RDP1 survive the feed-held blip; short direct-crowbar downgrade burst |
| `storage-sim/uart_rdp0_test.py`, `glitch1_bootloader.py`, `uart_dump.py` | **house bootloader/UART code — REUSE these** (sync_bootloader, Get-ID, Read Memory) |
| `storage-sim/uart_oracle_downgrade.py` | **PARKED side quest** (prove glitch→UART not SWD). Needs the house-script oracle fixes before running. |
| `scope/scope.py` + the `siglent-scope` skill | Siglent SCPI helpers — the scope is the trigger anchor now, not just a meter |
| `/home/tdaly/en_driver/main.c` | Pico RP2040 firmware: GP14=mux EN, GP12=BOOT0, GP15=VDD-sense, GP13=TRIG, GP25=LED |
| `storage-sim/glitch-results/` | run logs, scope screenshots, dated reports (e.g. `2026-11-30_OVERNIGHT_REPORT.md`); `live.log` feeds the on-screen window |

**Parked / superseded — don't run without a reason from FINDINGS:**
- The mux-as-**injector** campaign (`combined_downgrade.py`, `campaign_runner.sh`, `run_mux_land.py`,
  `fire_mux_test.py`, the `tio4_*` / `scope_*` EN-gating checks): the MAX4619 is too weak to crowbar
  (FINDINGS 2026-11-26); it is now only the feed gate.
- `retune_sweep.py`: the nRST-pulse downgrade question — answered, 0 RDP1 across 0–80000.
- The fallback driver and its `loop_*.sh` runners: see "Fallback" above.
- Everything else in `storage-sim/` is from earlier phases — read its docstring and the FINDINGS
  entry that introduced it first.

## Lesson files (hard-won — read before repeating old pain)
- **`CLAUDE.md` → "This is a scientific experiment"** — proof not inference; the rig can be changed/expanded.
- **Claude Code memory — NOT auto-loaded from this directory.** The bench lessons live under
  `~/.claude/projects/-home-tdaly-chipwhisperer/memory/` (index = `MEMORY.md`); a session started in
  `/home/tdaly/trezor-btc` loads only the self-recovery context, so read these by path:
  - `siglent-trigout-anchor.md` — the TRIG OUT anchor rig; TRLV must be channel-explicit + read back; re-glitch status defers to FINDINGS.
  - `review-before-run.md` — review every script (incl. your own) before running; watch the oracle.
  - `live-log-window.md` — one xterm + `-hold` on a fixed live.log, not gnome-terminal; never a self-matching pkill/pgrep.
  - `scope-frame-tight.md` — frame Siglent captures tight (wide timebases read as flat).
  - `mux-gating-resume.md` — Pico `en_driver` firmware facts; its "resume here" steps are done.
  - `pico-sdk-tinyusb-path.md` — build Pico firmware against `/home/tdaly/rp2040/pico-sdk`.
- **Core method rules** (also in FINDINGS CURRENT STATE): measure don't infer · review before run · verify
  claims against the CURRENT rig · locate a window by LANDING before hammering · a cause ruled out
  narrows the list, it is not a result · reuse house scripts · verify the precondition (does it
  reboot?) before concluding · never reset the Pico or enter BOOTSEL while a run is live.

## Safety / constraints (non-negotiable)
- **Practice board only until proven — and the working chain is NOT guarded.** `G_PRACTICE_BOARD` is
  enforced only by the chip-modifying tools (`wipe_chip.py`, `set_rdp0/1/2.py`, `plant_storage.py`,
  `erase_storage.py`, `validate_auto_bss.py`, via `_practice_guard.py`); `G1_ALLOW_FW_BOOT` only by
  `glitch1_rdp2_to_rdp1.py` / `glitch1_vcap_frame.py`. Nothing in the scripts listed above checks
  which chip is on the bench, and no script compares its UID to `known-answer.json`. That check is yours.
- **Firmware boot can WIPE the seed.** Step 5 of `fpb_jg_dump.py` drives BOOT0 LOW on purpose (flash
  boot, with the FPB expected to redirect into the payload) and then does not restore it: its
  `scope.io.tio1=True` "restore" lines are dead since tio1 was disconnected, so BOOT0 stays LOW after
  any run that reaches step 5 (derived from the code + `wiring-current.md`, not bench-checked).
  Harmless on the practice board. Before a real device is connected: re-assert `boot0(high=True)`,
  and fix those two lines.
- **Siglent scope:** one sanctioned probe on the glitch node — **CH1 on VCAP is the downgrade trigger
  tap**, and the downgrade is proven to land with it attached. No other probe load on the crowbar
  node during firing (it damps the injection). Open and unmeasured: whether CH1's load weakens the
  *re-glitch*, whose anchor is CH2/nRST.
- Owner's personal/project data never sent to external services.
