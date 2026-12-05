# Runbook — dump & crack a new chip via the UART Read-Memory glitch

> Scripts and sibling docs referenced here live in `../storage-sim/`; run the commands from `storage-sim/`.

End-to-end procedure for recovering the owner's PIN/seed from a locked (behavioral-RDP1)
STM32F2 Trezor One **TEST** chip using the bootloader **Read Memory** voltage-glitch, then the
offline PIN crack. Method/params only — put no device UID/OTP/PIN/seed in this file.

Sources this consolidates: `bl_glitch_read.py` (recipe), `RDP1_TO_DUMP.md` (chip-c story),
`FINDINGS.md` (param history + traps), `wiring-current.md` (rig). Read those for detail.

> ⚠️ Every glitch shot can corrupt an **option byte** (one write in ~19,200 shots on 2026-12-02, measured
> `FLASH_OPTCR 0x0FFFFFED -> 0x0555FFED`, nWRP only). The dangerous variant dispatches into the
> bootloader's Readout-Unprotect routine: **RDP byte → 0xAA → MASS ERASE** of main flash. So: **never
> 42 ns** (REPEAT 7 at 166.67 MHz; it produced that event class 9 times in ~300 shots against 7 in
> ~19,700 at 36 ns), keep `S2_STOP_BARE=1` always, run `opt_check.py` after **every** stage, and get
> the owner's OK before glitching a chip whose storage you still need. See [[test-chip-changed-by-glitching]].

**Checked against the bench record of 2026-12-02 (11:37–19:40, incl. the morning flip history cited in §1.4); corrections are marked "(corrected)".**

---

## Order of operations for a new chip (added 2026-12-02 19:35; each step is detailed below)

| # | Step | Tool | Passes when |
|---|---|---|---|
| 1 | Rig on the bus | `lsusb` | ChipWhisperer (2b3e:ace2), FTDI, Saleae analyzer, ST-Link, Pico all listed |
| 2 | **State of the chip** | `opt_check.py` (read-only) | option register reads `0x0FFF..ED` with RDP byte **0xFF**; RDP byte **0xCC = real RDP2 → stop, see §0**; RDP byte **0xAA = level 0, unprotected → do NOT fire; go to row 2b** |
| 2b | Unprotected chip (RDP byte 0xAA) | `NAME=chip-N ./livewrap.sh <log> … swd_dump.py` | whole flash, OTP, UID, option bytes read over SWD in 5 s; both storage sectors read twice: `IDENTICAL`. Then jump to step 9. (chip 4 and chip 5, 2026-12-02. If `opt_check.py` says the debugger does not attach right after a swap, run it again once, or `bl_plain.py`: at level 0 its Read Memory answers **with data and no glitch**.) **CAUTION: `0xAA` is safe here only on a chip you have NOT yet fired. The dangerous glitch class also drives RDP → `0xAA` as a mass-erase (top warning, §5) — so an `0xAA` that appears mid- or post-campaign is an erased chip, storage gone, not a factory-unprotected part. Compare against the step-2 baseline before trusting it.** |
| 3 | Bootloader reachable | `bl_plain.py` | `0x7F → 0x79`, Get, Get ID `0x0411`, Read Memory → `0x1F` |
| 4 | UART timing | `WC_RESET=1 WC_N=60 ./livewrap.sh <log> … bl_window_check.py` | command pair ends **181.9 µs** after the trigger edge |
| 5 | **Locate the pulse length** | `./bl_length_scan.sh` (≈ 15 min) | one length gives clean flips ("READ … 256 bytes"); every flip already continues the dump |
| 6 | Dump at that length | `bl_glitch_read.py` (§2) | OTP `0x1FFF7800`, UID `0x1FFF7A00`, storage `0x08008000` + the blocks to the end of the item chain; `opt_check.py` after each stage |
| 7 | Second pass | `bl_glitch_read.py` with `S2_PLAN=` the same blocks | every block has two byte-identical reads ("seam check … IDENTICAL") |
| 8 | Check + archive | `bl_pinlog_check.py`, `bl_norcow_parse.py`; copy the pieces to `chips/<name>/dumps/<date>_uart_readmem_glitch/` | PIN log passes the firmware's rules; item chain ends at free space |
| 9 | Crack | §3–§4 | — |

`opt_check.py` also after any bare-ACK event, and once more at the end of the day.

---

## 0. Prerequisites (read `wiring-current.md` first; measure, don't assume)

- Chip is at **behavioral RDP1** (SWD may attach; bootloader answers `0x7F→0x79` but **NACKs Read
  Memory** with `0x1F`). **Establish this first, it decides everything else (corrected):** `opt_check.py`
  on the new chip. RDP byte `0xCC` (register `0x0FFFCCED`) = real RDP2: the debug port and the system
  bootloader are disabled, nothing in this runbook can run. The test chip reached the level-1 state
  (`0x0FFFFFED`) through an **uncontrolled** glitch event on 2026-12-01 22:11 (during the option-byte
  hunt at REPEAT 9–12); **there is no recipe for that step yet** - Grand's downgrade as run on this rig
  gave SWD but never a working bootloader (see `joe-fpb-approach.md`, `PLAN_to_first_dump.md`).
- **BOOT0 high + BOOT1 low AT THE CHIP** at power-on → the chip enters its ROM bootloader on USART1.
  (corrected) The Pico answering `B0=1 B1=0` proves nothing about the chip. The proof is functional and
  needs no meter: power on with BOOT0 high / BOOT1 low and see `0x7F → 0x79` (`bl_plain.py`) — that
  answer needs BOTH pins at the chip (BOOT1 high selects the SRAM row, which stays silent). The chip
  in the socket must be the one you think: `bl_plain.py` reads nothing else, `opt_check.py` shows the
  DBGMCU ID (0x200F6411 = F205).
- Rig: CW-Lite crowbar on VCAP (pin 31); Pico GP12=BOOT0, GP13=BOOT1, GP14=mux EN; **CW tio1 = UART
  RX line (the trigger tap), tio2 = UART TX**, both inputs (never drive). (corrected) The Siglent is
  **not used** by this method — the trigger is the UART line itself, not TRIG OUT→tio3. Its CH1 probe
  must be **off VCAP** while firing (it damps the crowbar; October measured this). The logic analyzer
  takes the data phase (D1 = chip TX) and the timing check (D0 = host TX). The ChipWhisperer can drop
  off USB after ~2 h (it returns by itself in ~2 min); the script reconnects and continues.
- Logic analyzer D1 on the chip's **TX line** — the data phase is captured here (see §3).
- ONE live xterm titled `DUMP CHAIN (live)` tailing `glitch-results/live.log`; run through
  `livewrap.sh <log> <cmd>` so it mirrors. (CLAUDE.md "CAMPAIGN RUNS".)

## 1. Confirm the bootloader + locate the window (land before you hammer)

1. `opt_check.py` (READ-ONLY SWD, ~15 s) — record the baseline option register (RDP byte, nWRP) and
   the chip's state (see §0). Run it again after **every** stage and compare the whole register.
2. Confirm a clean power-on reaches the bootloader: `bl_plain.py` → `0x7F → 0x79`, Get (v3.1), Get ID
   `0x0411`, Read Memory → `0x1F` (NACK). After an NRST the bootloader only accepts `0x7F` from ~100 ms
   on (none at 80 ms, all at 120 ms) → `S2_SETTLE ≥ 0.12` (0.15 is the conservative value; 0.12 worked here).
3. `bl_window_check.py` (corrected: this is **not** a glitch sweep — it is the no-glitch check of the
   UART side). 60 exchanges with a reset before each (`WC_RESET=1 WC_N=60`): the command pair must end
   **181.9 µs after the trigger edge** (trigger = first rising edge of `0x11`, its end-of-start-bit) and
   the chip's first NACK must fall in 182–195 µs; it also lists the chip's baud classes (seven, one per
   boot). If the pair ends elsewhere, the trigger tap or the baud is wrong — fix that before firing.
4. **Locate the PULSE LENGTH (the step that was missing on 2026-12-02, added):** the length that
   flips cleanly is **not constant**. That day 36 ns flipped from 11:37 to 12:46 (9 flips in 8,797
   shots) and then no more (0 in ~1,500 aimed shots); 33 ns and 35 ns flipped at about 1 per 280
   shots from 13:58; by ~15:30 33 ns had gone dry too and came back at 15:39. **When ~1,000 shots give
   no clean flip, do not conclude the chip is "cold": scan 30–39 ns** (`bl_length_scan.sh`: 300 shots
   per length, uniform over the window, STOP_BARE on, `opt_check.py` between lengths; ~2 min each) and
   use the length that flips. 30 / 37 / 39 ns and a single crowbar driver gave nothing that day.
   The time window itself did not move all day (180.0–181.75 µs); "hot zones" in time were tried and
   did not beat the uniform window (the per-boot phase jitter of the receiver spreads a class's clean
   band over ~540 ns).

## 2. The glitch read (`bl_glitch_read.py`)

The shot: **NRST → `0x7F`→`0x79` → arm → send `0x11 0xEE` (Read Memory) → glitch in-window → read reply.**
An `ACK (0x79)` to the command means the `rdp_is_active` software check was skipped
(`cmd_ReadMemory → recv_addr4 → rdp_is_active → cbnz → NACK` in the ROM; the glitch corrupts that
branch). Then address/count stages, then the data clocks out on TX.

**Proven recipes (this rig, 2026-12-02; both landed real reads):**

| clkgen | window (after UART trig edge) | REPEAT | width/offset | notes |
|---|---|---|---|---|
| 166.67 MHz (6 ns) | 180.0–181.5 µs | 6 (36 ns) | w40 / off −45 | enable_only, crowbar hp+lp; **flipped 11:37–12:46 only** |
| 181.80 MHz (5.5 ns) | 180.0–181.75 µs (ext 32724–33042) | 6 (33 ns) | w40 / off −45 | same; flipped 13:58–14:34 (storage, OTP, UID) and 15:39–15:45 |
| 171.4 MHz (5.8 ns) | 180.0–181.75 µs | 6 (35 ns) | w40 / off −45 | same; flipped ~1 per 280 shots from 13:58 (alongside 33 ns) |
| any | — | **7 at 166.67 MHz = 42 ns: never** | | the bare-ACK / option-byte class |

The length is `REPEAT / clkgen`: other lengths are made by changing the clkgen at REPEAT 6
(30 ns = 200 MHz, 35 ns = 171.4 MHz, 37 ns = 162.2 MHz, 39 ns = 153.8 MHz). (corrected) There is no
"count-stage instant" to chase: **any ACK to the command means the check was passed**, and the data
then clocks out with no further glitch. The "count stage refused (`79 4e 52 43 32 …`)" lines of the
early runs were complete reads that the script of that hour rejected for lacking a checksum byte this
ROM never sends.

**Command (through livewrap, STOP_BARE on):**
```
S2_SHOTS=4000 S2_MIN=180.0 S2_MAX=181.75 S2_CLKGEN=181.8e6 S2_WMIN=6 S2_WMAX=6 \
S2_ADDR=<first addr> S2_BLOCKS=<n> S2_PLAN=<addr1,addr2,...> S2_PLAN_TRIES=2 \
S2_SETTLE=0.12 S2_COOLDOWN=0.06 S2_STOP_BARE=1 \
./livewrap.sh glitch-results/<date>_read.log /home/tdaly/.cwvenv/bin/python -u bl_glitch_read.py
```
Key env knobs (all `S2_`): `MIN/MAX` (µs window), `CLKGEN`, `WMIN/WMAX` (REPEAT), `ADDR/N/BLOCKS`
(the set), `PLAN`/`PLAN_TRIES` (priority addresses for the first flips), `HOT`/`HOT_W`/`HOT_SHARE`
(concentrate shots; give them in µs — `u180.50-180.62` — cycle numbers change with the clkgen),
`STOP_BARE` (halt at the option-byte-write class), `RESET_EVERY`, `SETTLE`, `COOLDOWN`, `OVERLAP`
(seam double-read). `S2_PLAN_TRIES` = flips without data allowed per planned address before it is
skipped: leave it at 2 for an address that may be refused (only a real ACK counts as an attempt);
30 is harmless for plain re-reads.
(corrected) One flip = **one 256-byte block**: a second, unglitched read in the same session gave no
data (measured once), so the script resets, re-syncs and fires again for every block. About one clean
flip per 280 shots at the right length → ~1.5 min per block at 3.2 shots/s.

**Read targets** (all need the glitch — the ROM gates every address via `rdp_is_active`):
- storage sector 2 `0x08008000` (16 KB) — holds the active NORCOW; sector 3 `0x0800C000` is usually erased.
- OTP randomness block 3: read the `0x1FFF7800` block (the 32 bytes live at offset `0x60` = `0x1FFF7860`).
- UID: read the `0x1FFF7A00` block (the 12 bytes live at offset `0x10` = `0x1FFF7A10`).

**Data capture:** the chip autobauds at one of ~7 rates per boot (115,100–120,300 baud, one idle bit
between frames). (corrected) The FTDI at 115,200 receives these frames completely — its copy agreed
with the analyzer in every clean read — but the **logic-analyzer D1 bytes are authoritative** (they
do not depend on that tolerance), the FTDI copy is a second witness. Saved pieces:
`bl_read_<stamp>_<ADDR>.bin`; reads that did not complete land as `bl_partial_*.txt` + `bl_tx_*.csv`.

**Driving the read loop:** (corrected 19:35) the script used to stop as soon as the `S2_ADDR/S2_BLOCKS`
set was covered, even with `S2_PLAN` entries still pending; it now runs the plan first and stops when
the set is covered **and** the plan is used up. The set (`S2_ADDR`, `S2_BLOCKS`) is the contiguous
run the loop works through with a 16-byte overlap ("seam check: … IDENTICAL" at every seam); the plan
is for single blocks anywhere (other regions, re-reads). On the test chip the whole used area was
`S2_ADDR=0x08008000 S2_BLOCKS=5` (the item chain ended at +0x3F4).

## 2b. Verify reads are byte-exact (REQUIRED — errors are silent)

A single glitch read can be stably *wrong* in multiple bytes; the PIN crack then fails with no clue.
**Read each critical block ≥2× and require byte-identical copies** before trusting it
(the campaign's seam-check discipline). Confirmed this session: one bad read → no PIN ever matches.

## 3. Assemble + parse the storage (`bl_norcow_parse.py`)

```
python bl_norcow_parse.py glitch-results --out glitch-results/storage_s2.bin
```
Confirms magic `NRC2`, **storage version 4, 5, or 6** (test chip from `make_storage.py` = v4;
FW 1.13.1 = v5; **FW 1.14.1 = v6**). (added) Also read the flag item `0x0007` (STORAGE_UPGRADED):
bytes `a5 69 5a c3` = TRUE_WORD → the PIN was stretched with the v5 KDF; bytes `5a 96 a5 3c` =
FALSE_WORD (the test chip's) → the version was raised without an unlock, so keep `--kdf both`. On a Trezor One (no secure element) the EDEK_PVC KDF is
**identical across v5 and v6** (1.14.1 renamed `stretch_pin`→`mcu_pin_stretch` but the no-SE path is
byte-for-byte the same; the Optiga/Tropic additions compile out), so `decrypt_storage.py`'s
`version>=5` branch handles v6 unchanged. `decrypt_storage.py` selects the KDF by the version it reads.
Walks items, names them. You need the **active EDEK_PVC** entry
(norcow key `0x0002`, 60 bytes = `storage_salt(4) ‖ EDEK/ESAK(48) ‖ PVC(8)`). NORCOW is copy-on-write
— the *last* valid `0x0002` is the live one. `0x0102` is the (DEK-)encrypted mnemonic.

## 4. Offline crack

`hardware_salt = SHA256(UID[12] ‖ OTP_block3[32])` (firmware `collect_hw_entropy` → `storage_init`),
**with the UID's three words in the order the firmware reads them — NOT in the order of a memory dump.**
ST's `desig_get_unique_id()` stores the words from the top address down: `UID[0]` = the `0x1FFF7A18`
word, `UID[1]` = `0x1FFF7A14`, `UID[2]` = `0x1FFF7A10` (read out of the 1.13.1-based and of the
official 1.14.1 firmware images on 2026-12-02). A block read at `0x1FFF7A00` starts with the
`0x1FFF7A10` word, so its 12 UID bytes at offset `0x10` must be **word-reversed** before hashing:
`uid[8:12] + uid[4:8] + uid[0:4]`. Hashing the dump order is a silent negative: it produced every
"PIN not found" of 2026-12-02 on two real chips (including a 9-place GPU sweep). With the words
reversed, the owner's PIN opened both storages at once.
KDF: **v5** (storage version 5) = `kek = PBKDF2-HMAC-SHA256(pin, hardware_salt‖storage_salt, 20000, 32B)`,
`keiv = 12 zero bytes`; **v4** = `PBKDF2(...,10000, dkLen=44)` → `kek=dk[:32], keiv=dk[32:44]`.
Verify: ChaCha20-Poly1305 (IETF, no AAD) over `ekeys`, PIN correct iff first 8 tag bytes == PVC → DEK.

- CPU: `decrypt_storage.py storage_s2.bin --uid <hex> --otp3 <hex> --kdf both (--pin <PIN> | --mask <pattern> | --brute 0000-9999)`
  (Trezor keypad = digits **1-9**; add `--alphabet 0123456789` only if a 0 is possible.)
  Since 2026-12-02 21:10 `--uid` takes the 12 bytes **as dumped** and reverses the words itself
  (`hw_salt_from_dump`; `--uid-firmware-order` if they are already reversed). Same for `crack_brute.py`,
  `kdf_variant_sweep.py`, `pin_try_variants.py`.
- Diagnose a non-match: first the UID word order (`pin_try_variants.py <image> --pin N --uid <dump hex>
  --otp3 <hex>` tries the stock rule and ~40 other salt / iteration / structure variants for one known
  PIN in seconds), then `crack_diagnose.py` (single-byte error locator) + `kdf_sweep.py` (KDF-param sweep)
  — these two hash `--uid` **as given**, so hand them the word-reversed hex. If all are null and the data
  is read-verified, the PIN itself is wrong / wrong device.
- Validate the pipeline against the real firmware once: `validate_against_firmware.py`
  (builds `trezor-firmware-legacy-v1.13.1/storage` into libtrezor-storage.so; dummy vectors). NOTE: it
  hands the salt to the library itself, so it proves the KDF only — not how `trezor.c` composes the
  salt (that is where the 2026-12-02 fault was; the real-chip proof is two storages opening).
- GPU (for long PINs): `pin-finder/` (CUDA, sm of the card; `make gpu SM=NN`, `make selftest`,
  `./pin-finder --image storage_s2.bin --uid <hex> --otp3 <hex> --uid-dump-order --kdf 5 --len N` or
  `run_search.sh`). `--uid-dump-order` reverses the words of a dump-order `--uid`; without it the hex
  must already be in the firmware order.
  ~442 k cand/s on an RTX 4090; 9^10 (10-digit, 1-9) ≈ ~2.2 h. Shard by fixing a leading digit
  (`--mask d?????????`) across GPUs if needed. Firmware MAX_PIN_LEN = 50.

## 5. Cleanup / safety

- `opt_check.py` after **every** stage (corrected), and always after a bare-ACK / "option-byte
  handler may have run": compare the **whole** register with the baseline. The 2026-12-02 write
  changed nWRP only; the RDP byte alone would have shown nothing. RDP still non-0xAA ⇒ storage intact.
- Destroy any rented GPU box when done (billing). Keep device dumps/keys OUT of git (`.gitignore`
  excludes `*.bin`, glitch-results read-data).

## Bench traps of 2026-12-02 (corrected/added)

- **No checksum follows the data** in this ROM's Read Memory: the count-stage ACK + N data frames is
  the complete answer. Five complete reads were thrown away by a script that demanded a 258th byte.
  Count frames on the analyzer before blaming the FTDI.
- **NORCOW on the F2 pads every item with zeros to a multiple of 4** (a 5-byte item takes 8): a
  parser that steps 5 bytes misreads the next header (cost an hour and a re-read).
- **Hot zones given in ext cycles** are a different time at another clkgen: give them in µs.
- A clean flip's first reply is a bare `0x79` too: a "stop at bare ACK" guard must look at whether
  data followed (the first version ended two runs right after their flip).
- Dirty replies (`1f 1f 11 11 79`, the Get response, `79 1f 1f`) are **not** flips: only a reply that
  starts with `0x79` may be followed with the address stage. Counting them as attempts skipped
  planned addresses in one run.
- The storage's PIN log can be checked without any key material: `bl_pinlog_check.py` (guard key,
  the "unused" word derived from it, entry format). Use it as the read-integrity check of block 0.
- **The UID is hashed in REVERSED word order.** `desig_get_unique_id()` stores the `0x1FFF7A18` word first,
  then `0x1FFF7A14`, then `0x1FFF7A10`; every tool that hashed the dump order of `0x1FFF7A10` could never
  match a real chip. This - not a bad read, not the PIN - was the cause of **every** "PIN not found" of
  2026-12-02 (two real chips, ~1.2 M CPU tries, a 9-place GPU sweep). Found by disassembling the firmware
  (§4). `validate_against_firmware.py` could not catch it: it hands the salt to the library directly. The
  lesson for each KDF input: derive it the way the *binary* does, and prove it on a storage whose PIN is
  known, before a long search.

## Session traps worth remembering (2026-12-02)

- `run_search.sh` auto-bench parse can fail (mawk `**`, or bench-line format) → pass `--rate N`.
- `pin-finder` relative `--image data/..` breaks when a wrapper `cd`s into the binary dir → use an
  absolute image path.
- Rented CUDA *devel* image needs `pip install pycryptodome` for `gen_vector.py` (selftest/e2e).
- vast.ai proxy SSH on a cheap/residential host can refuse for 10 min → prefer a **datacenter**
  offer (`datacenter=true reliability>0.98`).

*Living doc — update when the proven params, rig, or tooling change.*
