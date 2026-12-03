# PROJECT MAP — Trezor One RDP1 glitch campaign

Index of what this project is, where everything lives, and the lessons paid for in bench time.
**Keep this maintained as we go** (see CLAUDE.md "LIVING DOCS"). Last updated **2026-12-02 21:55**.
The status block below is a snapshot — refresh it from `storage-sim/FINDINGS.md` "CURRENT STATE OF
KNOWLEDGE" whenever the blocker moves.

---

## What we are working toward
Recover the seed from the **owner's own locked Trezor One** (PIN lost) by dumping its flash,
legitimately. Rehearsal is done on a **practice board** (`storage-sim/known-answer.json`) with
known PIN/UID/salt before the live device.
**Target correction (owner, 2026-11-30): the chip on the bench is an RDP2 Trezor One chip of the
owner's, used as a TEST chip — the seed-bearing device is saved until the approach is perfected —
not the planted practice chip.** The bootloader and per-read Read Memory results of
October were obtained on a *stock* chip (RDP0/1); none of them carries over to this one
automatically. A dump from this chip is checked with the device's own UID/OTP and a PIN
brute-force, not against `known-answer.json`.

**Current method:** Joe Grand's **RDP2→RDP1 downgrade + SRAM-payload flash dump**, on the
**Siglent TRIG OUT → tio3** hardware anchor rig (replaces the CW-Lite's missing SAD trigger).
> **LATEST (2026-12-02 21:55): THREE CHIPS CRACKED TODAY - CHIP 3 (glitch dump), CHIP 4 (RDP level 0, SWD dump; the
> owner's PIN) AND CHIP 5 (RDP level 0, SWD dump; PIN found by brute force in 157 s).** PINs and mnemonics: `storage-sim/chips/{chip-t3,chip-4,chip-5}/CRACKED.txt`
> (owner-only, git-ignored). Chip 5 (21:46-21:52): unprotected, byte-identical bootloader and firmware to chip 4; no
> glitch fired. Runbook row 2b added for unprotected chips. The live window "DUMP CHAIN (live)" had lost its tail
> process (frozen while the log grew) and was restarted at 21:54 - check the feeder with `pgrep -x tail`, not only the
> log (CLAUDE.md "CAMPAIGN RUNS").
> **(2026-12-02 21:25): THE WHOLE CHAIN WORKS END TO END ON THE TEST CHIP - GLITCH DUMP → PIN → MNEMONIC.**
> **Chip 3 (the level-1 chip) and chip 4 (RDP level 0) are both cracked.** PINs and 24-word mnemonics (BIP39 checksums
> valid) are in `storage-sim/chips/chip-t3/CRACKED.txt` and `storage-sim/chips/chip-4/CRACKED.txt` (mode 0600, git-ignored;
> never printed).
> **Why every earlier search said "PIN not found" (FINDINGS 21:05–21:25):** the firmware hashes the hardware salt as
> `SHA256(UID ‖ OTP block 3)` with the UID's three words in the order ST's `desig_get_unique_id()` stores them - the
> `0x1FFF7A18` word first, then `0x1FFF7A14`, then `0x1FFF7A10` (read out of the firmware binaries). A block read at
> `0x1FFF7A00` starts with the `0x1FFF7A10` word; every tool hashed that dump order. The KDF was right all along.
> **Fixed tools:** `decrypt_storage.py` (`--uid` = bytes as dumped; `hw_salt_from_dump`), `crack_brute.py`,
> `kdf_variant_sweep.py`, `pin_try_variants.py`, `pin-finder` (`--uid-dump-order`); runbook §4.
> **For the real device (RDP2, firmware 1.13.1 - same library):** once its storage, UID and OTP block 3 are read, the
> corrected tools apply unchanged. **The one open step is still RDP2 → the level-1 state, which has no controlled recipe.**
> Chip 4 (read over SWD at level 0, no glitch; `storage-sim/chips/chip-4/`): bootloader "1.12.2" and firmware "1.14.1"
> are non-official builds, the firmware is cut off by the flash end (FINDINGS 20:30–21:05) - true, but not the cause.
> NOTE: `storage-sim/storage.bin` and `storage-sim/known-answer.json` no longer belong together (different storage
> salt) - they are not a usable known answer.
>
> **(2026-12-02 14:16): THE WHOLE USED STORAGE AREA OF THE TEST CHIP IS ON DISK, EDEK_PVC INCLUDED.**
> `storage-sim/glitch-results/bl_read_*.bin`: storage 0x08008000..0x080084CF contiguous (item chain ends at
> 0x080083F4, where the erased space begins) + the bootloader's vector table at 0x08000000, read through the chip's
> own bootloader after a glitch: 12 clean flips today. `bl_norcow_parse.py` lists every item (PIN_LOGS, WIPE_CODE_DATA,
> EDEK_PVC 60 bytes at +0x3AC, STORAGE_TAG, app data); `bl_pinlog_check.py` verifies the PIN log against the
> firmware's rules. **Recipe: NRST + fresh sync, one glitch per Read Memory command, REPEAT 6; the pulse LENGTH is
> the knob: 36 ns was right until ~12:46, since then 33 ns (clkgen 181.8 MHz) and 35 ns give a flip per ~280
> shots** (30/36/37/39 ns: none). Never 42 ns (its "bare ACK" events wrote the option bytes once today:
> FLASH_OPTCR 0x0FFFFFED → 0x0555FFED, sectors 1/3/5/7/9/11 write-protected). Run `opt_check.py` after every
> stage. Still to read for the PIN crack: UID (0x1FFF7A10) and OTP block 3 (0x1FFF7860) - run 11 tries them.
> Tools: `bl_glitch_read.py` (plan, seam check, hot zones in µs, reconnect, stop at bare ACK), `bl_run_tally.py`,
> `bl_norcow_parse.py`, `bl_pinlog_check.py`, `opt_check.py`. Firmware source: `trezor-firmware-legacy-v1.13.1/`.
> **SUPERSEDED ON THIS CHIP (2026-12-02):** the test chip changed to level-1 behaviour on 12-01 22:11, its own
> bootloader answers at a plain power-on, and the SRAM route cannot read flash here. The method now is **stage 2
> on the chip's own bootloader: one crowbar glitch per Read Memory command** (the October recipe) - see the
> bullets "2026-12-02 01:37" and "2026-12-02 10:43–11:08" below. The downgrade chain below is history.
- **Downgrade (RDP2→RDP1): WORKING** — VCAP@0.6 V anchor, window 19700–20500 (landed at ext 20100,
  20219, ~20226; on 2026-12-01 at 20231, 20250, 20270 with none below 20231 that pass), ~500 shots
  to a land.
- **Re-glitch (Grand's downgrade-2): LANDED 2026-11-30 14:12** — re-downgrade during a feed-held
  power blip so the SRAM payload survives.
  - **Why it never worked before (measured):** the nRST@1.5 V anchor every earlier run used sits
    behind the option-byte load, so ~32,000 shots at REPEAT 11 and 30 were aimed too late to hit
    anything. Crowbar recovery and probe load were never the blocker.
  - **The land:** ext **15739** on the early nRST@0.5 V anchor, REPEAT 11, control-verified, with
    the Pico and feed state polled throughout. The feed-held window sits ~20 µs later than the
    power-on window on the same anchor.
  - **The window (mapped 14:28):** seven verified lands in total; six lie in ext **15559–15743** on
    the early nRST@0.5 V anchor (one outlier at 15997). About 1.4 % per glitched shot inside the
    cluster (estimated). The feed-held window sits ~20 µs later than the power-on window.
  - **Step 4a failed (16:16):** after a verified re-glitch land the payload loads, SRAM-boots and
    arms the FPB, but the flash boot never reaches stage 2. The CPU's own flash fetch is masked in
    the glitched state (same as 11-28). **Qualified 18:30:** "Grand's route is blocked" was too
    strong. His own F2 notebook loads the payload BEFORE a second glitched power-up and uses no
    debugger after it; Step 4a attached SWD after the re-glitch. His sequence is untried here.
  - **Open — THE DAY'S QUESTION (owner, 2026-12-01): mkesenheimer gets into the stock bootloader
    over UART with BOOT0 high; we get SWD but never UART. Why?** The bootloader route has never
    been tried with BOOT1 actually low at the chip (re-measured 2026-12-01 11:21: PB2 HIGH on 3/3
    lands; Pico GP13 does not reach pin 28). Second difference from the published work: Kraken and
    mkesenheimer use a *different* glitch instant for the bootloader, ~10 µs later than the SWD one -
    never searched here (every sweep was located with the SWD oracle). Tools: `bl_entry_test.py`,
    then `boot_profile.py`. **Owner's correction (binding, 2026-12-01): practice-chip (stock
    RDP0/1) findings are not evidence for the target - published research and target-chip
    measurements only.**
  - **2026-12-01, 12:00–13:45 (all MEASURED on this chip; the owner handed the rig to me at 11:45):**
    - **Pin 28 is FLOATING** (LOW under the chip's own pull-down, HIGH under its pull-up): the jumper and
      the Pico line both fail to reach it. **No wire is needed:** with PB2 driven low by the debugger and then a
      reset, the chip selects the system memory (the bootloader's boot row) - on every land kind.
    - **The blocker is the land itself: the ROM is fooled, the flash hardware stays at Level 2 (PM0059 Rev 5 Table 8;
      15:35).** In every land - at 201–203, 204.2, 211.9–217.6 and 249.2–249.9 µs, with the option register reading
      RDP 0xFF, 0x55 or 0x75 (= Level 1 to the ROM) - the debugger is refused flash, system memory and (measured
      15:28–15:32) the option bytes, and the core reads all ones for its vectors in the system-memory row. The ST
      bootloader needs that row; no baud helps (seven tried). **Per-land oracle from 15:28: option bytes readable
      over SWD (0x1FFFC000) = the hardware is at Level 1** - a HIT of the soak from its segment 5.
      **Soak 17:11 (2 h 53 min, ~17,000 shots, 160 lands, no hit, rig healthy):** the 249 µs window gives bit-flip
      lands - RDP 0xCC → 0xDC (ONE bit, two lands) and 0xFC, nWRP bits cleared - the published fault signature,
      seen here for the first time - and even those have the hardware at Level 2 (FINDINGS 17:11).
      **18:59:** 269 lands, no hit; RDP 0xDC now 10 lands (248.90–249.30 µs), plus bit-flip lands at 217.05–217.10 µs.
      A **second session** wrote `storage-sim/FAQ_why_only_SWD_not_UART.md` and two FINDINGS entries concluding the
      UART gap is "a boot-pin/wiring problem" — contradicted by today's measurements (pin 28 driven low on 216/216
      lands → system-memory row → all-ones vectors, no bootloader). Notes are at the top of that FAQ and above that
      FINDINGS heading. The owner put the adapter's BOOT0 jumper on GND: no effect on the soak (the Pico still holds
      pin 60 high).
    - **Why, measured:** our pulse (REPEAT 11) drives the core rail to −0.28 V for ~315 ns - a brown-out of the
      core (`dip_shape.py`). The published F2 land (Grand/Wouters) is a full downgrade with a 300–500 ns pulse;
      REPEAT 1 and 2, the only shallower settings here, land nowhere in 185–720 µs.
    - **So software on this rig is exhausted for the bootloader. The owner chose to soak first - the soak is
      DONE (2026-12-01 14:18–19:50, stopped by the owner): 30,981 shots at REPEAT 9–12 over the four windows,
      324 lands, no hit.** Every land was the same mix; the option bytes were refused on all 271 lands probed.
      Nothing is running. **Next = the owner's decision:** a different pulse at the 249 µs window (REPEAT 5–8),
      a bench change (series resistor, the MAX4619 as a settable-depth glitcher, Grand's MAX4619 adapter), or
      his own flow run exactly (payload in SRAM before a second glitched power-up). Judge any new land by ONE
      read: option bytes at 0x1FFFC000 readable over SWD = the hardware is at Level 1.
    - Rig (owner 12:25): UART lines on CW tio1/tio2 as inputs; an import-time guard in `fpb_jg_dump.py` now refuses
      to drive them. Tool: `boot1_float.py`. `boot_profile.py` is parked (the CW-Lite's ADC returns all zeros).
  - **2026-12-01, 14:55 (owner): "the joe grand technique is better - if we could implant onto the SRAM and reboot
    into it."** On this chip the implant-and-reboot half is already proven (11-28, 11-30: payload over SWD, a soft
    reset into the SRAM row, "Executing payload: stage 1!", FPB armed; no power cycle, so no mux and no feed). The
    flash-reading half is blocked by the same land as the bootloader route (reset into the flash row → PC
    0xFFFFFFFE). The Pico Glitcher will not be bought (out of stock); parts may be bought for single circuits.
    Open measurements that decide what to build: core-rail level in a landed state; REPEAT 3–8; instants below
    197 µs (FINDINGS, last entry of 2026-12-01).
  - **2026-12-01, 21:15–21:43 (owner): Joe Grand's flow, part by part, with his own payload** (`storage-sim/joe-fpb-approach.md`
    is the approach; "we want to do it in parts and confirm each part before moving on"). Tool: `storage-sim/jg_3b_run.py`
    (gated: `UP_TO` = the part to stop after, the land is held powered). **Parts 1–3 confirmed on a live land of the
    RDP 0x55 kind:** downgrade landed; his payload (byte-identical to the one in his repository) in SRAM, verified; a
    warm reset into the SRAM row, 0x55 → "Executing payload: stage 2!" (the FPB was already armed, so the reset was
    redirected to stage 2); stage 2's read protocol answered on SRAM. Not done, waiting for the owner: the
    flash-boot row and flash reads. New: the chip's clock is ~15.2 MHz in this land (HSICAL 0x65) against 11.3–11.5 MHz
    in the 0xFF lands (HSICAL 0x0F) (FINDINGS 21:33–21:43).
  - **2026-12-01, 21:45–22:08 ("continue, don't let me stop you"): the rest of Grand's flow on the held land.**
    - **His remap (one comparator, address 0x00000004) does not redirect the reset in the flash-boot row**, although the
      FPB is still armed after the reset. It does in the SRAM row.
    - **A two-vector remap does (ours; the 11-15 variant):** `FP_COMP0` on 0x00000000, `FP_COMP1` on 0x00000004,
      `FP_REMAP` = the byte offset of a two-word table in unused SRAM (0x20010000). **`FP_REMAP` holds a BYTE offset,
      not offset >> 5.** With it **his stage 2 runs in the flash-boot row** on every land tried.
    - **From there: SRAM reads; flash and the UID area fault** (precise bus fault, BFAR = the address; the payload
      prints `Crashed, restart required`). Same wall as 11-15/16/28.
    - **THE HUNT (22:08–22:15, `jg_3b_run.py HUNT=1`): 54 lands, no read** (UID, OTP, flash, storage all fault on every
      land; log `glitch-results/2026-12-01_hunt.log`).
    - **THE TEST CHIP CHANGED DURING THE HUNT and stays changed** (since about 22:11): on every clean power-on, with
      no glitch, the debug port is open and the option register reads 0xFF (so the ROM enables the debugger and
      honours the boot pins). The flash hardware still refuses everything non-volatile. What changed, which shot did
      it, and whether it recovers are NOT known. Before the hunt every clean control was closed (13 in the soak).
      It is not the pin-31 supply: that node measures 0 V while the chip is off (mux open), and the state survives a
      5 s off. **For the real device this is a risk to weigh: a persistent change of unknown mechanism.**
    - **What blocks the read, measured on that state with no glitch:** code in SRAM cannot read flash/UID/OTP with the
      debugger attached OR fully detached; with the debugger ENABLED, flash is closed to the CPU itself (reset vector
      fetch reads all ones - the cause of every earlier "PC 0xFFFFFFFE in the flash row"); with the debugger OFF the
      CPU executes the firmware's start-up from flash. So a no-glitch read needs code that lives in flash, run with
      the debugger off - and the image on this chip (SP 0x2001FEA0, NMI handler 0x08005C4B) is not in the repo.
    - **Crystal:** the Waveshare adapter has none, so the firmware stops in its start-up (owner: "it needs external
      clock - see Grand's article": his F2 board sits on a CW308 that can feed a clock, with a Pico mounted on it).
      (FINDINGS 22:08–23:00.)
    - **23:05–23:55, with the owner's 1.13.1 image (`storage-sim/trezor-1.13.1.bin`):** its copy routine is
      0x080542B4; the image at 0x08000000 on the chip is not this file (the custom firmware). A small SRAM program
      (`storage-sim/flashstub`, run by `flash_call.py`) can call an address with the debugger disconnected - a
      routine in SRAM returns - but nothing in flash can be used. **CORRECTED 23:50: a warm reset does not close
      flash; the first debugger attach after a power-on does, and it stays closed until the next power-on.** So no
      route that uses the debugger can read flash or run firmware code on this chip.
    - **The state read against PM0059 Table 8:** it matches the manual's LEVEL 1 (no flash access for the debugger,
      for code in RAM, or once the debugger has attached; a flash boot runs at power-on). The option byte reads
      0xFF at every power-on.
    - **2026-12-02 00:42–00:58, the ROM dump (`glitch-results/sysmem_1FFF0000.bin`, from the RDP0 chip):** Read Memory
      **has** a software protection check, in its helper `recv_addr4` (`bl rdp_is_active; cbnz → NACK`) - one skip
      branch, what the published second-stage glitch targets. The ROM never reads BOOT1: the boot choice is hardware.
      Starting the ROM from an SRAM program cannot work: loading costs a debugger attach, which closes system memory
      until the next power-on. **BOOT0 is no longer high at the chip** (commanded high: flash row, 3 of 3) - a bench
      check (adapter BOOT0 jumper on GND since last evening; pin 60 with a meter), not by itself chip damage.
      (FINDINGS 00:42–00:57.)
    - **2026-12-02 01:37 — THE CHIP'S OWN BOOTLOADER ANSWERS AT A PLAIN POWER-ON.** After the owner's bench fix
      (BOOT0 high at the chip; pin 28 now held low from outside), with no debugger and no glitch: 0x7F → 0x79 on
      the first try; Get → v3.1 with the same command list as the ROM dump; Get ID 0x0411; Read Memory → NACK (the
      ROM's one software check, 0x1FFF230E in the dump). Tool: `storage-sim/bl_plain.py`. This chip is now exactly at
      the published starting point of the SECOND stage (glitch that one check), and it needs no downgrade glitch any
      more. (FINDINGS 01:36–01:37.)
    - **2026-12-02 10:43–11:08 — STAGE 2 ON THIS CHIP: STARTED, STOPPED AFTER 577 SHOTS (0 ACK), WINDOW RE-CHECKED.**
      Both Pico lines reach the chip (BOOT0 = GP12, BOOT1 = GP13). 10:48–10:52: 577 glitched Read Memory commands
      (179.5–183.0 µs after the trigger edge, REPEAT 5–8): 509 NACK, 0 ACK, 68 no-answer — too few and too diluted
      to judge (about 140 shots in the sweet spot at REPEAT 6–7 → 0.2 expected flips at October's 1/750). Owner:
      "make sure that timing range is still correct" first. `bl_window_check.py` (no glitch, analyzer, 3 × 40
      exchanges): command timing = October's (pair ends 181.9 µs after the trigger edge, stdev 0.15) → the window
      180.2–181.9 µs stands. **Next (owner's hands first): Siglent CH1 off VCAP; CH2 to the host → chip UART line
      for `bl_pulse_check.py` (the scope half); then
      `S2_MIN=179.5 S2_MAX=182.0 S2_WMIN=6 S2_WMAX=7 S2_SHOTS=4000` (~28 min, ~5 flips expected).**
      (FINDINGS 10:50–11:06.)
    - **2026-12-02 11:13–11:30 — PROBES MOVED AND MEASURED; MY STAGE-2 SCRIPT WAS NOT OCTOBER'S RECIPE; THE
      CORRECTED RUN IS FIRING.** Probes (`scope_probe_check.py`): CH1 off VCAP, CH2 on the host → chip UART line.
      **Found while checking: October's loop resets and re-syncs before EVERY shot** (`G_RESET_EVERY=1`;
      FINDINGS 2026-10-29: same-boot farms went cold over 18k shots, fresh-boot passes flipped). My 10:48 run fired
      on a running session. `bl_glitch_read.py` now does NRST + fresh sync per shot (settle 0.15 s, measured: the
      bootloader takes 0x7F only from ~100 ms after NRST). First ACKs with the corrected recipe: shots 24, 40, 339,
      469 (all REPEAT 7, 181.3–182.0 µs) - each ACKed the command and stayed silent on the address ("ACK without
      data", October's class). The 4000-shot run started 11:23 **by a slip of mine** (a stray line in my command),
      left running and reported to the owner at once. (FINDINGS 11:10–11:30.)
    - **2026-12-02 11:32–11:38 — STOPPED THE DILUTED RUN (1638 shots: 12 dirty ACK events, 0 clean); CONCENTRATED
      RUN STARTED 11:37** in October's cell (their 51.8k-shot analysis: clean flips 180.5–181.2 µs at REPEAT 6):
      `S2_SHOTS=4000 S2_MIN=180.0 S2_MAX=181.5 S2_WMIN=6 S2_WMAX=6`, reset-per-shot, CH1 off VCAP, ends ~12:06.
      Measured from the analyzer logs: the chip's baud takes one of ~7 values after each reset, moving the check by
      up to ~5 µs boot to boot (= October's "reset-conditioned"). Tally tool: `bl_run_tally.py`. (FINDINGS 11:32–11:38.)
    - **2026-12-02 11:37–12:12 — *** THE CHECK FLIPS CLEANLY ON THIS CHIP: 5 REAL READS BEGAN IN 4000 SHOTS. ***
      Run 3 (REPEAT 6, 180.0–181.5 µs, reset-per-shot): 5 clean flips (1/800); command, address and count stages ACKed,
      the chip sent `4e 52 43 32 fa ff ff` ("NRC2") - and the script required 258 bytes from the FTDI, got fewer, and
      saved nothing. Fixed: the data phase is captured on the logic analyzer (the chip sends at 115,100–120,300 baud
      with one idle bit between frames; decode tested without a glitch on Get / Get Version / Get ID), partial reads
      are saved as pieces, each flip is spent on the first uncovered address (resumable). Run 4 started 12:11.
      (FINDINGS 11:37–12:12.)
    - **The bootloader row (owner 23:45: pin 28 "will never be reached"):** it needs BOOT1 low at the chip, and the
      debugger's pin-28 charge trick costs an attach, which closes system memory too. The lever left is a glitch at a
      power-on with no debugger that makes the ROM take BOOT1 as low (the hardware BOOT latch is "on the 4th rising
      edge of SYSCLK after a reset" - microseconds, never scanned). NOT TRIED; it means glitching this chip again,
      which is the owner's decision. If the bootloader answers, the proven RDP-1 Read-Memory-glitch method applies
      with no downgrade glitch. (FINDINGS 23:05–23:55.)
  - **Way 2 (17:25–21:18, owner's direction): CLOSED.** The SRAM stub works and the UART link works
    both ways once the stub measures the baud, but the CPU's read of the system ROM from SRAM is
    refused (precise bus fault at 0x1FFF0000, run 7). The ST bootloader cannot be reached from SRAM
    code in this state.
  - **BLOCKER NOW - the glitched state itself.** It opens SWD/SRAM and honours the boot pins, and it
    has never given flash or ROM data to any reader: not the debugger, not the CPU from SRAM, not
    the CPU in a flash-boot context, not the BootROM's own vector fetch. The chip's clock on such a
    boot is ~11.3 MHz, not 16 (run 7, three measurements). All refusals were seen with the debugger
    attached since power-on; whether the debugger is the cause is untested. (The October "bootloader
    read works at genuine RDP1" was a stock practice-chip result - not evidence for the target,
    owner 2026-12-01.) Next steps, in order (2026-12-01 12:25): bootloader handshake in the
    system-memory row at the scaled bauds (`boot1_float.py`) → map later windows with the pin-28
    step on every land (owner: "try later windows to see if there is a UART enablement at a later
    time during boot") → the second glitch on Read Memory (mkesenheimer's stage 2).
  - **Plan:** `storage-sim/PLAN_to_first_dump.md` — one step at a time, your go at each gate.
    Steps 0–3 done. Status in its step log.
- **Fallback**, proven on a stock RDP0/1 chip but not on this one (it is at RDP2): the per-byte
  UART-crowbar Read Memory bypass,
  `storage-sim/rdp1_glitch_campaign_full_mem_dump.py`. It assumes a different wiring (tio3 =
  UART-tap trigger, tio1 = BOOT0).
- **Full current status → `storage-sim/FINDINGS.md` "CURRENT STATE OF KNOWLEDGE".**

## Start here (new-agent reading order)
1. **`CLAUDE.md`** — governance: the "scientific experiment" principle, mandatory-doc rules, rig/safety basics.
2. **`storage-sim/wiring-current.md`** — the LIVE wiring + full hardware inventory. (Do NOT trust `rig.md`'s tio map — it's stale.)
3. **`storage-sim/known-answer.json`** — the PRACTICE board's expected PIN/UID/salt. It is NOT on the bench: since 2026-11-30 the socket holds the owner's RDP2 test chip (see the target correction above), so nothing can be checked against this file.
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
| `docs/rm0033/`, `docs/pm0059/` | local copies of ST's RM0033 Rev 10 (reference manual) and PM0059 Rev 5 (flash programming manual). Boot modes p.58, embedded bootloader p.60, RDP levels §2.6.3 pp.16–17 |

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
| `storage-sim/bootmode_probe.py` | STEP 2 truth table: downgrade, in-circuit BOOT1 readback, bootloader/SRAM-boot probes at behavioral RDP1 and at RDP2 |
| `storage-sim/chain_tail_test.py` | **STEP 4a**: land the re-glitch (SWD oracle), then load the payload and run the chain's tail to a first flash read |
| `storage-sim/romstub/` + `bin/romstub.bin`, `.lines`, `.sym` | **the SRAM stub v5** (`make -C storage-sim/romstub`): measures the host's baud from a 0x55 (the chip clock is not 16 MHz on a glitched boot), reads memory over UART with CRC, keeps a progress/fault record at 0x20002000, jumps to a given address. Reads only. Proven working on the chip (run 7) |
| `storage-sim/bl_run_tally.py` | READ-ONLY tally of one or more stage-2 logs (`bl_glitch_read.py`): verdicts, rate, every ACK event by reply class / time / strength, no-answer shots by strength and time. Use it on a running or a finished log |
| `storage-sim/bl_window_check.py` | **RUN BEFORE EVERY STAGE-2 RUN (owner, 2026-12-02: "a script that, like before, we run before, that fine-tunes this range without glitching")** - no glitch, no driver on: 40 Read Memory exchanges, each inside a logic-analyzer capture (D0 = host → chip, D1 = chip → host); prints the command-pair end and the chip's reply relative to the trigger edge against October's calibration, and the recommended `S2_MIN/S2_MAX`. 2026-12-02 11:00–11:05: command timing = October's (pair ends 181.9 µs after the trigger edge) → the window 180.2–181.9 µs stands |
| `storage-sim/scope_probe_check.py` | READ-ONLY: which signal each Siglent probe is on right now (the scope reads its own channels: VCAP = 0 V off / 1.2 V on; a 0x7F on the UART line and its frame shape). Run it after the owner moves probes, before anything that depends on them. 2026-12-02 11:13: CH1 off VCAP, CH2 on the host → chip UART line |
| `storage-sim/bl_pulse_check.py` | the SCOPE half of the pre-run check: position of the real VCAP dip against the UART edge (a few glitches, position only). Needs the Siglent CH2 on the host → chip UART line. Written 2026-12-02 11:05, **not run yet** |
| `storage-sim/bl_glitch_read.py` | **STAGE 2: Read Memory of the chip's own bootloader with one short glitch per shot - WORKS ON THIS CHIP (2026-12-02 11:37–12:06: 5 clean flips in 4000 shots at REPEAT 6, 180.0–181.5 µs, reset before every shot).** NRST + fresh sync per shot; the data phase is captured on the logic analyzer (D1); partial reads are saved as pieces; each flip goes to the first uncovered address of the set (`S2_BLOCKS`), so a re-launch resumes. Settings are prefixed `S2_`; run through `livewrap.sh`; tally with `bl_run_tally.py` - the October recipe of `RDP1_TO_DUMP.md` on today's wiring (clkgen 166.67 MHz, enable_only, hp + lp, trigger on CW tio1 = the UART RX line, BOOT pins from the Pico). An ACK is finished with NO further glitch and the data's XOR checksum is the proof. Settings are prefixed `S2_`. Run through `livewrap.sh`; stop with Ctrl-C or `kill -INT <pid>` |
| `storage-sim/bl_plain.py`, `bl_boot_test.py` | **The chip's own bootloader (2026-12-02).** `bl_plain.py`: power on with BOOT0 high and BOOT1 low, no debugger, 0x7F → 0x79, read-only commands (Get, Get ID, Version, Read Memory of 4 bytes). **RUN 01:36: the bootloader answers.** `bl_boot_test.py`: the older wire-free sequence (debugger charges pin 28 low, 5 ms power blip) with a BOOT0 check - not needed while pin 28 is held low from outside |
| `storage-sim/flash_call.py`, `flashstub/`, `dbg_regs.py` | **No-glitch flash-read attempt (2026-12-01 23:10–23:22).** `dbg_regs.py`: core-register access and single-stepping for this ST-Link (slow enough; DCRSR.REGWNP = bit 16; step = DHCSR 0xA05F0007 while halted). `flashstub.S`: a 3 KB SRAM program that calls an address per job and records RETURNED/FAULTED; `flash_call.py` loads it, sets the two-vector remap, disconnects the debugger, pulses NRST and reads the results. Result so far: SRAM routines return, anything in flash faults; flash is closed to the CPU after any warm reset |
| `storage-sim/jg_3b_run.py`, `joe-fpb-approach.md` | **Joe Grand's 3b flow with HIS payload, part by part (2026-12-01 21:30–).** `joe-fpb-approach.md` = the six-step map (second session); `jg_3b_run.py` runs them with a gate after each part: `UP_TO=1` downgrade landed, `2` payload in SRAM and verified, `3` the payload boots from SRAM after a warm reset and greets, `5` the flash-boot row, `6` the reads; at the gate the land is held powered (`touch glitch-results/jg3b.stop` ends the hold). After every reset it reads the FPB registers, the boot row, the core, SRAM and USART1. Run from storage-sim through `livewrap.sh`. Never a flash or option-byte write |
| `storage-sim/soak.py`, `soak.sh` | **RAN 2026-12-01 14:18–19:50, stopped by the owner: 30,981 shots, 324 lands, no hit - every land the same mix, option bytes refused on all 271 lands probed. To resume, use a NEW log name (livewrap truncates the log it is given).** `soak.sh <hours>` runs `soak.py` in segments of 2500 shots over the four windows at REPEAT 9–12. Every land: option register, SWD reads of system memory / flash / OTP, pin 28 low + reset, core PC, UART registers, bootloader handshake. A hit (bootloader answers / a block reads / RDP 0xCC) stops the run and HOLDS the land powered until `touch glitch-results/soak.stop`; `hit_<stamp>_<addr>.bin` if CPU flash reads work. Log: `glitch-results/2026-12-01_soak.log` |
| `storage-sim/boot1_float.py` | **The per-land tool for short runs (2026-12-01 12:17–; `soak.py` is its long-run form).** Per land: one SWD read of system memory and flash (is the non-volatile block alive in this land?); hold time of pin 28 driven low; a control software reset; resets with pin 28 held low (the chip then selects the system memory); in that row the core (PC) and the UART registers; the bootloader handshake at 115200 and at bauds scaled for the chip's ~11.45 MHz clock. Never BOOT0 low, never a flash/option-byte write |
| `storage-sim/dip_shape.py` | **BUILT (2026-12-01), not yet run - MEASUREMENT of the glitch itself on this chip:** the Siglent captures VCAP around one crowbar pulse fired 2 µs after the core rail is up (chip still in reset): minimum, time below 0.9 V, time to return, per REPEAT; a screenshot per REPEAT |
| `storage-sim/fpb_jg_dump.py` (import guard) | **Since 2026-12-01 12:28 every script that imports it cannot drive tio1/tio2** (they are on the UART lines): setting them to anything but `high_z` raises an error at that line. About sixty older scripts (`glitch*`, `fpb_diag*`, `set_rdp*`, `bootframe_por.py` ...) still contain `tio1 = True/False` as BOOT0: on this wiring they stop with that error instead of fighting the FTDI |
| `storage-sim/boot_profile.py` | **PARKED (2026-12-01 11:56): the CW-Lite's ADC returns raw 0 on every sample on this rig** (16 of 16 captures; also at 40 dB gain and decimate 1 - `adc_check.py`), so the chip's current trace cannot come from the CW. Would have printed when the chip's current first changes after power-on |
| `storage-sim/adc_check.py` | MEASUREMENT ONLY: three power cycles, raw ADC data after each setting. The evidence for the line above |
| `storage-sim/state_try.py` | **RUN (2026-12-01 12:09–12:17): catches lands and measures each** - registers, one SWD read per region, pin 28 with the chip's own pulls, the bootloader handshake, the SRAM stub's CPU reads of flash / system memory / UID, a jump into the system memory. Found pin 28 floating; the later instants (212.8, 213.8 µs) read like the 202 µs one |
| `storage-sim/bl_entry_test.py` | **RUN 2026-12-01 11:21, 11:47, 12:01:** the published stage 1 with the UART asked first on every shot and BOOT1 read at the chip on each land. The later-instant scan (202.8–232.0 µs, step 10) lives here. Since changed: a land = "SWD attaches at all", `ANCHOR=nrst` + `LVL`, `STEP`, capture-timeout handling corrected, SIGINT restored, pin-28 pull test on each land |
| `storage-sim/state_probe.py` | Built and simulated 2026-11-30, NOT run; partly superseded by `state_try.py` (its helpers `cpu_read`, `fetch_test`, `stub_start`, `probe` are imported by `state_try.py`). Its remaining phases: SRAM persistence through feed-held blips, REPEAT sweep. **Do not run it with the adapter's BOOT1 jumper on GND: it drives the Pico's BOOT1 line high.** OPTW=2 (opt-in, last) programs the option bytes |
| `storage-sim/romstub_run.py` | **stub runner**: downgrade land → control (payload + 0x55) → stub boot → markers, registers, halted-core PC named by source line → logic analyzer on the two UART lines (ground truth) → INFO, memory reads → closing control. Proven on the chip (run 7) |
| `storage-sim/glitch-results/la/` | logic-analyzer CSV captures of the UART lines (D0 = host TX, D1 = chip TX), written by `romstub_run.py`; git-ignored |
| `storage-sim/livewrap.sh` | **Run any long command through this**: tees the run log, filters the terminal, mirrors ONE PID-bound tail into the live window (`glitch-results/live.log`) |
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
