# STM32F205 Glitching and Memory Extraction Tools

> **Start here: [`PROJECT.md`](PROJECT.md)** — the project map: current method, current blocker, and
> the reading order for the living docs (`storage-sim/wiring-current.md`, `storage-sim/FINDINGS.md`).
>
> **Current method (as of 2026-12-02):** the **UART bootloader Read-Memory voltage glitch** — glitch
> the STM32 ROM bootloader's `rdp_is_active` check on each Read Memory command to dump flash/OTP/UID
> over USART1, then crack the PIN offline. This replaced the earlier Joe Grand RDP2→RDP1 downgrade +
> SRAM-payload dump, which is now history on the test chip (see PROJECT.md). The full end-to-end
> procedure — rig, window/length location, dump, verify, and offline crack — is the runbook:
> **[`docs/RUNBOOK_uart_readmem_glitch.md`](docs/RUNBOOK_uart_readmem_glitch.md)**.
>
> **Scope:** the chain is proven end-to-end on a **TEST chip** at behavioral RDP1. The one open step
> for the owner's real RDP2 device is RDP2 → the level-1 state, which has no controlled recipe yet.
>
> The `trezor_fun.py` SWD flow below is the original 2026-10-05 approach; those scripts are no longer
> at the repo root and the flow is superseded — kept for historical reference only.

This toolkit provides utilities for voltage glitching STM32F205 microcontrollers to bypass Read Protection (RDP) and extract memory contents.

## Prerequisites
- ST-Link V2 debugger connected to target STM32F205 device
- Python 3.x with required packages (swd library)
- Target device powered and connected via SWD interface

## Usage Instructions

### Step 1: Apply Voltage Glitch
```bash
python trezor_fun.py
```
This script performs voltage glitching attacks to attempt bypassing RDP Level 1 protection. The glitch disrupts the option byte loading during boot, potentially allowing debug access.

### Step 2: Verify Security Status
```bash
python check_option_bytes.py
```
Check the current RDP level and option byte configuration. Initially, this should show **RDP Level 1** (Read Protection Active) with a value like 0xFF. After a successful glitch, the RDP may appear as Level 0 or the option bytes may be in an undefined state allowing debug access.

### Step 3: Extract SRAM Contents
```bash
python dump_sram_direct.py
```
If glitch was successful, dump the SRAM contents which may contain sensitive data like encryption keys, passwords, or other runtime secrets.

### Step 4: Extract Flash Contents (Work in Progress)
```bash
python glitch_flash_dump.py
```
**Current Status:** Development in progress. Flash memory is protected by RDP Level 1, which blocks direct reads even after bypassing debug access. This script attempts to bypass the RDP check during memory read operations by:
- Triggering a precisely-timed voltage glitch during the SWD read transaction
- Using IO3 pin to signal when read commands are issued (for oscilloscope monitoring)
- Manual glitch triggering 100µs after read command initiation
- Reading flash in 256-byte chunks to build complete 128KB dump

**Note:** Timing is critical - the glitch must disrupt the RDP check without corrupting the actual data transfer. Adjust timing parameters based on oscilloscope observations.

## STM32F205 RDP (Read Protection) Levels

The STM32F205 uses RDP (Read Protection) to secure flash memory contents. The RDP level is stored in the option bytes at address 0x40023C14 (FLASH_OPTCR register), bits [15:8].

| RDP Level | Option Byte Value | Protection Status | Description |
|-----------|------------------|-------------------|-------------|
| **Level 0** | 0xAA | No Protection | - Full access to flash memory<br>- Debug features enabled<br>- Flash can be read via debug interface |
| **Level 1** | Any value except<br>0xAA or 0xCC | Read Protection Active | - Flash memory cannot be read via debug interface<br>- Code still executes normally from flash<br>- SRAM accessible when booted from flash<br>- Can be reverted to Level 0 (triggers mass erase) |
| **Level 2** | 0xCC | Permanent Protection | - **IRREVERSIBLE** - Cannot be changed<br>- Debug interface permanently disabled<br>- JTAG/SWD fuse blown<br>- No external access to flash or SRAM<br>- Device is permanently locked |

### Current Device Status
Run `python check_option_bytes.py` to check the current RDP level and other option byte settings on your connected STM32F205 device.

## Trezor Flash Storage Structure

The Trezor organizes its flash storage in "entries" that can be identified by their app-value and key-value pairs.

### PIN Storage Entry
The entry containing the encrypted PIN and related cryptographic material is located at:
- **App value:** 0
- **Key value:** 2
- **Header:** `0x02 0x00 0x3C 0x00` (always starts with these 4 bytes)
- **Total size:** 64 bytes

#### Entry Structure (64 bytes total):
| Offset | Size | Field | Description |
|--------|------|-------|-------------|
| 0x00 | 4 bytes | Header | Always `0x02 0x00 0x3C 0x00` |
| 0x04 | 4 bytes | Salt | Random salt generated during provisioning |
| 0x08 | 32 bytes | EDEK | Encrypted Data Encryption Key |
| 0x28 | 16 bytes | ESAK | Encrypted Storage Authentication Key |
| 0x38 | 8 bytes | PVC | PIN Verification Code |

### Additional Requirements for PIN Recovery
To decrypt the PIN storage entry, you also need (authoritative detail + tooling: runbook §4):
1. **Hardware Salt**: `SHA256(UID[12] ‖ OTP_block3[32])` — the 12-byte device UID (at `0x1FFF7A10`)
   and the 32-byte OTP randomness block 3 (at `0x1FFF7860`). **The UID's three 32-bit words must be
   hashed in the order the firmware reads them (`0x1FFF7A18` word first), i.e. word-reversed vs a raw
   memory dump of `0x1FFF7A00`.** Hashing the dump order silently never matches — this was the cause
   of every "PIN not found" on 2026-12-02. The corrected tools reverse the words for you.
2. **PIN Derivation (KDF depends on storage version):**
   - **v4** (test storage from `make_storage.py`): `PBKDF2-HMAC-SHA256(pin, hw_salt‖storage_salt, 10000, dkLen=44)` → `kek=dk[:32]`, `keiv=dk[32:44]`.
   - **v5 / v6** (FW 1.13.1 / 1.14.1; Trezor One no-SE path is byte-identical): `PBKDF2-HMAC-SHA256(pin, hw_salt‖storage_salt, 20000, 32B)`, `keiv = 12 zero bytes`.
3. **Encryption**: ChaCha20-Poly1305 (IETF, no AAD) over the `ekeys`; PIN is correct iff the first 8
   tag bytes == PVC, which yields the DEK.

### Memory Locations
- **Flash Storage**: NORCOW entries in main flash; active storage sector 2 at `0x08008000` (16 KB)
- **OTP Memory**: randomness block 3 at `0x1FFF7800`; the 32 salt bytes live at offset `0x60` = `0x1FFF7860`
- **UID**: 12 bytes at `0x1FFF7A10` (word-reversed for hashing — see PIN Recovery above)
- **Option Bytes**: RDP settings at 0x40023C14 (not related to PIN storage)






https://docs.trezor.io/trezor-firmware/storage/index.html