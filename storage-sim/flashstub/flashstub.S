@ flashstub.S - a 3 KB program for SRAM that calls the FIRMWARE'S OWN copy routine (no glitch, no flash write).
@   2026-12-01 23:15. Why: code in SRAM cannot read flash on this chip (measured with the debugger detached, both
@   boot rows); code that lives in flash can (the firmware reads itself). So this stub, running from SRAM with the
@   debugger fully disconnected, sets r0-r2 and branches to the firmware's memcpy (newlib, 0x080542B4 in
@   storage-sim/trezor-1.13.1.bin at 0x08010000) once per entry of a JOB TABLE in SRAM.
@
@   memory:   0x20000000-0x20000CFF  vectors (VTOR)      0x20000C00  the two-vector remap table {SP, start+1}
@             0x20000D00-0x20000FFF  code
@             0x20001000-0x200017FF  job table, 5 words per job: {function | 1, a0, a1, a2, stack pointer},
@                                    ended by function = 0 (the table must then sit elsewhere if the ROM is started:
@             0x20001400-0x200017FF  one status word per job: 0xD0D0D0D0 returned, 0xBAD0BAD0 faulted (HardFault)
@                                    (the ROM's own start-up clears SRAM from 0x20002000 up when protection is active)
@             0x20001800              MARK: 0xD15EA5ED when the end of the table was reached
@             0x20002000-0x2001EFFF   buffers
@   a faulting job ends the run (the stub stays in its handler loop): put the risky job LAST.
    .syntax unified
    .cpu cortex-m3
    .thumb

    .section .vectors,"ax"
    .word 0x2001F000          @ 0x00 SP
    .word start+1             @ 0x04 reset
    .word catch+1             @ 0x08 NMI
    .word hf+1                @ 0x0C HardFault
    .word catch+1             @ 0x10 MemManage
    .word catch+1             @ 0x14 BusFault
    .word catch+1             @ 0x18 UsageFault
    .word 0, 0, 0, 0
    .word catch+1             @ 0x2C SVC
    .word catch+1             @ 0x30 DebugMon
    .word 0
    .word catch+1             @ 0x38 PendSV
    .word catch+1             @ 0x3C SysTick
    .org 0xC00
    .word 0x2001F000          @ SP via the remap
    .word start+1             @ PC via the remap

    .text
start:
    ldr r5, =0x20000800       @ the job table (0x20000800-0x20000BFF: up to 204 jobs of 5 words)
    ldr r10, =0x20000600      @ one status word per job (0x20000600-0x200007FF)
    ldr r7, =0xD15EA5ED       @ the "done" mark
    ldr r6, =0xE000ED08
    ldr r0, =0x20000000
    str r0, [r6]              @ VTOR = this table, so that faults come here
    movs r9, #0
loop:
    ldmia r5!, {r0-r4}        @ r0 = function (Thumb address | 1), r1 = a0, r2 = a1, r3 = a2, r4 = stack pointer
    cmp r0, #0                 @   (r4 = 0 keeps the stub's own stack; 2026-12-02: for starting the ROM's code)
    beq done
    mov r6, r10               @ r6 = this job's status word
    adds r10, #4
    cmp r4, #0
    beq noswitch
    mov sp, r4
noswitch:
    mov r11, r0
    mov r0, r1
    mov r1, r2
    mov r2, r3
    blx r11
    ldr r7, =0xD0D0D0D0       @ returned
    str r7, [r6]
    adds r9, #1
    b loop
done:
    ldr r6, =0x200005F0
    str r7, [r6]
dead:
    b dead
hf:                           @ HardFault: mark this job, stop here (a second fault in this handler would lock up)
    ldr r8, =0xBAD0BAD0
    str r8, [r6]
    b dead
catch:
    b catch
