/* SPDX-License-Identifier: BSD-2-Clause-Patent */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "../stage0/stage0_multi.h"

static void test_extra_slot_selection(void)
{
	struct stage0_in in;
	struct stage0_out out;

	memset(&in, 0, sizeof(in));
	in.can_run = 1;
	in.have_android = 1;
	in.have_uefi = 1;
	in.extra_mask = (1u << 0) | (1u << 2);
	in.boot_mode = STAGE0_MODE_NORMAL;
	in.request_target = STAGE0_ID_EXTRA_BASE + 0u;

	stage0_decide(&in, &out);
	assert(out.dest == STAGE0_DEST_EXTRA);
	assert(out.extra_slot == 0u);
	assert(out.clear_request == 1);

	/* Successful clear keeps DEST_EXTRA. */
	stage0_finalize_decision(&in, &out, 1);
	assert(out.dest == STAGE0_DEST_EXTRA);
	assert(out.extra_slot == 0u);

	/* Failed clear falls back to default (macOS UEFI) to prevent boot loops. */
	stage0_decide(&in, &out);
	stage0_u32 flags = stage0_finalize_decision(&in, &out, 0);
	assert(out.dest == STAGE0_DEST_UEFI);
	assert((flags & STAGE0_HF_REQ_CLEAR_ERR) != 0u);

	/* Requesting an unpopulated extra slot falls back to UEFI menu. */
	in.request_target = STAGE0_ID_EXTRA_BASE + 1u;
	stage0_decide(&in, &out);
	assert(out.dest == STAGE0_DEST_UEFI);
	assert(out.target == STAGE0_ID_MENU);
	assert(out.clear_request == 1);

	/* Upstream handoff never leaks extra target (>5) into mailbox record. */
	stage0_u8 mailbox[STAGE0_MAILBOX_BYTES];
	memset(mailbox, 0, sizeof(mailbox));
	flags = stage0_finalize_decision(&in, &out, 1);
	stage0_emit_handoff(mailbox, &in, &out, flags);
	const struct stage0_record *rec = (const struct stage0_record *)(mailbox + STAGE0_HANDOFF_OFFSET);
	assert(rec->magic == STAGE0_HANDOFF_MAGIC);
	assert(rec->request_target == 0u);
	assert(rec->target == STAGE0_ID_MENU);
	assert((rec->flags & STAGE0_HF_FORCE_MENU) != 0u);
}

static void test_upstream_compat(void)
{
	struct stage0_in in;
	struct stage0_out out;

	memset(&in, 0, sizeof(in));
	in.can_run = 1;
	in.have_android = 1;
	in.have_uefi = 1;
	in.extra_mask = 1u;
	in.boot_mode = STAGE0_MODE_CHARGER;
	in.request_target = STAGE0_ID_EXTRA_BASE;
	stage0_decide(&in, &out);
	assert(out.dest == STAGE0_DEST_ANDROID);
	assert(out.clear_request == 0);

	in.boot_mode = STAGE0_MODE_NORMAL;
	in.request_target = STAGE0_ID_ANDROID;
	stage0_decide(&in, &out);
	assert(out.dest == STAGE0_DEST_ANDROID);
	assert(out.clear_request == 1);

	in.request_target = STAGE0_ID_NONE;
	in.keys = STAGE0_KEY_VOL_DOWN;
	stage0_decide(&in, &out);
	assert(out.dest == STAGE0_DEST_UEFI);
	assert(out.target == STAGE0_ID_MENU);
}

static void test_sdam_pair_roundtrip(void)
{
	stage0_u8 regs[0x80];
	memset(regs, 0, sizeof(regs));

	/* Verify target=16 (slot 0) encodes and decodes cleanly. */
	stage0_u8 pair[2] = { (stage0_u8)(STAGE0_ID_EXTRA_BASE), (stage0_u8)~(STAGE0_ID_EXTRA_BASE) };
	unsigned target = 0u;
	assert(stage0_sdam_decode_request(pair, &target) == 1);
	assert(target == STAGE0_ID_EXTRA_BASE);

	/* Invalid target 6..15 is rejected. */
	stage0_u8 bad[2] = { 6u, (stage0_u8)~6u };
	assert(stage0_sdam_decode_request(bad, &target) == 0);
	assert(target == STAGE0_ID_NONE);
}

int main(void)
{
	test_extra_slot_selection();
	test_upstream_compat();
	test_sdam_pair_roundtrip();
	puts("test_stage0_multi: PASS");
	return 0;
}
