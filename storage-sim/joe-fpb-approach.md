# Joe Grand FPB flash-dump — the approach (high level)

**What this is:** the overall run flow of the Joe Grand `stm32-fault-injection` notebook 3b
(VFI + Flash Patch & Breakpoint), as ported to our rig in `fpb_jg_dump.py`. This is the
*map*; the code (`fpb_jg_dump.py:11-22`) and `FINDINGS.md` are the source of truth for
parameters and per-step verdicts.

Target: owner's RDP2 Trezor One TEST chip (STM32F205), FW 1.13.1 (encrypted storage — we
need a full flash dump of the storage sectors + OTP + UID, then an offline PIN crack; there
is no RAM-cleartext shortcut on this firmware). See `memory: target-firmware-1-13-1`.

---

## Two facts the whole method rests on

1. **A reset does NOT clear SRAM — only loss of power does.** SRAM is volatile against the
   *power rail*, not against a CPU reset. A warm reset (NRST pulse or `SYSRESETREQ`) only
   reloads SP/PC and restarts the core; the RAM cells keep their bytes. So a payload written
   to `0x20000000` survives every warm reset and every *failed* glitch attempt — it only has
   to be uploaded once per power-on. A full **power cycle** (VDD off→on) is the one thing that
   wipes it, which is exactly why this chain never power-cycles mid-run.

2. **The glitch is the RDP2→RDP1 downgrade, not "a glitch to SWD."** At RDP2 the SWD/JTAG
   port is fused off and dead. The downgrade glitch corrupts the RDP-level read so the chip
   behaves as RDP1; SWD coming alive is a *side effect* of that landing. Nothing is written
   over SWD until the downgrade has landed.

---

## The run, step by step

**1. Downgrade glitch → RDP1.**
Clean power-on with the chip reading its RDP option byte. Crowbar on VCAP fires on the
VCAP-rise anchor (Siglent TRIG OUT → tio3). Land = the RDP2 read is corrupted and the chip
behaves as RDP1. **Verdict:** SWD IDCODE becomes readable. *(Replicated — ext ~20100,
2026-11-30.)*

**2. SWD: write payload to SRAM.**
With SWD now alive, upload `bin/payload_f2.bin` to `0x20000000` and verify. VDD stays up —
no power cycle — so the image is resident for the rest of the chain.

**3. SWD: `SYSRESETREQ` with BOOT0 HIGH → SRAM-boot runs `_stage1`.**
A *warm* reset (not a power cycle), so the SRAM payload survives. Chip boots from SRAM and
runs the payload's `_stage1`, whose only job is to **arm the FPB** — remap the reset vector
to point at `_stage2`. **Verify** `FP_CTRL` shows enabled. The glitched RDP1 state and the
FPB registers both survive this warm reset.

**4. Release the debugger fully.**
Close SWD + USB-reset the ST-Link. Flash reads are only *permitted by the hardware* when the
debugger is closed and the CPU runs from flash. (This is why our earlier debugger-driven stub
reads hardfaulted — the open DP forbade the flash read.)

**5. BOOT0 LOW + NRST pulse → flash-boot, FPB redirects into `_stage2`.**
Another warm reset, this time booting from flash. The CPU fetches the reset vector, but the
armed FPB intercepts it and redirects PC into `_stage2` (still resident in SRAM). `_stage2`
now executes **in flash-boot context**, where CPU reads of flash are legal at RDP1.

**6. UART: `0x55` autobaud → greeting → `CMD_READCRC` dump.**
`_stage2` brings up USART1 (PA9/PA10 via FTDI). Host sends `0x55`; the payload autobauds and
greets back (the ">5 bytes" check = alive and executing). Then `CMD_READCRC (0x04)` + addr +
len streams flash back with a CRC32 verified via `zlib.crc32`. Dump targets:
  - storage sector 2 `0x08008000-0x0800BFFF` **or** sector 3 `0x0800C000-0x0800FFFF`
  - OTP entropy block `0x1FFF7860` (32 bytes)
  - UID `0x1FFF7A10`
These feed the offline PIN crack (Phase 2).

---

## Status

- **Step 1 (downgrade) and the step-6 handshake: replicated.** Downgrade lands; the
  `0x55`→greeting is 7/7.
- **Real remaining blocker is steps 3→5:** getting `_stage2` to actually execute in
  flash-boot context and return CRC-valid flash — the FPB arm/redirect across the two warm
  resets. This is NOT glitch tuning.

## Open item to pin (don't assert from inference)

Grand's headline is "full flash with **two** glitches." Our port flow above shows **one**
injection glitch (the downgrade) plus the FPB mechanism doing the rest with no second crowbar
shot — which matches the picopwner / Obermaier FPB-on-RDP1 result (FPB alone suffices once
you're at RDP1). Whether Grand's second "glitch" is a distinct injection or just the
two-warm-reset FPB dance counted loosely needs checking against notebook cell 29 before we
firm up the mechanism claim.

---

*Living doc. Keep in sync with `fpb_jg_dump.py`, `FINDINGS.md` (CURRENT STATE), and
`wiring-current.md`. Created 2026-12-01.*
