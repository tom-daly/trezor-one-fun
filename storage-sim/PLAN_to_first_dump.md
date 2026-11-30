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

## Steps and status

| # | Step | Passes when | Status |
|---|---|---|---|
| 0 | Housekeeping: log run C1 + early-anchor results, update living docs, commit | docs current, work committed, no secrets or screenshots staged | DONE 2026-11-30 13:40 |
| 1 | Bench checks (owner's hands): GP13 → pad 28 follows J/K; FTDI TX → PA10 connected | both follow / both connected | DONE 2026-11-30 ~13:20 (owner-verified) |
| 2 | Baseline downgrade + BOOT1 truth table | downgrade lands; truth table recorded | pending |
| 3 | Feed-held re-glitch on the early anchor, verified conditions | a control-verified land + its land rate | pending |
| 4 | Full chain on the practice chip | dump decrypts offline to `known-answer.json` | pending |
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
1. Band A: `EMIN=13750 EMAX=13870 STEP=1 MAXSHOTS=800 HAMAFTER=300` (power-on-frame band).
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
