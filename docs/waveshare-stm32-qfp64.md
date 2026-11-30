# Waveshare STM32-QFP64 — schematic notes

Reference read of the **Waveshare STM32-QFP64** test-socket / breakout adapter
(schematic dated 2015/4/13).

- Source PDF: https://www.waveshare.net/w/upload/9/9d/STM32-QFP64-Schematic.pdf
- Product page: https://www.waveshare.com/product/stm32-qfp64.htm

**Relevance to this campaign:** it is a socketed **LQFP64** breakout with jumper
access to BOOT0, BOOT1, NRST, SWD and the VCAP core-rail caps — the exact
surfaces in the RDP1-glitch work, but on a generic carrier instead of the
sealed Trezor One PCB. The Trezor One's STM32F205RET6 is the same LQFP64
package, so pin numbers below map across.

## Core device
- **U1 — STM32_QFP64** (any STM32 in LQFP64); all 64 pins routed out.

## Power
- **REG1 — AMS1117** LDO: **5 V -> 3.3 V**. Input from connector **J1 / "Power1"** (5 V).
- Rail decoupling **C5/C6/C7 = 104 (100 nF)** on 3.3 V.
- Whole board runs at **3.3 V**.

## Clocks
- **Y1** HSE crystal (8 MHz typ.) on OSC_IN/OSC_OUT, **2x 22 pF** load caps (C4/C5).
- **32.768 kHz** LSE crystal (XTAL1/XTAL2 -> OSC32_IN/OSC32_OUT), **2x 6 pF** caps (RTC).

## Reset & boot select (campaign-relevant)
- **NRST** (pin 7): `RET.R1 = 4.7 kOhm` pull-up to 3.3 V + `RET.C1 = 100 nF` to GND
  (standard reset RC). Also on the JTAG header as "RET".
- **BOOT0** (pin 60): jumper header `BOOT0` + series `BOOT0.R1`, selectable 3.3 V / GND.
- **BOOT1 / PB2** (pin 28): jumper header `BOOT1` + `BOOT1.R1`, selectable 3.3 V / GND.

## VCAP — core-rail glitch node
- **COMP.C2 / COMP.C3 = 2.2 uF** on **PIN31** and **PIN47** via headers COMP.H1/H2.
- On F2/F4 LQFP64 those are **VCAP_1 (pin 31)** and **VCAP_2 (pin 47)** — the internal
  **1.2 V core regulator** reservoir caps. Broken out to a header with a removable
  2.2 uF, giving a convenient tap/removal point for core-rail glitching.

## Debug
- **P1 — standard 20-pin JTAG/SWD** header: NRST, JTDI, JTMS(SWDIO), JTCK(SWCLK),
  JTDO, RET. Direct SWD.

## UART & LEDs
- **P2, P3** (Header 4): USART1 **RX/TX** (U1 RX/TX = PA10/PA9), broken out twice.
- **USERLED1/2** via `USERLED.R1/R2 = 1 kOhm`, gated by jumpers LED.P1/LED.P2.

## Full GPIO breakout
- Headers **H1-H8** fan out all port pins (labeled PIN1..PIN64) plus 3.3 V / GND rails;
  every pin is probeable on 0.1" headers.

## Pins to remember (LQFP64, F2/F4 mapping)
| Signal   | Pin |
|----------|-----|
| NRST     | 7   |
| BOOT1/PB2| 28  |
| VCAP_1   | 31  |
| VCAP_2   | 47  |
| BOOT0    | 60  |
