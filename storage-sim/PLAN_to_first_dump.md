# PLAN — from the early anchor to a verified practice-chip dump

**Written:** 2026-11-30 (review session). **Approved by the owner 2026-11-30.**
Run ONE step at a time. Each gate is reported to the owner before the next step starts.
The status table and the step log are updated in the same session as each step.

## Starting point — what is measured and what is not
- **MEASURED:** the downgrade (RDP2→RDP1) lands in the power-on boot. VCAP@0.6 V anchor: ext
  20105–20126 (one outlier at 20490). nRST@0.5 V anchor: ext 13821 (one land, `reglitch_early.py MODE=por`).
- **MEASURED (power-on boot):** nRST is released 4 µs after VCAP comes up and reaches 1.5 V only at
  +235 µs; the option-byte load sits at +201..202 µs. So the nRST@1.5 V anchor every earlier
  re-glitch run used is ~33 µs BEHIND its target. **INFERRED** for the feed-held reboot — not
  measured there.
- **NOT VERIFIED:** any feed-held re-glitch land. Run C1 is inconclusive (its one land came while
  the Pico sat in BOOTSEL; FINDINGS "run C1 INCONCLUSIVE").
- **Hardware as of 2026-11-30 13:20:** BOOT0 = Pico GP12, BOOT1 = Pico GP13 (board jumper removed),
  UART bidirectional. Both bench checks verified by the owner.

## Target — corrected 2026-11-30 17:10 (owner)
**The chip on the bench is a REAL Trezor chip at RDP2, not the planted practice chip.** Until the
owner said so, this plan and most earlier notes assumed a practice board with `known-answer.json`.
What that changes:
- The bootloader and per-read Read Memory results from October were measured on a *stock* chip at
  RDP0/1. They prove the technique, not its behaviour on this chip.
- The gate "dump decrypts to `known-answer.json`" does not apply to this chip. A dump from it is
  checked with the device's own UID/OTP and a PIN brute-force.
- **The owner confirmed (17:25): this is their own device, not a donor. From here on every run
  is a real-device run.** Then (17:40): *"this is mine but it's a test chip. I have saved the real
  one once we perfect the approach."* So the bench chip is an RDP2 Trezor One chip owned by the
  owner and used for testing; the seed-bearing device is not on the bench. Steps with wipe risk
  are still rehearsed here as carefully as if it were.

## Steps and status

| # | Step | Passes when | Status |
|---|---|---|---|
| 0 | Housekeeping: log run C1 + early-anchor results, update living docs, commit | docs current, work committed, no secrets or screenshots staged | DONE 2026-11-30 13:40 |
| 1 | Bench checks (owner's hands): GP13 → pad 28 follows J/K; FTDI TX → PA10 connected | both follow / both connected | DONE 2026-11-30 ~13:20 (owner-verified) |
| 2 | Baseline downgrade + BOOT1 truth table | downgrade lands; truth table recorded | DONE 2026-11-30 13:36 — downgrade PASS (3 lands / 148 shots); **PB2-follows-GP13 FAIL**; bootloader path NOT tested |
| 3 | Feed-held re-glitch on the early anchor, verified conditions | a control-verified land + its land rate | DONE 2026-11-30 14:28 — **PASS: 7 verified lands**, window ext 15559–15743 (one outlier 15997), ~1.4 % per glitched shot in the cluster |
| 4 | Full chain on the practice chip | dump decrypts offline to `known-answer.json` | **BLOCKED ON THE STATE (not on a route).** 4a FAILED at the flash boot (16:16). Way 2 (stub → ROM → jump) CLOSED 21:18: the CPU's read of the system ROM from SRAM is refused. The glitched state opens SWD/SRAM but has never given flash or ROM data to any reader. Three open tests, see the step log 21:45 |
| 5 | Repeat three times, add guards, commit | three clean runs in a row | pending |
| 6 | Real device | separate go/no-go with the owner | not started |

## Step 2 — baseline and the BOOT1 truth table (rig, ~10 min)
Script to write and review first: `bootmode_probe.py` (measurement; only the downgrade glitch is fired).
1. Downgrade on the proven VCAP@0.6 V anchor (`land_rdp1`, REPEAT 11). **Gate:** lands in ~500 shots.
   If not, today's rewiring changed something — debug before going on.
2. At the land (SWD open at RDP1): read PB2 back with GP13 low, then high (`read_boot1`).
   **Gate:** PB2 follows GP13.
3. Chip behaving as RDP1, BOOT0 high:
   - BOOT1 low → reset → send `0x7F` on UART. **Expect:** `0x79` (system bootloader).
   - BOOT1 high + payload in SRAM → reset → send `0x55`. **Expect:** no ACK, "stage 1" greeting (SRAM boot).
4. Power cycle (chip back at RDP2), BOOT0 high, BOOT1 low then high → send `0x7F`. **Expect:** no ACK
   either way. This measures "BOOT1 is dead at RDP2" on our chip.
Record the results as a truth table in FINDINGS whatever the outcome.

## Step 3 — feed-held re-glitch on the early anchor (rig, 15 min; 40 if the wide locate is needed)
`reglitch_early.py MODE=blip LVL=0.5 REPEAT=11 BLIP_MS=5`, BOOT0 high, BOOT1 low, feed HELD. The
script aborts if the Pico's reported state changes.
1. Band A: `EMIN=13600 EMAX=14100 STEP=1 MAXSHOTS=1000 HAMAFTER=300`. The power-on-frame window
   mapped onto this anchor: the anchor fires 6440 ext later than the VCAP one (measured), so Step
   2's lands at 20149–20197 on VCAP sit at 13709–13757 here and the earlier outlier at 20490 at
   ~14050. (Was 13750–13870 — that would have cut off the lower half of the window.)
2. Band B: `EMIN=15550 EMAX=15750 STEP=1 MAXSHOTS=1000 HAMAFTER=300` (ext of C1's undefined land).
3. Only if both are empty: `EMIN=11800 EMAX=15800 STEP=2 MAXSHOTS=4000`.
**Gate:** a control-verified land and its land rate (lands / shots at that ext).
If the wide locate is also empty: STOP and bring the owner written options (CH1 lifted off VCAP,
crowbar width, VDD anchor). Do not pick one alone.

## Step 4 — full chain on the practice chip (rig, 30–60 min)
Apply the stage-4 rewrite to `fpb_jg_dump.py` after review: early anchor armed every shot, BOOT1
high wherever an SRAM boot is required, UART "stage 1" greeting AND the SWD check as outcomes,
no-glitch control, Pico-state guard, no BOOT0-low boot before stage 5.
Chain: downgrade → load payload → stage 1 → re-glitch at the step-3 ext until "stage 1" greets →
flash boot into stage 2 → dump → decrypt offline.
**Gate:** the dump decrypts to the known PIN and mnemonic.
**Known risk:** on 2026-11-15 and 11-28 stage 2 hard-faulted on flash reads after a downgrade.
Grand's second glitched boot is the proposed fix — this step tests it.

**4a (changed 14:35 after the window map): `chain_tail_test.py`.** The payload is kept OUT of
the blips, because a blip that does not land boots the firmware, which overwrites SRAM. Sequence:
confirmed RDP2 start → feed-held blip sweep with the SWD oracle until a land (15550–15760) → load
the payload over SWD → pin reset (SRAM boot, "stage 1") → FPB armed? → **one** BOOT0-low pin reset
(flash boot, "stage 2") → read 256 B at 0x08008000 → if good, dump every region to
`storage-sim/dumps/` (git-ignored). The BOOT0-low boot is attempted only if stage 1 greeted and
the FPB is armed; otherwise the real firmware would run. **Gate:** a flash read that returns data
with a valid CRC and the NRC2 marker.

**4a RESULT (2026-11-30 16:16) — gate FAILED at the flash boot.** Re-glitch landed (ext 15758),
payload loaded, stage 1 greeted, FPB armed; the BOOT0-low flash boot gave no stage 2. From the
payload source, stage 2 prints its greeting before touching flash, so it never ran. That is the
11-28 finding again: in the glitched state the CPU's own flash-boot fetch is masked, and a second
glitched boot does not clear it. Grand's route is blocked with our VCAP crowbar.

**4c (new direction): the system-bootloader route.** It has never actually been tried here: BOOT1
has never been low at the chip, so every "no bootloader" result so far was an SRAM boot. It needs
no flash-boot access, no SRAM retention and no FPB.
1. Fix the BOOT1 wire at the chip; rerun `bootmode_probe.py`. **Gate:** PB2 follows GP13, and the
   bootloader answers `0x7F` → `0x79` on a glitched boot.
2. Chain the downgrade with the per-read Read Memory glitch this project proved at genuine RDP1
   (2026-10-30): trigger on the host's UART edge, locate the window, dump, decrypt offline.

**4c detail (owner's direction, 2026-11-30 17:25): get into the bootloader's UART.** Three ways in:
- **Way 1 — the pins.** BOOT1 LOW at the chip's own pin 28 plus the same downgrade glitch; the
  BootROM then enables the serial bootloader. Blocked: the low is not reaching the chip (scan 16:53).
  Needs direct contact on lead 28.
- **Way 2 — software, no BOOT1, no new glitch (preferred).** After a landed downgrade, load a tiny
  program into SRAM that calls the ROM bootloader's command loop directly, past its boot-pin check.
  Uses only what already works (land → SWD → SRAM code runs → UART). Steps: (i) a read-only stub
  prints the ROM over UART (no flash access); (ii) find the entry offline with the ARM toolchain that
  is on this PC; (iii) a stub that jumps there; (iv) `0x7F` → `0x79`.
  **Status 2026-11-30 21:18: CLOSED.** Run 7: the stub runs and the UART works both ways, but the
  CPU's first read of the ROM from SRAM is refused (precise bus fault at 0x1FFF0000). The bootloader
  cannot be reached from SRAM code in this state.
  **Earlier status, 20:30:** step (i) is not reached, but the stub is PROVEN to run (run 6:
  markers, heartbeat, halted PC in its command loop). What fails is the host side of the UART link:
  its banner arrives garbled while the payload's greeting is clean. The payload measures the baud
  (autobaud); the stub assumed a 16 MHz clock. Run 7 (built, not run): the stub measures the baud and
  repeats its banner; a logic analyzer on the UART lines shows the wire. Open risk: on 2026-11-02
  SRAM-executed code faulted on a read of 0x1FFF0000 in the glitched state - if that repeats, Way 2
  cannot work here.
- **Way 3 — glitch the boot-pin check too.** A second upset in the same boot from one 110 ns pulse
  is unlikely. Parked.
After entry, Read Memory still needs the per-read glitch — the step with real wipe risk (Grand's own
characterization records a "wiped" outcome). Rehearse its parameters on another chip if one is
available, and keep the number of glitched reads to the minimum (storage head + UID/OTP).
**Doctrine check for this chip (FINDINGS 2026-11-03):** never let the device firmware run before
storage is dumped if the header may be damaged. Every non-landing cold boot boots the firmware
(inherent in the downgrade). Per the record's source analysis a healthy storage is not touched by
that; a damaged header is wiped at the first such boot. Optional hardening: a Pico GPIO on the NRST
net that resets the chip a few hundred µs into every non-landing boot.

## Step 5 — repeat and harden (rig + code, 1–2 h)
Three clean end-to-end runs in a row. Then: a practice-board guard and UID check before any
real-device run, BOOT0/BOOT1 restored on every exit path, commit.

## Step 6 — real device (separate go/no-go)
Differences to plan for: BOOT0 is hard-tied to GND on a real Trezor One (pin 60 must be lifted);
BOOT1 (PB2) has no net and floats (needs the GP13 wire); 1 MB flash, so region lengths change;
the firmware must NEVER boot (it can wipe the seed). Not started until the owner says so.

## Standing rules for every rig step
One rig process at a time. Never put the Pico into BOOTSEL or reset it while a run is live.
Never drive BOOT0 low before stage 5. REPEAT stays 11 unless a step says otherwise. Live window
mirrored for every run. Review each script before its first shot. Log the result before leaving.

## Step log
- 2026-11-30 ~13:20 — Step 1 DONE. Owner verified on the bench that Pico GP13 drives BOOT1/PB2
  pad 28 and that FTDI TX → chip RX (PA10) is connected.
- 2026-11-30 13:45 — Step 0 DONE. FINDINGS: entries "run C1 INCONCLUSIVE" and "bench checks DONE",
  CURRENT STATE refreshed. `wiring-current.md`: UART both legs, re-glitch anchor 1.5 V → 0.5 V.
  `PROJECT.md` refreshed. Commit `8f23351` on branch `plan-to-first-dump` (main untouched):
  62 files — docs and scripts only, no seeds, dumps, logs or screenshots.
- 2026-11-30 13:36 — Step 2 DONE, one gate failed. Owner ran `bootmode_probe.py`
  (`glitch-results/2026-11-30_bootmode_probe.log`): 3 lands in 148 shots (ext 20149, 20160, 20197).
  MEASURED: downgrade baseline intact; SRAM boot of the payload at latched RDP1 works after a pin
  reset (3/3: "stage 1" greet, FP_CTRL EN=1, RDP=0xff); RDP1 holds across a pin reset; back at RDP2
  after a power cycle SWD does not attach. **FAIL: PB2 reads HIGH at the chip with GP13 low, high
  and low → the GP13 wire is not reaching pin 28; BOOT1 floats HIGH at the chip.** Because of that
  every "BOOT1 low" test ran as an SRAM boot and the system bootloader was never exercised: the
  owner's bootloader hypothesis is neither confirmed nor refuted.
  Carried forward: (a) reconcile the BOOT1 wire at the chip lead, rerun the probe (~3 min);
  (b) Step 3 does not depend on BOOT1 — it runs with BOOT1 floating HIGH and is logged that way;
  (c) Step 4 needs a solid HIGH on BOOT1, so (a) must be settled before Step 4.
- 2026-11-30 14:12 — Step 3 DONE, gate PASSED. Owner ran bands A and B
  (`glitch-results/2026-11-30_early_blip_{A,B}.log`). Pico/feed state verified at every report.
  MEASURED: band A (13600–14100, 1000 shots, 531 triggers) empty; band B: **verified feed-held
  land at ext 15739** (control blip reverted to RDP2); hammer at exactly 15739: 0/164 triggers.
  The feed-held window is ~20 µs later on this anchor than the power-on window. Window width and
  land rate still unmeasured; BOOT1 floated HIGH at the chip.
  Carried forward: (1) map the window / land rate; (2) BOOT1 wire to the chip, solid HIGH;
  (3) Step 4 on this anchor with the window around ext 15739.
- 2026-11-30 14:28 — Step 3 gate fully PASSED (window map, `2026-11-30_early_blip_map.log`):
  6 more control-verified lands in 2001 shots / 1043 triggers at ext 15610, 15652, 15627, 15743,
  15559, 15997. Seven verified lands in total; six in 15559–15743. Rate ≈ 1.4 % per glitched shot
  inside the cluster (estimated). Stage-4 window: 15550–15760.
  Design change for Step 4 (reasoned, not measured): a blip that does not land boots the firmware,
  which overwrites SRAM, so the payload cannot ride through many blips at this rate. Step 4 is
  therefore split: **4a** land the re-glitch first with the SWD oracle, then load the payload and
  run the chain's tail (stage 1 → flash boot → stage 2 → flash read) — this tests the crux; **4b**
  the rest of the dump if the flash read works.
- 2026-11-30 16:16 — Step 4a ran (`chain_tail_test.py`, `2026-11-30_chain_tail_test.log`):
  **gate FAILED at the flash boot.** MEASURED: eighth verified re-glitch land (ext 15758, shot
  1053); payload loaded and verified; pin reset → "stage 1" greeted; FP_CTRL = 0x261 (FPB armed);
  BOOT0-low flash boot → no "stage 2"; SWD still attaches afterwards (RDP = 0xFF). Grand's stage 2
  greets before any flash access, so it never ran: the CPU's flash fetch is masked in the glitched
  state (11-28 result reproduced after a second glitched boot).
  Direction changed to **4c, the bootloader route**, which has never been tried with BOOT1 low at
  the chip. Next: owner fixes the BOOT1 wire; rerun `bootmode_probe.py` (3 min).
- 2026-11-30 ~17:00 — Owner re-checked the Pico's GP13 output (toggles on demand) and supplied a
  passage on the BootROM's order of checks (RDP first, boot pins only if the check is not RDP2).
  `bootmode_probe.py` T0 extended: at each land it scans every GPIO port's input register with
  GP13 low and high and reports which pin followed (PB2 = wire OK; other = wrong pad; none = open
  or stuck). Not yet run in this form.
- 2026-11-30 16:53 — Probe run 2 (`2026-11-30_bootmode_probe2.log`), 3 lands (ext 20144, 20149,
  20156): **no input on any GPIO port follows Pico GP13** — the Pico's LOW never reaches the chip,
  so the bootloader question is still untested and every glitched boot is still an SRAM boot. The
  "dead BOOT1 bond" note in `docs/F205_LQFP64_PINOUT.md` traces to a 2026-11-15 inference (PB2
  read high while floating; a wire never reached pad 28). The bootloader did run through the boot
  pins in October, but on which chip is unclear: several have been seated since, and the record
  does not say which one is in the socket now (owner to confirm). Four wiring attempts to pad 28
  have failed to conduct → the adapter pad / socket contact is the leading suspect for that.
  Next: a LOW directly on the chip's own pin 28 lead (bypassing adapter pad and socket), then rerun
  the probe.
- 2026-11-30 ~17:10 — Way 2 built, not yet run: `storage-sim/romstub/` (→ `bin/romstub.bin`, 1585 B)
  and `romstub_run.py`. Reviewed and checked offline only (disassembly, vector table, CRC vs zlib).
  First run = step one: read the ROM out over UART.
- 2026-11-30 17:28 — Romstub first run: downgrade landed (shot 100), stub written and read back,
  **no banner after three pin resets.** Suspected cause (inference): the reset handler sat at
  0x20000104, inside the first 0x300 bytes that the joegrand payload's linker script reserves; the
  BootROM runs before jumping to SRAM and may write there. Rebuilt with code at 0x20000300 and
  added an SRAM changed-bytes diagnostic to the runner. Rerun pending.
- 2026-11-30 17:36 — Romstub run 2: land at shot 272; **still no banner.** Measured by the new
  diag: the stub's bytes in SRAM are intact and the core is not locked up, so the low-SRAM idea was
  wrong. An offline simulation shows the 28 noise bytes received are not a baud mismatch. Two
  candidates remain: the chip went to the ST bootloader instead (BOOT1 floating reads LOW at that
  boot) or the stub stops before its UART is up. The stub now records its progress in SRAM and the
  runner reports it, reads BOOT1 at the chip, and probes the bootloader handshake. Rerun pending.
- 2026-11-30 17:59 — Romstub run 3: land at shot 113; BOOT1 HIGH at the chip; **still no
  banner.** The same 28 UART bytes as in run 2 (23 of 28 identical) → a deterministic signal at every
  reset, independent of the stub image; not identified. The diagnostic's single SWD attach failed and
  my diag crashed on that (bug), so no progress markers were read. Runner rewritten as an A/B: known-good
  payload as a control, timestamps for every UART byte, SWD re-attach with retries. Rerun pending.
- 2026-11-30 18:07 — Romstub run 4 (`2026-11-30_romstub_run4.log`): land at shot 289 (ext 20187);
  the control payload was loaded and reset, sent NO 0x55, did not greet, and the runner stopped there
  ("CONTROL FAILED"). **That verdict was my test's error:** `payload_f2.bin` is built with AUTOBAUD
  and blocks in `autobaud()` until the host sends 0x55; the registers read afterwards match that
  state exactly. The stub was not loaded; nothing new was learned about it. (Corrects the plan's
  own Step 2 wording "send `0x55`" being right and my runner being wrong.)
- 2026-11-30 18:30 — **Qualification of the 16:16 entry.** Grand's F2 notebook
  (`docs/archive/stm32-fault-injection/notebooks/3b_stm32_f2_attack_vfi.ipynb`) puts the payload in
  SRAM BEFORE a second glitched power-up, judges success only by the UART greeting, and touches the
  chip with no debugger after that power-up. Step 4a attached SWD after the re-glitch. So "Grand's
  route is blocked on this rig" was stronger than the evidence: his flow, as he runs it, is untried.
  Whether debugger contact after the last power-on is what masks the flash boot is an open hypothesis.
- 2026-11-30 19:00 — Run 5 built, not run: stub v4 (the payload's layout: SP 0x20001000, entry
  0x20000301; progress block 0x20002000; banner repeated while idle; fault record before any UART
  output) and runner v5 (0x55 sent in the control; FPB disarmed; stub as built and with SP 0x20004000;
  on silence: markers, registers, and the core HALTED to read PC/SP/LR, the PC named by source line).
  Simulated end to end with fake hardware in three scenarios. New `livewrap.sh` mirrors the run into
  the live window, which had been blind since 12:37. Command:
  `EXT_MIN=20050 EXT_MAX=20200 ./livewrap.sh glitch-results/2026-11-30_romstub_run5.log /home/tdaly/.cwvenv/bin/python -u romstub_run.py`
- 2026-11-30 19:17 — Romstub run 5 (`2026-11-30_romstub_run5.log`), first run through `livewrap.sh`
  (the live window moved again): land at shot 147 (ext 20196). **CONTROL PASSES** - one 0x55, "stage 1"
  293 ms after NRST release. **FPB as stage 1 leaves it: CTRL=0x261, REMAP=0x20000020, COMP0=5** (so the
  remap target is 0x20000020: Grand's `#0x20` is right on this silicon). Then `[B] stub: readback mismatch
  - abort`: **my runner wrote the stub over the still-running payload.** The stub was not booted; a fifth
  land without a valid stub boot. Cause is an inference (the abort did not say which words differed).
- 2026-11-30 19:35 — Run 6 built, not run: the loader halts the core before every image write and
  rewrites words that did not take; a final mismatch names the words. Opt-in `GRAND=1` adds Grand's
  step 6 (BOOT0 low, pin reset, 0x55 → "stage 2") with a halted-core PC read after it - Step 4a's T3
  with the diagnostic 4a lacked. Off by default (it drives BOOT0 low).
- 2026-11-30 19:27 — Romstub run 6 (`2026-11-30_romstub_run6.log`): land at shot 145; control PASSES;
  **the stub RUNS**: progress stage 6 "banner sent", heartbeat moving, halted PC inside its command
  loop (`getc_`), USART1 configured 115200 8E1, SRAM boot, image intact - for both stack pointers.
  **The host receives its banner garbled** (53 bytes for 31 characters; the same bytes as the "28
  mystery bytes" of runs 2 and 3). The payload's greeting is clean in the same run: it measures the
  baud (AUTOBAUD), the stub assumed a 16 MHz clock. The chip's clock on a glitched boot has never
  been measured.
- 2026-11-30 20:30 — Run 7 built, not run: stub v5 measures the host's baud and repeats its banner at
  it (value reported); the runner records the two UART lines on the logic analyzer during every boot
  and reads the payload's measured BRR over SWD. Offline simulations of the garbled bytes did not
  identify the stub's true baud - so it gets measured instead.
- 2026-11-30 21:10 — Review of run 7 before its first shot (owner asked): two bugs fixed that would
  have cost the run - the analyzer report had lost the line that computes a burst's bit width (every
  burst would have printed "analysis failed"), and the control started the analyzer 1.6 s too early.
  Estimator hardened against glitches and pauses. Everything retested offline; see FINDINGS "REVIEW
  OF RUN 7".
- 2026-11-30 21:18 — Romstub run 7 (`2026-11-30_romstub_run7.log`, analyzer captures in
  `glitch-results/la/`): land at shot 587; control PASSES. **The chip's clock on a glitched boot is
  ~11.3 MHz** - payload autobaud 98 ticks/bit (11.29 MHz), stub 788 ticks/8 bits (11.35), analyzer
  12.16 us/bit at BRR 139 (11.43). The stub measured the baud and its banner decoded; 'I' and a
  16-byte SRAM read with CRC worked: the UART link is good both ways. **The first read of
  0x1FFF0000 was refused**: precise bus fault, BFAR 0x1FFF0000. **Way 2 is closed.** The TX line
  stays high through a reset (no break).
- 2026-11-30 21:45 — Where that leaves the plan: the blocker is the glitched STATE, not the route.
  SWD and SRAM yes; flash and ROM data no - to the debugger, to the CPU from SRAM, to the CPU in a
  flash-boot context, and to the BootROM's own vector fetch. All of those refusals were observed with
  the debugger attached since power-on. Three candidate next steps, owner's choice:
  (1) blind test - detect a land with no SWD contact, then one BOOT0-low pin reset: does the firmware
  start? (~15 min, new script); (2) BOOT1 LOW at pin 28 → the BootROM starts the bootloader → the
  October Read Memory glitch (owner's hands - needed for the real device anyway);
  (3) fingerprint the state, then compare lands across offsets and strengths (my recommendation for
  the next run; no wiring change).
- 2026-11-30 23:30 — Owner chose option A, expanded: fingerprint the state properly (with an option-byte
  reload test), measure SRAM persistence, test the boot path and BOOT1-low entry; script to be shown before
  it runs. Built `storage-sim/state_probe.py` (phases fp, bl, persist, sweep; OPTW). Checked offline only:
  whole-flow simulation in four scenarios. Manual facts found while building: the F205 has no OBL_LAUNCH
  (a reload is a reset or a programming sequence, which erases the option sector first); no OPTCR1; BOOT
  pins are latched on the 4th SYSCLK edge after reset, so BOOT1 cannot be set from software; no full
  stock-chip baseline is on record. NOT RUN. Awaiting the owner's review, and two decisions: OPTW=2 in
  this session or not, and a stock chip for the baseline.
- 2026-12-01 — OWNER'S CORRECTION: the earlier findings were taken on a stock RDP0/RDP1 practice chip and
  are not evidence for the target; re-prove on the target. The plan's premise ("practice inputs", the
  stock-chip October results) is therefore void for the target; Steps 1-5 as written are practice-chip steps.
  THE DAY'S QUESTION: SWD but no UART. From the published method: BOOT0 high for the whole attempt + one
  glitch -> the bootloader answers. On this chip BOOT1 reads HIGH, which selects SRAM boot. Built
  `bl_entry_test.py` (mkesenheimer's stage 1 + BOOT1 read at the chip). NOT run; needs BOOT1 low at pin 28.
