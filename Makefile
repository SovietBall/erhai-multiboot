# SPDX-License-Identifier: BSD-2-Clause-Patent
.PHONY: all stage0 slotboot ui ui-host test clean

all: stage0 slotboot ui

stage0:
	$(MAKE) -C stage0

slotboot:
	$(MAKE) -C slotboot

ui:
	python3 manager/ui/build.py out/ui

ui-host:
	python3 manager/ui/build.py --host out/ui

test: stage0 slotboot ui-host
	gcc -std=c11 -O2 -Wall -Wextra -Werror -fsanitize=address,undefined tests/test_stage0_multi.c -o out/test_stage0_multi
	./out/test_stage0_multi
	python3 tests/test_multiboot.py
	python3 tests/test_manager.py

clean:
	rm -rf out
