# FAQ: Why does the glitch enable SWD but NOT the UART (ST system) bootloader?

**Logged: 2026-12-01.** Target: the owner's RDP2 STM32F205 Trezor test chip in the socket.
Context: we land the RDP2→RDP1 downgrade (SWD opens, RDP reads 0xFF), and a UART greeting
appears — yet the ST system bootloader never responds to its own protocol. This FAQ records
why, with the research + online sources that settle it.

> **SUPERSEDED BY MEASUREMENT ON THIS CHIP (2026-12-01 12:10–15:35; FINDINGS entries "PIN 28 CAN BE MADE LOW
> WITHOUT A WIRE", "the odd land kinds", "THE LANDED STATE IS NOT 'A DEAD FLASH MODULE'").** The short answer
> below - "it is the boot-pin configuration" - was tested and does not hold. In a landed state the debugger can
> drive PB2 low and reset the chip: the pad keeps its charge ~300 ms, and the BootROM then selects the system
> memory (SYSCFG_MEMRMP = 1) - on 216 of 216 lands by 18:59. In that row the vectors read all ones (PC 0xFFFFFFFE)
> and USART1 is never configured: no 0x79 at 115200 nor at six bauds scaled for the chip's 11.4 MHz clock. By
> PM0059 Rev 5 Table 8 the option bytes are refused to the debugger in every land as well (Level 2 behaviour).
> So with BOOT0 = 1 and BOOT1 = 0 at the chip the landed state still gives no bootloader. Making pin 28 low
> physically is still worth doing (it sets the boot row on the landing boot itself), but it does not remove the
> blocker. The text below is left as written.

---

## Short answer

**It is not the glitch. It is the boot-pin configuration.** The ST UART system bootloader only
runs if the chip *boots system memory*, which requires **BOOT0 = 1 AND BOOT1 (PB2/pin 28) = 0** at
reset. On this rig **BOOT1/PB2 floats HIGH** (measured 15/15 HIGH; neither the adapter jumper nor
Pico GP13 reaches pin 28). With BOOT0 = 1 that gives **BOOT0=1, BOOT1=1 → embedded-SRAM boot**, so
the ST bootloader code is never executed. SWD works because the debug interface is active at RDP1
*independent of boot mode*. The UART greeting we see is the **joegrand SRAM payload's own USART1**
(auto-bauds on 0x55), **not** the ST bootloader (auto-bauds on 0x7F, speaks AN3155).

To get the UART bootloader we must make **BOOT1 = 0 physically at pin 28** at reset (the earlier
"Option B"). Driving PB2 over SWD then resetting will NOT hold — BOOT1 is re-latched from the pin
on the 4th SYSCLK edge after reset release.

---

## The two mechanisms (both confirmed by sources)

### 1. SWD/debug is boot-mode-independent at RDP1
At RDP Level 1 the debug port stays active — a debugger attaches and reads registers (IDCODE)
regardless of boot mode; only flash/SRAM access is blocked. So "SWD opened" proves the downgrade
landed, but says **nothing** about whether the UART bootloader is reachable.
- ST AN5156 (RDP): flash/SRAM2 access via debug is forbidden at L1 "even while booting from SRAM
  or system memory bootloader" — i.e. the restriction is on *memory access*, not on debug attach.

### 2. The ST UART bootloader only runs if boot pins select system memory
STM32F2/F4 boot-mode table (confirmed across the family manuals + ST forums):

| BOOT0 | BOOT1 (PB2) | Boots |
|-------|-------------|-------|
| 0     | x           | Main flash (user firmware) |
| 1     | **0**       | **System memory → ST UART bootloader** |
| 1     | **1**       | Embedded SRAM |

- Pins are latched on the **4th rising edge of SYSCLK after reset release** (ST FAQ; RM0401 text).
- **BOOT1 is shared with GPIO PB2.** A floating PB2 is a classic failure: ST staff note PB2 "either
  left floating or tied to ground is essential" and behaviour is "unpredictable when BOOT1 isn't
  pulled down."

**Our measured state (`wiring-current.md`, 2026-12-01):** BOOT0 = Pico GP12 = 1; BOOT1/PB2/pin 28
floats HIGH (15/15 reads HIGH; jumper-on-GND still read HIGH 5/5 on lands; no known path pulls pin
28 low). ⇒ boot config = BOOT0=1, BOOT1=1 ⇒ **embedded-SRAM boot**, so the ST bootloader never runs.

### 3. "UART works" has been the SRAM payload, not the bootloader
The greeting in our logs (payload answers after 0x55, 7/7 lands) is the joegrand SRAM payload's own
USART1 code (auto-baud on 0x55). The ST system bootloader is different: auto-baud on **0x7F** at
**8E1**, AN3155 command set. At genuine RDP1 the ST bootloader would answer only a limited set
(GetVersion / GetID / GetCmd / ReadUnprotect) and refuse Read Memory — the gate mkesenheimer's
stage-2 glitch bypasses. Seeing a 0x55 payload greeting is fully consistent with SRAM boot, not
bootloader entry.

---

## How DOES mkesenheimer reach the UART bootloader? (follow-up, verified in his code)

He reaches it the same way the table above says you must — **the boot pins are hardwired to
system-memory boot**, in the *adapter*, not in software:

- **His scripts never touch BOOT0/BOOT1.** `kesenheimer-stm32f2-bootloader-memread-{mux,crowbar}.py`
  and `-boot-debugger.py` only do `reset_target()`, `enable_vtarget()`, trigger config, and the UART
  `init_bootloader()` (sends 0x7F, checks for 0x79 ACK). No `pdic`/boot-pin drive anywhere.
- **The Waveshare STM32-QFP64 adapter carries BOOT0 and BOOT1 jumpers + pull resistors**
  (`waveshare-stm32-qfp64-schematic.txt`: `BOOT0`, `BOOT1`, `BOOT0.R1`, `BOOT1.R1`, `PB2`, and a
  `BOOT1 / BOOT0` jumper header). He sets BOOT0=1 / BOOT1=0 with those jumpers **once**, and the chip
  then boots the ST system bootloader on every power-up for the whole campaign.
- **His README confirms the resulting behaviour, by RDP level:**
  - RDP0 test chip: "check if the device responds to bootloader commands via UART" — it already does
    (boot pins = system memory). (README lines 102–105)
  - RDP1: "the device should respond to bootloader commands but **not** respond to the read memory
    command." (line 108) — bootloader UART alive, Read Memory gated.
  - RDP2: "the device should **not respond to bootloader commands** anymore and it should be
    completely locked down." (line 140)
- **So his stage-1 glitch does NOT 'turn on UART.'** The glitch (~180 µs after V_CAP rises)
  corrupts the **RDP-level read during bootrom**, so the chip believes it is RDP1 for that cycle.
  Only then does the boot-pin selection route the chip to system memory and the ST bootloader starts
  answering. `init_bootloader()` flips from "bootloader error" to an ACK the moment the downgrade lands.

### CORRECTION (2026-12-01): on an un-glitched RDP2 chip the BOOT pins are DEAD — and BOOT1 is NOT a fuse
A natural objection: "there is no way to get BOOT1 low on an RDP2 chip — it's fused off, so his
jumper is just for show." Verified against the primary ST docs on disk — the objection is *half*
right, pointed at the wrong part:
- **BOOT1 is NOT a fuse.** On the F205 it is a *pin*, shared with GPIO **PB2**, latched on the 4th
  rising SYSCLK edge after reset (RM0033 Table 4 + §Boot modes). The Waveshare adapter wires it to a
  physical jumper + pull resistor (`BOOT1.R1` → PB2, schematic lines 211–278). Nothing is blown off.
- **The only thing RDP2 fuses is JTAG.** PM0059, verbatim: *"The JTAG port is permanently disabled
  when Level 2 is active (acting as a JTAG fuse)."* That is the debug port, not BOOT1.
- **BUT the boot pins ARE dead on an un-glitched RDP2 part.** PM0059 Level 2: *"Booting from system
  memory is not allowed anymore"*; RDP byte def: *"0xCC: Level 2 … debug and boot from RAM features
  disabled."* ST's own forum answers: the part *"will always boot from main flash memory, regardless
  of the BOOT pin configuration"* at RDP2. So setting BOOT1=0 on a locked chip, by itself, does
  nothing — the objection is right about that.
- **So the jumper is NOT 'for show' — it is a precondition that goes live the instant the glitch
  lands.** The boot-lockout drops when the glitch corrupts the RDP read; the pin selection then
  decides the destination. BOOT0=1/BOOT1=0 → ST UART bootloader; BOOT0=1/BOOT1=1 → SRAM. If his
  BOOT1 were high, a perfectly landed glitch would drop him into SRAM, not the bootloader, and his
  AN3155 0x7F→0x79 dump would never happen. It only *looks* for-show because the Waveshare board
  pulls BOOT1 low by default (`BOOT1.R1`), so he never flips a jumper.

**The one difference between his rig and ours is the BOOT1 pin — and it defines which of two attacks
we are running, not merely "his works, ours is broken":**
- **BOOT1=1 (our floating-HIGH state) → SRAM boot → the Joe Grand / FPB path.** This is what we
  already land: downgrade lands, chip routes to SRAM, we see the joegrand SRAM payload's USART1 (0x55),
  not the ST bootloader. Joe Grand *deliberately* uses SRAM boot + payload + FPB remap.
- **BOOT1=0 (physical low at pin 28) → system-memory boot → the mkesenheimer path.** Lands the chip
  in the ST UART bootloader on the glitched cycle; a 2nd glitch on Read Memory dumps flash.

We do not *have* to fix BOOT1 — we must *decide which attack we run*. We are currently wired for the
Joe Grand SRAM path and it works to a landed downgrade + SRAM payload. Caveat the objection correctly
forces: "BOOT1=0 → bootloader" can **never** be verified on an un-glitched RDP2 chip (pins are dead
until a glitch lands), so that path, like the SRAM path, only proves out on a landed downgrade.

## Is our glitch off / out of range? No.

| | mkesenheimer stage-1 (downgrade) | Ours |
|---|---|---|
| Anchor | V_CAP rising edge (EXT1 Schmitt) | Siglent CH1 VCAP@0.6 V rising → TRIG OUT → tio3 |
| Delay | ~180–197 µs after V_CAP rises (per-target 188.9–197) | ext ~20226 @ clkgen 100 MHz = **~202 µs** after the anchor |
| Result | downgrade to RDP1, bootloader responds over UART | downgrade to RDP1, **SWD opens**, RDP = 0xFF, ~500 shots, 100% trigger |

We are in his timing ballpark and we **do land** the downgrade. The UART gap is a boot-pin/wiring
problem, not a glitch-tuning problem.

---

## What to do (Option B) — and the caveat

**Needed:** BOOT1 = 0 *physically* at pin 28 (PB2) at reset, with BOOT0 = 1 → clean POR should enter
the ST system bootloader. Then (a) test whether it even syncs (0x7F→0x79 at 8E1) at RDP1, and
(b) run the October per-byte Read-Memory crowbar glitch (the one proven flash reader never yet
tried on this chip). Bench fix per `wiring-current.md`: continuity-check BOOT1 jumper centre-pin →
chip lead 28; confirm pin 28 seated in the socket.

**Caveat — separate wall:** fixing BOOT1 is necessary to reach the UART bootloader, but is distinct
from whether the landed state is genuine RDP1. Our RDP reads **0xFF** vs **0x55** on the stock chip.
NOTE: 0xFF is *also* "Level 1" under STM32's encoding (any value that is not 0xAA and not 0xCC = L1),
so the 0xFF-vs-0x55 difference is a **lead to measure, not a proven defect** — the Option-A
fingerprint resolves it. Do A (fingerprint) + the BOOT1 bench fix together, then B.

---

## Measured vs inferred (project discipline)
- **Measured:** downgrade lands (SWD opens, RDP=0xFF); BOOT1/PB2 floats HIGH (15/15); our delay
  ~202 µs; the 0x55 payload greeting (7/7 lands).
- **Inferred (well-supported by sources, not yet directly tested on THIS chip):** that the ST UART
  bootloader would respond if BOOT1 were driven low and the chip entered system memory. Untested
  because BOOT1=0 has never physically reached pin 28.

---

## Sources

- ST AN5156 — Introduction to security for STM32 MCUs, Read-out protection (RDP):
  https://www.st.com/content/st_com/en/technical-documents/an5156-introduction-to-security-for-stm32-mcus-stmicroelectronics_asset/chunk-006-topic-an5156-sec-feat-read-out-protection-rdp-.html
- ST FAQ — STM32 boot process (boot-pin latching, 4th SYSCLK edge):
  https://community.st.com/s/article/faq-stm32-boot-process
- ST community — F446 system-memory boot / PB2 floating is a failure mode:
  https://community.st.com/t5/stm32-mcus-embedded-software/f446re-system-memory-boot-mode-uart1-pa9-problem/td-p/371190/page/2
- ST community — bootloader command set restricted at RDP1 (GetVersion/GetID/GetCmd/ReadUnprotect):
  https://community.st.com/s/question/0D50X0000AqCbsu/enable-readout-protection-using-system-memory-bootloader
- ST community — connecting to the system bootloader under RDP:
  https://community.st.com/t5/stm32-mcus-security/connecting-stm32cubeprogrammer-to-bootloader-in-system-flash/m-p/763038
- ST AN2606 — STM32 system memory boot mode (bootloader interfaces per family, incl. F2):
  https://www.st.com/resource/en/application_note/cd00167594-stm32-microcontroler-system-memory%20-Boot-mode-stmicroelectronics.pdf
- ST AN3155 — USART protocol used in the STM32 bootloader (0x7F autobaud, 8E1, command set):
  local copy: docs/archive/AN3155-usart-protocol-stm32-bootloader.pdf
- mkesenheimer — Trezor One v1.6.1+ flash dump (stage-1 downgrade timing, UART 8E1, pull-ups):
  local copy: docs/archive/kesenheimer-README_FLASH_DUMP.md
- Grand/Wouters — STM32 fault injection (SRAM payload USART1, 0x55 autobaud):
  local copy: docs/archive/stm32-fault-injection/source/stm32-payload/main.c
- Rig state (BOOT1/PB2 float measurement, boot-pin wiring): storage-sim/wiring-current.md
- mkesenheimer glitch scripts (no boot-pin drive; UART via findus init_bootloader 0x7F/0x79):
  local: docs/archive/kesenheimer-stm32f2-bootloader-memread-{mux,crowbar}.py, -boot-debugger.py
- Waveshare STM32-QFP64 adapter (BOOT0/BOOT1 jumpers + pull resistors = hardware boot select):
  local: docs/archive/waveshare-stm32-qfp64-schematic.txt (and waveshare-stm32-qfp64-schematic.pdf)
- findus STM32Bootloader (0x7F autobaud, 8E1, 0x79 ACK): /home/tdaly/.findusenv/.../findus/STM32Bootloader.py
- ST PM0059 (F205/207 flash programming manual) — RDP Level 2: "Booting from system memory is not
  allowed anymore"; "JTAG port permanently disabled … acting as a JTAG fuse"; Table 8 access-vs-RDP:
  local copy docs/pm0059/PM0059_STM32F205_207_flash_programming_manual.pdf (§2.6.3, Table 7/8)
- ST RM0033 (F205/207 reference manual) — Table 4 Boot modes (BOOT1:0 → flash/system/SRAM), boot pins
  latched 4th SYSCLK edge, BOOT1 shared with PB2: local docs/rm0033/RM0033_..._reference_manual.pdf (§2.4)
- SEC Consult "SECGlitcher" — glitch corrupts RDP read during bootrom → chip believes RDP1 → bootloader
  reachable: https://sec-consult.com/blog/detail/secglitcher-part-1-reproducible-voltage-glitching-on-stm32-microcontrollers
- VoidStar CSW24 "Glitching in 3D" — first glitch during bootrom enables entry into system-memory
  bootloader: https://www.secwest.net/s/CSW24-GlitchingIn3D.pdf
- mkesenheimer blog — attacking the STM32F4 with the PicoGlitcher (RDP read glitch):
  https://mkesenheimer.github.io/blog/glitching-the-stm32f4.html
- ST community — at RDP2 the device always boots main flash regardless of BOOT pin configuration
  (boot-pin / RDP-level threads): https://community.st.com/t5/stm32-mcus-products/boot-pin-with-rdp-level/td-p/896330
