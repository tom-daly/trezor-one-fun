SECTIONS {
  . = 0x20000000;
  .vectors : { *(.vectors) }
  .text : { *(.text) *(.text.*) }
  /DISCARD/ : { *(*) }
}
