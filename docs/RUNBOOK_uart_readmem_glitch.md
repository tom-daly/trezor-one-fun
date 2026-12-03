# Runbook — dump & crack a new chip via the UART Read-Memory glitch

> Scripts and sibling docs referenced here live in `../storage-sim/`; run the commands from `storage-sim/`.

End-to-end procedure for recovering the owner's PIN/seed from a locked (behavioral-RDP1)
STM32F2 Trezor One **TEST** chip using the bootloader **Read Memory** voltage-glitch, then the
offline PIN crack. Method/params only — put no device UID/OTP/PIN/seed in this file.

Sources this consolidates: `bl_glitch_read.py` (recipe), `RDP1_TO_DUMP.md` (chip-c story),
`FINDINGS.md` (param history + traps), `wiring-current.md` (rig). Read those for detail.

> ⚠️ Every glitch shot can corrupt an **option byte** (~1 in ~19,200 observed). The dangerous
> variant flips the **RDP byte → 0xAA → RDP0 regression → MASS ERASE** of main flash. Keep
> `S2_STOP_BARE=1` always, run `opt_check.py` after any run that hit a bare-ACK, and get the
> owner's OK before glitching a chip whose storage you still need. See [[test-chip-changed-by-glitching]].

---

## 0. Prerequisites (read `wiring-current.md` first; measure, don't assume)

- Chip is at **behavioral RDP1** (SWD may attach; bootloader answers `0x7F→0x79` but **NACKs Read
  Memory** with `0x1F`). A real RDP2 target must be downgraded first (see `joe-fpb-approach.md`).
- **BOOT0 high + BOOT1 low AT THE CHIP** at power-on → the chip enters its ROM bootloader on USART1.
  Verify the Pico drives actually reach pins 60/28 — the drivers can be good but the wire→pin
  junction intermittent. Tool: `boot_toggle_check.py` (anti-phase toggle, meter pins 60 & 28).
- Rig: CW-Lite crowbar on VCAP (pin 31); Pico GP12=BOOT0, GP13=BOOT1, GP14=mux EN; Siglent TRIG
  OUT→tio3 anchor; **CW tio1 = UART RX line (trigger tap), tio2 = UART TX**, both inputs (never drive).
- Logic analyzer D1 on the chip's **TX line** — the data phase is captured here (see §3).
- ONE live xterm titled `DUMP CHAIN (live)` tailing `glitch-results/live.log`; run through
  `livewrap.sh <log> <cmd>` so it mirrors. (CLAUDE.md "CAMPAIGN RUNS".)

## 1. Confirm the bootloader + locate the window (land before you hammer)

1. `opt_check.py` (READ-ONLY SWD) — record the baseline option register (RDP byte, nWRP).
2. Confirm a clean power-on reaches the bootloader: `0x7F → 0x79`, Get (v3.1), Get ID `0x0411`,
   Read Memory → `0x1F` (NACK). After an NRST the bootloader only accepts `0x7F` from ~100 ms on
   (none at 80 ms, all at 120 ms) → `S2_SETTLE ≥ 0.12` (0.15 is the conservative value; 0.12 worked here).
3. **Locate**: sweep the window wide to land a read before hammering a narrow one
   (`bl_window_check.py`, or `bl_glitch_read.py` with a wide `S2_MIN/S2_MAX` and `S2_HOT` empty).
   A null result on a *guessed* window proves nothing — only that window.

## 2. The glitch read (`bl_glitch_read.py`)

The shot: **NRST → `0x7F`→`0x79` → arm → send `0x11 0xEE` (Read Memory) → glitch in-window → read reply.**
An `ACK (0x79)` to the command means the `rdp_is_active` software check was skipped
(`cmd_ReadMemory → recv_addr4 → rdp_is_active → cbnz → NACK` in the ROM; the glitch corrupts that
branch). Then address/count stages, then the data clocks out on TX.

**Proven recipes (this rig, 2026-12-02; both landed real reads):**

| clkgen | window (after UART trig edge) | REPEAT | width/offset | notes |
|---|---|---|---|---|
| 166.67 MHz (6 ns) | 180.0–181.5 µs | 6 (36 ns) | w40 / off −45 | enable_only, crowbar hp+lp |
| 181.80 MHz (5.5 ns) | 180.0–181.75 µs (ext ~32724–33042) | 6 | hp+lp | landed storage + OTP + UID |

Hot sub-window to chase for a *full* read (not just a command ACK): the "count-stage" instant where
the bytes actually clock out (seen ~ext 30009 / 180.9 µs leaking `NRC2…`).

**Command (through livewrap, STOP_BARE on):**
```
S2_SHOTS=4000 S2_MIN=180.0 S2_MAX=181.75 S2_CLKGEN=181.8e6 S2_WMIN=6 S2_WMAX=6 \
S2_ADDR=<first addr> S2_BLOCKS=<n> S2_PLAN=<addr1,addr2,...> S2_PLAN_TRIES=30 \
S2_SETTLE=0.12 S2_COOLDOWN=0.06 S2_STOP_BARE=1 \
./livewrap.sh glitch-results/<date>_read.log /home/tdaly/.cwvenv/bin/python -u bl_glitch_read.py
```
Key env knobs (all `S2_`): `MIN/MAX` (µs window), `CLKGEN`, `WMIN/WMAX` (REPEAT), `ADDR/N/BLOCKS`
(the set), `PLAN`/`PLAN_TRIES` (priority addresses for the first flips), `HOT`/`HOT_W`/`HOT_SHARE`
(concentrate shots), `STOP_BARE` (halt at the option-byte-write class), `RESET_EVERY`, `SETTLE`,
`COOLDOWN`, `OVERLAP` (seam double-read).

**Read targets** (all need the glitch — the ROM gates every address via `rdp_is_active`):
- storage sector 2 `0x08008000` (16 KB) — holds the active NORCOW; sector 3 `0x0800C000` is usually erased.
- OTP randomness block 3: read the `0x1FFF7800` block (the 32 bytes live at offset `0x60` = `0x1FFF7860`).
- UID: read the `0x1FFF7A00` block (the 12 bytes live at offset `0x10` = `0x1FFF7A10`).

**Data capture:** the chip autobauds at one of ~7 rates per boot, so the FTDI copy is often short/garbled;
the **logic-analyzer D1 bytes are authoritative**, the FTDI copy is a second witness. Saved pieces:
`bl_read_<stamp>_<ADDR>.bin`; short/odd reads land as `bl_partial_*.txt`.

**Gotcha — driving the read loop:** the script stops when the `S2_ADDR/S2_BLOCKS` set is already
saved, so `S2_PLAN` re-reads only fire while the set still has an *uncovered* block. To re-read an
already-saved block, point `S2_ADDR` at an uncovered address (e.g. a blank tail block) and list the
real targets in `S2_PLAN`.

## 2b. Verify reads are byte-exact (REQUIRED — errors are silent)

A single glitch read can be stably *wrong* in multiple bytes; the PIN crack then fails with no clue.
**Read each critical block ≥2× and require byte-identical copies** before trusting it
(the campaign's seam-check discipline). Confirmed this session: one bad read → no PIN ever matches.

## 3. Assemble + parse the storage (`bl_norcow_parse.py`)

```
python bl_norcow_parse.py glitch-results --out glitch-results/storage_s2.bin
```
Confirms magic `NRC2`, **storage version 4, 5, or 6** (test chip from `make_storage.py` = v4;
FW 1.13.1 = v5; **FW 1.14.1 = v6**). On a Trezor One (no secure element) the EDEK_PVC KDF is
**identical across v5 and v6** (1.14.1 renamed `stretch_pin`→`mcu_pin_stretch` but the no-SE path is
byte-for-byte the same; the Optiga/Tropic additions compile out), so `decrypt_storage.py`'s
`version>=5` branch handles v6 unchanged. `decrypt_storage.py` selects the KDF by the version it reads.
Walks items, names them. You need the **active EDEK_PVC** entry
(norcow key `0x0002`, 60 bytes = `storage_salt(4) ‖ EDEK/ESAK(48) ‖ PVC(8)`). NORCOW is copy-on-write
— the *last* valid `0x0002` is the live one. `0x0102` is the (DEK-)encrypted mnemonic.

## 4. Offline crack

`hardware_salt = SHA256(UID[12] ‖ OTP_block3[32])` (firmware `collect_hw_entropy` → `storage_init`).
KDF: **v5** (storage version 5) = `kek = PBKDF2-HMAC-SHA256(pin, hardware_salt‖storage_salt, 20000, 32B)`,
`keiv = 12 zero bytes`; **v4** = `PBKDF2(...,10000, dkLen=44)` → `kek=dk[:32], keiv=dk[32:44]`.
Verify: ChaCha20-Poly1305 (IETF, no AAD) over `ekeys`, PIN correct iff first 8 tag bytes == PVC → DEK.

- CPU: `decrypt_storage.py storage_s2.bin --uid <hex> --otp3 <hex> --kdf both (--pin N | --mask 12??5? | --brute 0000-9999)`
  (Trezor keypad = digits **1-9**; add `--alphabet 0123456789` only if a 0 is possible.)
- Diagnose a non-match: `crack_diagnose.py` (single-byte error locator) + `kdf_sweep.py` (KDF-param sweep).
  If both are null and data is read-verified, the PIN itself is wrong / wrong device.
- Validate the pipeline against the real firmware once: `validate_against_firmware.py`
  (builds `trezor-firmware-legacy-v1.13.1/storage` into libtrezor-storage.so; dummy vectors).
- GPU (for long PINs): `pin-finder/` (CUDA, sm of the card; `make gpu SM=NN`, `make selftest`,
  `./pin-finder --image storage_s2.bin --uid <hex> --otp3 <hex> --kdf 5 --len N` or `run_search.sh`).
  ~442 k cand/s on an RTX 4090; 9^10 (10-digit, 1-9) ≈ ~2.2 h. Shard by fixing a leading digit
  (`--mask d?????????`) across GPUs if needed. Firmware MAX_PIN_LEN = 50.

## 5. Cleanup / safety

- After any run that reported a bare-ACK / "option-byte handler may have run": `opt_check.py`,
  compare the RDP byte to baseline. RDP still non-0xAA ⇒ storage intact.
- Destroy any rented GPU box when done (billing). Keep device dumps/keys OUT of git (`.gitignore`
  excludes `*.bin`, glitch-results read-data).

## Session traps worth remembering (2026-12-02)

- `run_search.sh` auto-bench parse can fail (mawk `**`, or bench-line format) → pass `--rate N`.
- `pin-finder` relative `--image data/..` breaks when a wrapper `cd`s into the binary dir → use an
  absolute image path.
- Rented CUDA *devel* image needs `pip install pycryptodome` for `gen_vector.py` (selftest/e2e).
- vast.ai proxy SSH on a cheap/residential host can refuse for 10 min → prefer a **datacenter**
  offer (`datacenter=true reliability>0.98`).

*Living doc — update when the proven params, rig, or tooling change.*
