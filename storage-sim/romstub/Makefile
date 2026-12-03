# Builds ../bin/romstub.bin - the SRAM program romstub_run.py loads after a landed downgrade -
# and ../bin/romstub.sym (address + name per function), which romstub_run.py uses to name a PC.
# Toolchain: arm-none-eabi-gcc 13.2 (installed system-wide on this PC).
CROSS   ?= arm-none-eabi-
CFLAGS  := -mcpu=cortex-m3 -mthumb -Os -g3 -std=c11 -Wall -Wextra -ffreestanding -fno-common -fno-builtin \
           -ffunction-sections -fdata-sections
LDFLAGS := -nostdlib -nostartfiles -Wl,--gc-sections -Wl,-T,stub.ld -Wl,-Map=build/romstub.map

all: ../bin/romstub.bin ../bin/romstub.sym ../bin/romstub.lines

build/romstub.elf: romstub.c stub.ld | build
	$(CROSS)gcc $(CFLAGS) $(LDFLAGS) -o $@ romstub.c

../bin/romstub.bin: build/romstub.elf
	$(CROSS)objcopy -O binary $< $@
	$(CROSS)size $<
	@echo "stub binary: $@ ($$(wc -c < $@) bytes); first two words:" $$(od -An -tx4 -N8 $@)
	@if [ "$$(od -An -tx4 -j4 -N4 $@ | tr -d ' ')" != "20000301" ]; then \
	   echo "FAIL: reset vector is not 0x20000301"; rm -f $@; exit 1; fi

../bin/romstub.sym: build/romstub.elf
	$(CROSS)nm -n $< | awk '$$2 == "t" || $$2 == "T" { print $$1, $$3 }' > $@

# every halfword address of the image -> "address function source-file:line" (romstub_run.py names a PC)
../bin/romstub.lines: build/romstub.elf ../bin/romstub.bin
	end=$$(( $$(printf '%d' 0x20000000) + $$(wc -c < ../bin/romstub.bin) - 2 )); \
	seq $$(printf '%d' 0x20000300) 2 $$end | xargs -n 400 printf '0x%x\n' \
	  | $(CROSS)addr2line -e build/romstub.elf -a -f | paste - - - > $@

build:
	mkdir -p build

clean:
	rm -rf build ../bin/romstub.bin ../bin/romstub.sym ../bin/romstub.lines

.PHONY: all clean
