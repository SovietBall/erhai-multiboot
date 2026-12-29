# SPDX-License-Identifier: BSD-2-Clause-Patent
# Build standalone AArch64 UEFI PE/COFF binary (slotboot.efi) with zero EDK II dependencies.

OUT ?= ../out
DOCKER_IMAGE ?= gunyahvm-macos-kit-build:1a685a24600754c0

ifneq ($(shell command -v clang 2>/dev/null),)
  ifneq ($(shell command -v lld-link 2>/dev/null),)
    RUN :=
  else
    RUN := docker run --rm -u $(shell id -u):$(shell id -g) -v $(CURDIR)/..:/work -w /work/slotboot $(DOCKER_IMAGE)
  endif
else
  RUN := docker run --rm -u $(shell id -u):$(shell id -g) -v $(CURDIR)/..:/work -w /work/slotboot $(DOCKER_IMAGE)
endif

CFLAGS := --target=aarch64-unknown-windows -O2 -std=c11 -ffreestanding -fno-builtin \
	-fno-stack-protector -mno-red-zone -Wall -Wextra -Werror

all: $(OUT)/slotboot.efi

$(OUT):
	mkdir -p $@

$(OUT)/slotboot.o: slotboot.c | $(OUT)
	$(RUN) clang $(CFLAGS) -c slotboot.c -o $(OUT)/slotboot.o

$(OUT)/slotboot.efi: $(OUT)/slotboot.o
	$(RUN) lld-link /subsystem:efi_application /entry:efi_main /nodefaultlib /out:$(OUT)/slotboot.efi $(OUT)/slotboot.o

clean:
	rm -f $(OUT)/slotboot.o $(OUT)/slotboot.efi

.PHONY: all clean
