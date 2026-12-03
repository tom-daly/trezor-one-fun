# Trezor One legacy-storage GPU PIN pin-finder

Self-contained offline pin-finder for a **Trezor One** legacy *encrypted storage*
PIN. Given the device's `EDEK_PVC` entry plus its `UID` and `OTP` block 3, it
runs the exact firmware key-derivation (PBKDF2-HMAC-SHA256) and PIN verification
(ChaCha20-Poly1305 PVC check) across a PIN search space on an NVIDIA GPU and
prints the PIN.

Built and tuned for an **RTX 2070 (Turing, compute capability sm_75, CUDA)**.
Nothing here touches hardware, serial, glitch or scope equipment — it is a pure
offline compute tool. No network access at runtime; no device data baked in.

> This recovers the PIN for storage data **you already possess** (a flash dump of
> your own device). It does not talk to a Trezor and does not bypass the device's
> on-chip retry limiter.

---

## What it computes (must match the firmware exactly)

Input: the 60-byte `EDEK_PVC` norcow entry (key `0x0002`):

```
storage_salt(4) || ekeys(48) || pvc(8)
```

plus `UID` (12 bytes) and `OTP` block 3 (32 bytes). Then:

```
hardware_salt = SHA256( UID[12] || OTP[32] )          # 44 input bytes
salt          = hardware_salt(32) || storage_salt(4)  # ext_salt is NULL on Trezor One
```

> **UID word order — read this before a real run.** `UID[12]` here is **not** the memory order of a
> dump of `0x1FFF7A10`. The firmware calls ST's `desig_get_unique_id()`, which stores the words from
> the top address down: `UID[0] = *(uint32_t *)0x1FFF7A18`, `UID[1] = *0x1FFF7A14`,
> `UID[2] = *0x1FFF7A10` (read out of the 1.13.1-based and the 1.14.1 firmware images on 2026-12-02).
> So when `--uid` is copied from a dump of `0x1FFF7A10`, pass **`--uid-dump-order`** (it reverses
> the three words), or reverse them yourself: `uid[8:12] + uid[4:8] + uid[0:4]`.
> Hashing the dump order gives a wrong salt and a clean "not found": it cost a full day on two real
> chips on 2026-12-02 (every search of that day, including a 9-place GPU sweep, used it). With the
> words in the firmware order the owner's PINs opened both storages at once.
> Without the flag the hex is taken as given, in the firmware order (the self-test vectors are built
> that way and stay valid).

Two KDF variants (auto-selected from the storage version, or forced with `--kdf`):

* **v5** (storage version 5, current):
  `kek = PBKDF2-HMAC-SHA256(PIN, salt, iters=20000, dkLen=32)`, `keiv = 12 zero bytes`.
* **v4** (version <= 4):
  `dk = PBKDF2-HMAC-SHA256(PIN, salt, iters=10000, dkLen=44)`,
  `kek = dk[0:32]`, `keiv = dk[32:44]`.

PIN check (RFC 7539 ChaCha20-Poly1305, 12-byte nonce = `keiv`, **no AAD**):
the one-time Poly1305 key is ChaCha20 block 0 under `(kek, keiv)`; compute the
Poly1305 tag over the ciphertext `ekeys`; the PIN is correct iff
`tag[0:8] == pvc`. (Decrypting `ekeys` is not needed just to test a PIN — only
the tag is, which is what the firmware's PVC is.)

This mirrors the committed CPU reference `../decrypt_storage.py`
(`_kek_keiv` / `try_pin`) and the firmware `../reference/storage_storage.c`
(`set_pin`, `stretch_pin`, `derive_kek_v4`, `decrypt_dek`). The CPU build here
has been cross-checked against `decrypt_storage.py` for both v4 and v5.

---

## Files

| File | Purpose |
|------|---------|
| `crypto.h` | All crypto primitives (SHA-256, HMAC, PBKDF2, ChaCha20, Poly1305, AEAD tag). Every function is `HD` = host+device, so the **same source compiles into the CUDA kernel and the CPU/test binaries**. |
| `trezor_pin.h` | `trezor_pvc_check()` (one candidate -> PIN correct?) and `mask_expand()` (candidate index -> PIN). Host+device. |
| `crack_host.h` | Host-only: hex parsing, NORCOW image walk to extract `EDEK_PVC` (ported from `../bl_norcow_parse.py`), target build, mask/length parsing, CLI. |
| `pin_finder.cu` | **CUDA** pin-finder: kernel (one thread = one candidate) + host chunked enumeration. |
| `pin_finder_cpu.c` | CPU build of the pin-finder — same device code in a host loop. End-to-end oracle and `selftest` reference. |
| `test_vectors.c` | Primitive KAT against published vectors (FIPS-180, RFC 4231, PBKDF2-HMAC-SHA256, RFC 7539). Runs with no GPU. |
| `gen_vector.py` | Generates known-answer `(storage_salt, ekeys, pvc)` + a NORCOW image for a chosen PIN and hardware salt. Self-contained (hashlib + pycryptodome). |
| `run_cpu_e2e.sh` | End-to-end CPU test (no GPU): generate a vector, show the CPU pin-finder finds the PIN. |
| `selftest.sh` | **Run on the 2070.** Cross-checks the GPU kernel against the CPU reference on known vectors before any real run. |
| `Makefile` | `cpu`, `gpu`, `test`, `selftest`, `clean`. |

---

## Approach: CUDA-C (not PyCUDA/Numba)

Chosen for performance and, more importantly, for a **single shared crypto
source**. `crypto.h`/`trezor_pin.h` are compiled unchanged into both the GPU
kernel and the CPU/test binaries via one `HD` (`__host__ __device__`) macro.
That means the no-GPU primitive KATs and the end-to-end CPU test exercise the
*identical arithmetic* the kernel runs — so passing them on a machine with no
GPU is strong evidence the kernel is correct, and `make selftest` on the 2070
confirms it bit-for-bit. A PyCUDA/Numba port would have reimplemented the
crypto in a second language, losing that guarantee. Handoff is just
`nvcc` + `make`.

---

## Dependencies

* **GPU build:** NVIDIA CUDA Toolkit (`nvcc`), tested target arch `sm_75`
  (RTX 2070). CUDA 10.1+ works; 11.x/12.x recommended. A matching NVIDIA driver
  for your CUDA version.
* **CPU build + tests:** a C11 compiler (`gcc`/`clang`). No third-party libs.
* **`gen_vector.py`:** Python 3 + `pycryptodome` (`pip install pycryptodome`).
  Only needed to generate test vectors, not for a real crack.

For a different GPU, override the arch: `make gpu SM=86` (Ampere), `SM=89`
(Ada), etc.

---

## Build

```bash
make cpu       # CPU pin-finder + KAT test (no CUDA needed)
make gpu       # CUDA pin-finder  (needs nvcc; defaults to sm_75)
make all       # both
```

## Verify BEFORE trusting it

```bash
# No GPU required: primitive vectors + end-to-end CPU crack of a generated PIN
make test

# On the RTX 2070: cross-check the GPU kernel against the CPU reference
make selftest
```

`make selftest` must print `selftest: N passed, 0 failed` /
`safe to run a real search` before you rely on the GPU build.

---

## Run

Provide the storage either as a raw NORCOW image (`--image`) or as the 60-byte
`EDEK_PVC` directly (`--edek <120 hex>`), plus `--uid` (and `--otp3`, default
all-`0xFF`). Choose a search space with a mask or a length range.

```bash
# length range: all 6-digit PINs (keypad digits 1-9)
./pin-finder --image storage.bin --uid 00112233... --len 6

# length range min..max
./pin-finder --image storage.bin --uid 00112233... --len-min 4 --len-max 9

# hashcat-style mask: '?' = unknown digit, other chars fixed
./pin-finder --image storage.bin --uid 00112233... --mask '1?3?5?7?'

# EDEK hex instead of an image, forcing the v4 KDF
./pin-finder --edek <120hex> --uid 00112233... --kdf 4 --len 4
```

Options:

* `--image <file>` NORCOW storage image (magic `NRC2`), or `--edek <120 hex>`.
* `--uid <24 hex>` (required, 12 bytes).
* `--otp3 <64 hex>` OTP block 3 (default 32 x `0xFF`).
* `--mask <str>` fixed digits with `?` for unknown positions, OR
* `--len N` / `--len-min A --len-max B` enumerate all lengths in range.
* `--alphabet <digits>` digits tried for each `?`. **Default `123456789`** —
  the Trezor keypad has no `0`. Use `--alphabet 0123456789` to include `0`.
* `--kdf 4|5` force a KDF variant (default: auto from storage version, else v5).
* `--bench N` time N candidates and print candidates/second, then exit.

PIN length is up to 10. Output on success:
`*** PIN FOUND: <pin>  (KDF v5, <t>s)`.

### Search-space sizes (alphabet 1-9)

| length | candidates (9^L) |
|-------:|-----------------:|
| 4 | 6,561 |
| 6 | 531,441 |
| 8 | 43,046,721 |
| 9 | 387,420,489 |
| 10 | 3,486,784,401 |

A mask with *k* unknown positions is `9^k` (or `alphabet^k`).

---

## Performance estimate (RTX 2070)

Each candidate is dominated by **one PBKDF2-HMAC-SHA256 at 20000 iterations**
(v5) = ~2 x 20000 = ~40,000 SHA-256 compressions, plus one cheap ChaCha20 block
and a Poly1305 over 64 bytes. (v4 is 10000 iters x 2 output blocks, similar.)

An RTX 2070 does on the order of 10^10 raw SHA-256 compressions/s. Dividing by
~40k compressions/candidate gives a **rough estimate of ~1.5 x 10^5 – 2.5 x 10^5
candidates/s**. This is an *estimate to confirm with your own `--bench` on the
2070*, not a measured figure — real throughput depends on occupancy, registers,
clocks and the compiler.

Grounding: the single-threaded **CPU** build here measured ~96 cand/s
(~3.8M SHA-256 compressions/s/thread, scalar, no SHA-NI) on this dev machine —
consistent with the per-candidate cost above, and the GPU's thousands of cores
are expected to land in the range quoted.

Implied wall-clock at an assumed 2 x 10^5 cand/s (confirm with `--bench`):

| space | candidates | ~time |
|------|-----------:|------:|
| 6 digits (9^6) | 5.3e5 | ~3 s |
| 8 digits (9^8) | 4.3e7 | ~4 min |
| 9 digits (9^9) | 3.9e8 | ~32 min |
| 10 digits (9^10) | 3.5e9 | ~5 h |

So full 1-9 spaces up to ~9 digits are very practical; 10 digits is feasible
over hours. Narrow the space with a mask whenever you know any digits.

```bash
./pin-finder --edek <120hex> --uid <24hex> --bench 2000000   # measure YOUR 2070
```

---

## Notes / limitations

* **The GPU path is not exercised on the build machine if it has no GPU.** The
  CPU KATs + end-to-end test prove the shared crypto/PVC code; `make selftest`
  on the 2070 proves the kernel wiring (indexing, launch, result readback)
  against that same reference. Run it first.
* Alphabet defaults to **1-9** (Trezor keypad). Add `0` only if your device
  allowed it.
* The host enumerates the space in chunks of 2^22 candidates per launch and
  stops at the first match (one atomic winner). For multi-GPU or resuming, split
  the mask/length set across runs.
* `gen_vector.py` is for self-tests only. Never paste real device UID/OTP/PIN
  into any file in this directory; the tests use self-generated random vectors.
* No `ext_salt` (always NULL on Trezor One) and no Optiga path (Trezor One has
  no secure element) — matches the firmware for this device.
