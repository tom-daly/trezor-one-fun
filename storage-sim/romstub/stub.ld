/* stub.ld - the ROM stub lives entirely in SRAM at 0x20000000 (SRAM boot takes SP and the
 * reset vector from there). No load-time data other than what the host writes in one block:
 * .vectors, .text and .rodata come from the binary; .bss is zeroed by Reset_Handler.
 *
 * Layout follows the joegrand payload's ram.ld, the only image proven to start on this chip:
 * the first 0x300 bytes hold the vector table (the payload reserves them for "ISR and entry
 * point") and the code starts at 0x20000300. The initial SP was 0x20001000 like the payload's
 * (runs 5 and 6); it is 0x20001800 since run 7, see below.
 * The stub's progress block sits at 0x20002000, above the stack top. */
ENTRY(Reset_Handler)
MEMORY
{
    SRAM (rwx) : ORIGIN = 0x20000000, LENGTH = 16K
}
_estack = ORIGIN(SRAM) + 6K;           /* 0x20001800. Run 6 (2026-11-30) showed the stack pointer is not a
                                        * factor (0x20001000 and 0x20004000 behaved identically); the image has
                                        * grown past 0xE00, so 0x20001000 left under 400 bytes of stack. */
SECTIONS
{
    .vectors 0x20000000 : { KEEP(*(.vectors)) } > SRAM   /* 0x000: SP + reset vector for the SRAM boot */
    .text    0x20000300 : { KEEP(*(.text.entry))         /* 0x300: Reset_Handler first -> vector 0x20000301 */
                             *(.text*) }           > SRAM
    .rodata            : { *(.rodata*) }            > SRAM
    .bss               : { _sbss = .; *(.bss*) *(COMMON) _ebss = .; } > SRAM
    /DISCARD/ : { *(.ARM.exidx*) *(.comment) *(.ARM.attributes) }
}
