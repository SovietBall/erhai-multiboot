# SPDX-License-Identifier: BSD-2-Clause-Patent
# Build multi-slot Stage 0 into a flat, position-independent, zero-relocation .text binary.

OUT ?= ../out
DOCKER_IMAGE ?= gunyahvm-macos-kit-build:1a685a24600754c0

ifneq ($(shell command -v clang 2>/dev/null),)
  RUN :=
  CC := clang
  OBJCOPY := llvm-objcopy
  OBJDUMP := llvm-objdump
else ifneq ($(shell command -v aarch64-linux-gnu-gcc 2>/dev/null),)
  RUN :=
  CC := aarch64-linux-gnu-gcc
  OBJCOPY := aarch64-linux-gnu-objcopy
  OBJDUMP := aarch64-linux-gnu-objdump
else
  RUN := docker run --rm -u $(shell id -u):$(shell id -g) -v $(CURDIR)/..:/work -w /work/stage0 $(DOCKER_IMAGE)
  CC := clang
  OBJCOPY := llvm-objcopy
  OBJDUMP := llvm-objdump
endif

TARGET_FLAGS := $(if $(findstring clang,$(CC)),--target=aarch64-none-elf,)
CFLAGS := $(TARGET_FLAGS) -O2 -std=c11 -ffreestanding -fno-builtin -fno-stack-protector \
	-fno-unwind-tables -fno-asynchronous-unwind-tables -fno-pic -fno-pie -fno-jump-tables \
	-fno-zero-initialized-in-bss -mgeneral-regs-only -mstrict-align -mcmodel=tiny \
	-Wall -Wextra -Werror

all: $(OUT)/stage0-multi.bin

$(OUT):
	mkdir -p $@

$(OUT)/stage0_multi.o: stage0_multi.c stage0_multi.h stage0_fdt.h | $(OUT)
	$(RUN) $(CC) $(CFLAGS) -c stage0_multi.c -o $(OUT)/stage0_multi.o
	$(RUN) sh -c 'if $(OBJDUMP) -r $(OUT)/stage0_multi.o | grep -q R_AARCH64; then \
		$(OBJDUMP) -r $(OUT)/stage0_multi.o >&2; echo "relocations found" >&2; exit 1; fi'
	$(RUN) sh -c 'alloc=$$($(OBJDUMP) -h $(OUT)/stage0_multi.o | awk '\''$$3 ~ /^[0-9a-fA-F]+$$/ && $$3 !~ /^0+$$/ { sz=1; name=$$2 } \
		sz && ($$0 ~ /ALLOC/ || $$NF=="TEXT" || $$NF=="DATA" || $$NF=="BSS") { print name; sz=0 } \
		$$0 !~ /^\s/ && $$3 !~ /^[0-9a-fA-F]+$$/ { sz=0 }'\''); \
		if [ "$$alloc" != ".text" ]; then echo "unexpected sections: $$alloc" >&2; exit 1; fi'
	$(RUN) sh -c 'if $(OBJDUMP) -d $(OUT)/stage0_multi.o | grep -E "\s(ldr|str|ldp|stp)\s+q|\sv[0-9]+\." >/dev/null; then \
		echo "FP/SIMD used" >&2; exit 1; fi'

$(OUT)/stage0-multi.bin: $(OUT)/stage0_multi.o
	$(RUN) $(OBJCOPY) -O binary -j .text $(OUT)/stage0_multi.o $(OUT)/stage0-multi.bin

clean:
	rm -f $(OUT)/stage0_multi.o $(OUT)/stage0-multi.bin

.PHONY: all clean
