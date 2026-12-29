/* SPDX-License-Identifier: BSD-2-Clause-Patent */
/*
 * Multi-slot Stage 0 pre-OS boot selector, PMIC SDAM2 one-shot request,
 * and DRAM handoff compatible with onepluspad-2pro-macos.
 *
 * Adapted from yzddmr6/onepluspad-2pro-macos boot/stage0/handoff.h
 * (BSD-2-Clause-Patent): preserves all upstream IDs (0..5), SDAM2 encoding,
 * and DRAM handoff ABI, and adds extra boot.img slots (IDs 16..19).
 */
#ifndef ERHAI_STAGE0_MULTI_H
#define ERHAI_STAGE0_MULTI_H

#ifdef __cplusplus
extern "C" {
#endif

#ifdef __UINT8_TYPE__
typedef __UINT8_TYPE__   stage0_u8;
typedef __UINT16_TYPE__  stage0_u16;
typedef __UINT32_TYPE__  stage0_u32;
typedef __UINT64_TYPE__  stage0_u64;
#else
typedef unsigned char      stage0_u8;
typedef unsigned short     stage0_u16;
typedef unsigned int       stage0_u32;
typedef unsigned long long stage0_u64;
#endif

/* ---- Boot target identifiers ---- */

enum stage0_id {
	STAGE0_ID_NONE       = 0u,
	STAGE0_ID_ANDROID    = 1u,
	STAGE0_ID_MACOS      = 2u,
	STAGE0_ID_LINUX      = 3u,
	STAGE0_ID_MENU       = 4u,
	STAGE0_ID_FASTBOOT   = 5u,
	/* Extra boot.img slots (e.g. WoA UEFI, custom kernels). Kept well above 1..5 to avoid upstream collisions. */
	STAGE0_ID_EXTRA_BASE = 16u
};

#define STAGE0_MAX_EXTRA 4u

static inline int stage0_id_is_upstream_target(unsigned id)
{
	return id >= STAGE0_ID_ANDROID && id <= STAGE0_ID_FASTBOOT;
}

static inline int stage0_id_is_extra_target(unsigned id)
{
	return id >= STAGE0_ID_EXTRA_BASE && id < (STAGE0_ID_EXTRA_BASE + STAGE0_MAX_EXTRA);
}

static inline int stage0_id_is_request_target(unsigned id)
{
	return stage0_id_is_upstream_target(id) || stage0_id_is_extra_target(id);
}

/* ---- PMIC SDAM2 cross-reset one-shot request ---- */

#define STAGE0_SDAM_BYTES           2u
#define STAGE0_SDAM_REQ_OFFSET      0u
#define STAGE0_SDAM_MIN_OFFSET      0x40u
#define STAGE0_SDAM_MAX_END         0x80u

/* ---- PMIC SDAM2 2-byte boot-stage marker ---- */

#define STAGE0_SDAM_STAGE_BYTES     2u

enum stage0_boot_stage {
	STAGE0_BOOT_STAGE_NONE       = 0x00u,
	STAGE0_BOOT_STAGE_STAGE0     = 0xB1u,
	STAGE0_BOOT_STAGE_UEFI       = 0xB2u,
	STAGE0_BOOT_STAGE_DARWINBOOT = 0xB3u,
	STAGE0_BOOT_STAGE_XNU        = 0xB4u
};

static inline int stage0_boot_stage_is_ours(stage0_u8 val)
{
	return val >= STAGE0_BOOT_STAGE_STAGE0 && val <= STAGE0_BOOT_STAGE_XNU;
}

static inline int stage0_sdam_stage_valid_offset(stage0_u8 reg)
{
	return reg >= 0x45u &&
	       ((unsigned)reg + STAGE0_SDAM_STAGE_BYTES) <= STAGE0_SDAM_MAX_END;
}

/* ---- 4 KiB same-boot DRAM handoff page (+0x40) ---- */

#define STAGE0_MAILBOX_BYTES    4096u
#define STAGE0_HANDOFF_OFFSET   0x40u
#define STAGE0_MAILBOX_USED     0x80u

#define STAGE0_HANDOFF_MAGIC    0x4F48304547415453ULL /* "STAGE0HO" little-endian */
#define STAGE0_RECORD_VERSION   1u
#define STAGE0_RECORD_BYTES     64u
#define STAGE0_RECORD_BODY      60u

#define STAGE0_KEY_VOL_UP       0x01u
#define STAGE0_KEY_VOL_DOWN     0x02u
#define STAGE0_KEY_POWER        0x04u
#define STAGE0_KEY_VOL_MASK     (STAGE0_KEY_VOL_UP | STAGE0_KEY_VOL_DOWN)

#define STAGE0_MODE_NORMAL      0u
#define STAGE0_MODE_CHARGER     1u
#define STAGE0_MODE_RECOVERY    2u
#define STAGE0_MODE_INVALID     3u

#define STAGE0_HF_REQ_CLEARED   0x01u
#define STAGE0_HF_REQ_CLEAR_ERR 0x02u
#define STAGE0_HF_FORCE_MENU    0x04u
#define STAGE0_HF_HAVE_ANDROID  0x08u
#define STAGE0_HF_ALL_MASK      0x0Fu

struct stage0_record {
	stage0_u64 magic;
	stage0_u32 version;
	stage0_u32 flags;
	stage0_u32 request_target;
	stage0_u32 target;
	stage0_u32 keys;
	stage0_u32 boot_mode;
	stage0_u32 reserved[7];
	stage0_u32 checksum;
};

typedef char stage0_record_size_check[(sizeof(struct stage0_record) == STAGE0_RECORD_BYTES) ? 1 : -1];

#if defined(__GNUC__) || defined(__clang__)
typedef stage0_u32 stage0_word_a __attribute__((__may_alias__));
#else
typedef stage0_u32 stage0_word_a;
#endif

static inline void stage0_mb(void)
{
#if defined(__aarch64__)
	__asm__ volatile("dsb sy" ::: "memory");
#elif defined(__GNUC__) || defined(__clang__)
	__sync_synchronize();
#endif
}

static inline void stage0_record_zero(struct stage0_record *r)
{
	stage0_word_a *words = (stage0_word_a *)r;
	unsigned i;

	for (i = 0u; i < STAGE0_RECORD_BYTES / 4u; ++i) {
		words[i] = 0u;
#if defined(__GNUC__) || defined(__clang__)
		__asm__ volatile("" ::: "memory");
#endif
	}
}

static inline volatile void *stage0_handoff_slot(volatile void *mailbox_base)
{
	return mailbox_base
		? (volatile void *)((volatile stage0_u8 *)mailbox_base + STAGE0_HANDOFF_OFFSET)
		: (volatile void *)0;
}

/* ---- Value + complement pair encoding for PMIC SDAM2 ---- */

static inline int stage0_pair_decode(stage0_u8 val, stage0_u8 inv, stage0_u8 *out)
{
	if ((stage0_u8)(val ^ inv) == 0xFFu) {
		if (out)
			*out = val;
		return 1;
	}
	if (out)
		*out = 0u;
	return 0;
}

static inline int stage0_sdam_decode_request(const stage0_u8 pair[2], unsigned *target_out)
{
	stage0_u8 val = 0u;

	if (target_out)
		*target_out = STAGE0_ID_NONE;
	if (!pair || !target_out)
		return 0;
	if (!stage0_pair_decode(pair[0], pair[1], &val))
		return 0;
	if (!stage0_id_is_request_target(val))
		return 0;
	*target_out = val;
	return 1;
}

typedef int (*stage0_sdam_read_fn)(void *ctx, stage0_u8 reg, stage0_u8 *val);
typedef int (*stage0_sdam_write_fn)(void *ctx, stage0_u8 reg, stage0_u8 val);

struct stage0_sdam_io {
	stage0_sdam_read_fn  read8;
	stage0_sdam_write_fn write8;
	void                *ctx;
	stage0_u8            base;
};

static inline int stage0_sdam_io_valid(const struct stage0_sdam_io *io)
{
	return io && io->base >= STAGE0_SDAM_MIN_OFFSET &&
		((unsigned)io->base + STAGE0_SDAM_BYTES) <= STAGE0_SDAM_MAX_END;
}

static inline int stage0_sdam_write_pair(
	const struct stage0_sdam_io *io,
	stage0_u8 rel,
	stage0_u8 val,
	int clear_when_zero)
{
	stage0_u8 reg0, reg1, b0, b1;

	if (!stage0_sdam_io_valid(io) || !io->write8 || rel + 1u >= STAGE0_SDAM_BYTES)
		return -1;
	reg0 = (stage0_u8)(io->base + rel);
	reg1 = (stage0_u8)(reg0 + 1u);
	if (clear_when_zero && val == 0u) {
		b0 = 0u;
		b1 = 0u;
		if (io->write8(io->ctx, reg0, b0) != 0 || io->write8(io->ctx, reg1, b1) != 0)
			return -1;
	} else {
		b0 = val;
		b1 = (stage0_u8)~val;
		if (io->write8(io->ctx, reg1, b1) != 0 || io->write8(io->ctx, reg0, b0) != 0)
			return -1;
	}
	if (io->read8) {
		stage0_u8 rb0 = (stage0_u8)~b0, rb1 = (stage0_u8)~b1;

		if (io->read8(io->ctx, reg0, &rb0) != 0 || io->read8(io->ctx, reg1, &rb1) != 0)
			return -1;
		if (rb0 != b0 || rb1 != b1)
			return -1;
	}
	return 0;
}

static inline int stage0_sdam_request_read(const struct stage0_sdam_io *io, unsigned *target_out)
{
	stage0_u8 pair[2] = { 0u, 0u };

	if (target_out)
		*target_out = STAGE0_ID_NONE;
	if (!stage0_sdam_io_valid(io) || !io->read8 || !target_out)
		return 0;
	if (io->read8(io->ctx, (stage0_u8)(io->base + STAGE0_SDAM_REQ_OFFSET), &pair[0]) != 0 ||
	    io->read8(io->ctx, (stage0_u8)(io->base + STAGE0_SDAM_REQ_OFFSET + 1u), &pair[1]) != 0)
		return 0;
	return stage0_sdam_decode_request(pair, target_out);
}

static inline int stage0_sdam_request_write(const struct stage0_sdam_io *io, unsigned target)
{
	if (!stage0_id_is_request_target(target))
		return -1;
	return stage0_sdam_write_pair(io, STAGE0_SDAM_REQ_OFFSET, (stage0_u8)target, 0);
}

static inline int stage0_sdam_request_clear(const struct stage0_sdam_io *io)
{
	return stage0_sdam_write_pair(io, STAGE0_SDAM_REQ_OFFSET, 0u, 1) == 0 ? 1 : 0;
}

static inline int stage0_sdam_stage_write(
	const struct stage0_sdam_io *io,
	stage0_u8 stage_offset,
	stage0_u8 stage)
{
	stage0_u8 cur = 0u, prev = 0u, rb = (stage0_u8)~stage;
	int rotate = 0;

	if (!io || !io->read8 || !io->write8 ||
	    !stage0_sdam_stage_valid_offset(stage_offset) ||
	    !stage0_boot_stage_is_ours(stage))
		return -1;
	if (io->read8(io->ctx, stage_offset, &cur) != 0 ||
	    io->read8(io->ctx, (stage0_u8)(stage_offset + 1u), &prev) != 0)
		return -1;
	if ((cur != STAGE0_BOOT_STAGE_NONE && !stage0_boot_stage_is_ours(cur)) ||
	    (prev != STAGE0_BOOT_STAGE_NONE && !stage0_boot_stage_is_ours(prev)))
		return -1;
	rotate = (stage == STAGE0_BOOT_STAGE_STAGE0) ||
	         (cur != STAGE0_BOOT_STAGE_NONE && stage < cur);
	if (rotate) {
		rb = (stage0_u8)~cur;
		if (io->write8(io->ctx, (stage0_u8)(stage_offset + 1u), cur) != 0)
			return -1;
		if (io->read8(io->ctx, (stage0_u8)(stage_offset + 1u), &rb) != 0 ||
		    rb != cur)
			return -1;
	}
	rb = (stage0_u8)~stage;
	if (io->write8(io->ctx, stage_offset, stage) != 0)
		return -1;
	if (io->read8(io->ctx, stage_offset, &rb) != 0 || rb != stage)
		return -1;
	return 0;
}

/* ---- CRC-32 and MMIO primitives for same-boot DRAM handoff (+0x40) ---- */

static inline stage0_u32 stage0_crc32(const stage0_u8 *data, unsigned length)
{
	stage0_u32 crc = ~0u;
	unsigned i, bit;

	for (i = 0; i < length; ++i) {
		crc ^= data[i];
		for (bit = 0; bit < 8u; ++bit)
			crc = (crc >> 1) ^ (0xEDB88320u & (0u - (crc & 1u)));
	}
	return ~crc;
}

static inline void stage0_record_seal(struct stage0_record *r, stage0_u64 magic)
{
	unsigned i;

	r->magic = magic;
	r->version = STAGE0_RECORD_VERSION;
	for (i = 0u; i < sizeof(r->reserved) / sizeof(r->reserved[0]); ++i)
		r->reserved[i] = 0u;
	r->checksum = stage0_crc32((const stage0_u8 *)r, STAGE0_RECORD_BODY);
}

static inline void stage0_record_write_mmio(
	volatile void *slot,
	struct stage0_record *r,
	stage0_u64 magic)
{
	volatile stage0_u32 *dst = (volatile stage0_u32 *)slot;
	const stage0_word_a *src = (const stage0_word_a *)r;
	unsigned i;

	stage0_record_seal(r, magic);
	dst[0] = 0u;
	dst[1] = 0u;
	stage0_mb();
	for (i = 2u; i < STAGE0_RECORD_BYTES / 4u; ++i)
		dst[i] = src[i];
	stage0_mb();
	dst[0] = src[0];
	dst[1] = src[1];
	stage0_mb();
}

static inline void stage0_handoff_write(volatile void *mailbox_base, struct stage0_record *h)
{
	volatile void *slot = stage0_handoff_slot(mailbox_base);

	if (!slot || !h)
		return;
	stage0_record_write_mmio(slot, h, STAGE0_HANDOFF_MAGIC);
}

/* ---- Stage 0 multi-slot decision state machine ---- */

enum stage0_dest {
	STAGE0_DEST_ANDROID = 0,
	STAGE0_DEST_UEFI    = 1,
	STAGE0_DEST_EXTRA   = 2
};

struct stage0_in {
	int        can_run;
	int        have_android;
	int        have_uefi;
	stage0_u32 extra_mask;     /* bit k set when extra slot k is populated */
	unsigned   boot_mode;
	unsigned   request_target;
	unsigned   keys;
};

struct stage0_out {
	enum stage0_dest dest;
	unsigned         target;
	unsigned         extra_slot;
	int              clear_request;
	enum stage0_dest dest_if_clear_fails;
	unsigned         target_if_clear_fails;
};

static inline void stage0_decide(const struct stage0_in *in, struct stage0_out *out)
{
	enum stage0_dest def = in->have_uefi ? STAGE0_DEST_UEFI : STAGE0_DEST_ANDROID;

	out->dest = def;
	out->target = STAGE0_ID_NONE;
	out->extra_slot = 0u;
	out->clear_request = 0;
	out->dest_if_clear_fails = def;
	out->target_if_clear_fails = STAGE0_ID_NONE;

	if (!in->can_run) {
		out->dest = in->have_android ? STAGE0_DEST_ANDROID : STAGE0_DEST_UEFI;
		return;
	}

	if (in->boot_mode != STAGE0_MODE_NORMAL && in->have_android) {
		out->dest = STAGE0_DEST_ANDROID;
		return;
	}

	if (stage0_id_is_request_target(in->request_target)) {
		out->clear_request = 1;
		if (stage0_id_is_extra_target(in->request_target)) {
			unsigned slot = in->request_target - STAGE0_ID_EXTRA_BASE;
			if ((in->extra_mask & (1u << slot)) != 0u) {
				out->dest = STAGE0_DEST_EXTRA;
				out->extra_slot = slot;
				out->target = STAGE0_ID_NONE;
			} else if (in->have_uefi) {
				out->dest = STAGE0_DEST_UEFI;
				out->target = STAGE0_ID_MENU;
			} else {
				out->dest = STAGE0_DEST_ANDROID;
				out->target = STAGE0_ID_NONE;
			}
		} else if (in->request_target == STAGE0_ID_ANDROID) {
			if (in->have_android) {
				out->dest = STAGE0_DEST_ANDROID;
				out->target = STAGE0_ID_ANDROID;
			} else {
				out->dest = STAGE0_DEST_UEFI;
				out->target = STAGE0_ID_NONE;
			}
		} else {
			if (in->have_uefi) {
				out->dest = STAGE0_DEST_UEFI;
				out->target = in->request_target;
			} else {
				out->dest = STAGE0_DEST_ANDROID;
				out->target = STAGE0_ID_NONE;
			}
		}
		return;
	}

	if ((in->keys & STAGE0_KEY_VOL_MASK) != 0u) {
		if (in->have_uefi) {
			out->dest = STAGE0_DEST_UEFI;
			out->target = STAGE0_ID_MENU;
		} else {
			out->dest = STAGE0_DEST_ANDROID;
			out->target = STAGE0_ID_NONE;
		}
		return;
	}

	out->dest = def;
	out->target = STAGE0_ID_NONE;
}

static inline stage0_u32 stage0_finalize_decision(
	const struct stage0_in *in,
	struct stage0_out *out,
	int clear_ok)
{
	stage0_u32 flags = 0u;

	if (in->have_android)
		flags |= STAGE0_HF_HAVE_ANDROID;
	if (out->clear_request) {
		if (clear_ok) {
			flags |= STAGE0_HF_REQ_CLEARED;
		} else {
			flags |= STAGE0_HF_REQ_CLEAR_ERR;
			out->dest = out->dest_if_clear_fails;
			out->target = out->target_if_clear_fails;
			out->extra_slot = 0u;
		}
	}
	if (out->target == STAGE0_ID_MENU)
		flags |= STAGE0_HF_FORCE_MENU;
	return flags;
}

/* Only called when entering macOS UEFI (out->dest == STAGE0_DEST_UEFI).
 * Never emits extra slot IDs (>5) into the upstream handoff record. */
static inline void stage0_emit_handoff(
	volatile void *mailbox_base,
	const struct stage0_in *in,
	const struct stage0_out *out,
	stage0_u32 flags)
{
	volatile void *slot = stage0_handoff_slot(mailbox_base);
	struct stage0_record h;

	if (!slot)
		return;
	stage0_record_zero(&h);
	h.flags = flags;
	h.request_target = stage0_id_is_upstream_target(in->request_target)
		? (stage0_u32)in->request_target
		: 0u;
	h.target = stage0_id_is_upstream_target(out->target)
		? (stage0_u32)out->target
		: 0u;
	h.keys = (stage0_u32)in->keys;
	h.boot_mode = (stage0_u32)in->boot_mode;
	stage0_handoff_write(mailbox_base, &h);
}

/* ---- Stage 0 multi-slot binary metadata block ---- */

#define STAGE0_EXTRA_FLAG_CLEAN_SPLASH 0x01u

struct stage0_extra_slot {
	stage0_u64 offset;    /* byte offset from arm64 Image base (0 = unused) */
	stage0_u64 size;      /* payload size in bytes */
	stage0_u32 flags;     /* STAGE0_EXTRA_FLAG_* */
	stage0_u32 reserved;
};

typedef char stage0_extra_slot_size_check[(sizeof(struct stage0_extra_slot) == 24u) ? 1 : -1];

#define STAGE0_MULTI_META_BYTES 368u
#define STAGE0_BOOTARG_CAP      64u
#define STAGE0_STACK_BYTES      8192u

struct stage0_multi_meta {
	char       magic[16];          /*   0: "STAGE0-MULTI-V1\0" */
	stage0_u64 stage0_offset;      /*  16: _start byte offset from arm64 Image base */
	stage0_u32 orig_code1;         /*  24: Android kernel code1 branch (0 if standalone) */
	stage0_u32 have_android;       /*  28: 1 if Android kernel present */
	stage0_u64 uefi_offset;        /*  32: Primary macOS UEFI BootShim offset */
	stage0_u64 uefi_size;          /*  40: Primary macOS UEFI BootShim length */
	stage0_u64 orig_image_size;    /*  48: Android kernel original image_size */
	stage0_u64 orig_kernel_size;   /*  56: Android kernel original file size */
	stage0_u64 spmi_core;          /*  64: SPMI arbiter core base */
	stage0_u64 spmi_cnfg;          /*  72: SPMI arbiter config base */
	stage0_u64 spmi_obsv;          /*  80: SPMI observer channels base */
	stage0_u64 mailbox_base;       /*  88: 4 KiB DRAM handoff physical address */
	stage0_u64 splash_base;        /*  96: ABL cont_splash framebuffer base */
	stage0_u64 splash_size;        /* 104: ABL cont_splash framebuffer size */
	stage0_u64 spmi_chnl;          /* 112: SPMI read/write channels base */
	stage0_u16 pon_ppid;           /* 120: PMIC PON PPID */
	stage0_u16 gpio_ppid;          /* 122: PMIC GPIO PPID */
	stage0_u16 sdam_ppid;          /* 124: PMIC SDAM2 PPID */
	stage0_u8  sdam_offset;        /* 126: PMIC SDAM2 mailbox base offset */
	stage0_u8  pon_power_bit;      /* 127 */
	stage0_u8  pon_vol_up_bit;     /* 128 */
	stage0_u8  pon_vol_down_bit;   /* 129 */
	stage0_u8  gpio_vol_up_bit;    /* 130 */
	stage0_u8  gpio_vol_down_bit;  /* 131 */
	stage0_u8  sdam_stage_offset;  /* 132 */
	stage0_u8  reserved0[11];      /* 133 */
	char       charger_args[STAGE0_BOOTARG_CAP];  /* 144 */
	char       recovery_args[STAGE0_BOOTARG_CAP]; /* 208 */
	struct stage0_extra_slot extra[STAGE0_MAX_EXTRA]; /* 272..367 */
};

typedef char stage0_multi_meta_size_check[(sizeof(struct stage0_multi_meta) == STAGE0_MULTI_META_BYTES) ? 1 : -1];

#ifdef __cplusplus
}
#endif

#endif /* ERHAI_STAGE0_MULTI_H */
