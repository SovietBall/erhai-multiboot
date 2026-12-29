/* SPDX-License-Identifier: BSD-2-Clause-Patent */
/*
 * slotboot.efi: standalone AArch64 UEFI chainboot helper for UniXNU.efi.
 *
 * Usage in EFI/UniXNU/unixnu.toml:
 *   [[entry]]
 *   id = "windows"
 *   title = "Windows 11"
 *   type = "efi"
 *   path = "/EFI/MultiBoot/slotboot.efi"
 *   args = "slot=0"
 *
 * Writes the one-shot target [val, ~val] into PMIC SDAM2 (0x071 @ 0x50..0x51)
 * via SPMI arbiter v7 EE 0 with read-back verification, then issues a cold
 * reset so ABL hands clean hardware to Stage 0 multi-slot.
 *
 * Hardware addresses from onepluspad-2pro-macos boards/erhai/board.toml.
 */
#include <stdint.h>
#include <stddef.h>

/* ---- Minimal AArch64 UEFI ABI definitions (UEFI 2.10) ---- */

typedef uint64_t EFI_STATUS;
typedef void    *EFI_HANDLE;
typedef uint16_t CHAR16;

#define EFI_SUCCESS              0ULL
#define EFI_INVALID_PARAMETER    (0x8000000000000000ULL | 2ULL)
#define EFI_UNSUPPORTED          (0x8000000000000000ULL | 3ULL)
#define EFI_DEVICE_ERROR         (0x8000000000000000ULL | 7ULL)
#define EFI_NOT_FOUND            (0x8000000000000000ULL | 14ULL)
#define EFI_TIMEOUT              (0x8000000000000000ULL | 18ULL)
#define EFI_ERROR(s)             (((int64_t)(s)) < 0)

typedef struct {
	uint32_t Data1;
	uint16_t Data2;
	uint16_t Data3;
	uint8_t  Data4[8];
} EFI_GUID;

typedef struct {
	uint64_t Signature;
	uint32_t Revision;
	uint32_t HeaderSize;
	uint32_t CRC32;
	uint32_t Reserved;
} EFI_TABLE_HEADER;

typedef struct EFI_SIMPLE_TEXT_OUTPUT_PROTOCOL EFI_SIMPLE_TEXT_OUTPUT_PROTOCOL;
struct EFI_SIMPLE_TEXT_OUTPUT_PROTOCOL {
	EFI_STATUS (*Reset)(EFI_SIMPLE_TEXT_OUTPUT_PROTOCOL *This, uint8_t Extended);
	EFI_STATUS (*OutputString)(EFI_SIMPLE_TEXT_OUTPUT_PROTOCOL *This, const CHAR16 *String);
};

typedef enum {
	EfiResetCold     = 0,
	EfiResetWarm     = 1,
	EfiResetShutdown = 2
} EFI_RESET_TYPE;

typedef struct {
	EFI_TABLE_HEADER Hdr;
	void *GetTime;
	void *SetTime;
	void *GetWakeupTime;
	void *SetWakeupTime;
	void *SetVirtualAddressMap;
	void *ConvertPointer;
	void *GetVariable;
	void *GetNextVariableName;
	void *SetVariable;
	void *GetNextHighMonotonicCount;
	void (*ResetSystem)(EFI_RESET_TYPE ResetType, EFI_STATUS ResetStatus, uint64_t DataSize, void *ResetData);
} EFI_RUNTIME_SERVICES;

typedef struct {
	EFI_TABLE_HEADER Hdr;
	void *RaiseTPL;
	void *RestoreTPL;
	void *AllocatePages;
	void *FreePages;
	void *GetMemoryMap;
	void *AllocatePool;
	void *FreePool;
	void *CreateEvent;
	void *SetTimer;
	void *WaitForEvent;
	void *SignalEvent;
	void *CloseEvent;
	void *CheckEvent;
	void *InstallProtocolInterface;
	void *ReinstallProtocolInterface;
	void *UninstallProtocolInterface;
	EFI_STATUS (*HandleProtocol)(EFI_HANDLE Handle, const EFI_GUID *Protocol, void **Interface);
	void *Reserved;
	void *RegisterProtocolNotify;
	void *LocateHandle;
	void *LocateDevicePath;
	void *InstallConfigurationTable;
	void *LoadImage;
	void *StartImage;
	void *Exit;
	void *UnloadImage;
	void *ExitBootServices;
	void *GetNextMonotonicCount;
	EFI_STATUS (*Stall)(uint64_t Microseconds);
	void *SetWatchdogTimer;
} EFI_BOOT_SERVICES;

typedef struct {
	EFI_TABLE_HEADER                 Hdr;
	CHAR16                          *FirmwareVendor;
	uint32_t                         FirmwareRevision;
	EFI_HANDLE                       ConsoleInHandle;
	void                            *ConIn;
	EFI_HANDLE                       ConsoleOutHandle;
	EFI_SIMPLE_TEXT_OUTPUT_PROTOCOL *ConOut;
	EFI_HANDLE                       StandardErrorHandle;
	void                            *StdErr;
	EFI_RUNTIME_SERVICES            *RuntimeServices;
	EFI_BOOT_SERVICES               *BootServices;
} EFI_SYSTEM_TABLE;

typedef struct {
	uint32_t          Revision;
	EFI_HANDLE        ParentHandle;
	EFI_SYSTEM_TABLE *SystemTable;
	EFI_HANDLE        DeviceHandle;
	void             *FilePath;
	void             *Reserved;
	uint32_t          LoadOptionsSize;
	void             *LoadOptions;
} EFI_LOADED_IMAGE_PROTOCOL;

_Static_assert(offsetof(EFI_SYSTEM_TABLE, ConOut) == 64, "ConOut offset");
_Static_assert(offsetof(EFI_SYSTEM_TABLE, RuntimeServices) == 88, "RuntimeServices offset");
_Static_assert(offsetof(EFI_SYSTEM_TABLE, BootServices) == 96, "BootServices offset");
_Static_assert(offsetof(EFI_RUNTIME_SERVICES, ResetSystem) == 104, "ResetSystem offset");
_Static_assert(offsetof(EFI_BOOT_SERVICES, HandleProtocol) == 152, "HandleProtocol offset");
_Static_assert(offsetof(EFI_BOOT_SERVICES, Stall) == 248, "Stall offset");
_Static_assert(offsetof(EFI_LOADED_IMAGE_PROTOCOL, LoadOptionsSize) == 48, "LoadOptionsSize offset");
_Static_assert(offsetof(EFI_LOADED_IMAGE_PROTOCOL, LoadOptions) == 56, "LoadOptions offset");

static const EFI_GUID kLoadedImageGuid = {
	0x5B1B31A1u, 0x9562u, 0x11D2u, { 0x8Eu, 0x3Fu, 0x00u, 0xA0u, 0xC9u, 0x69u, 0x72u, 0x3Bu }
};

/* ---- Erhai SM8750 SPMI v7 / PMIC SDAM2 constants (board.toml) ---- */

#define ERHAI_SPMI_CORE       0x0C400000ULL
#define ERHAI_SPMI_CONFIG     0x0C42D000ULL
#define ERHAI_SPMI_OBSERVER   0x0C440000ULL
#define ERHAI_SPMI_CHANNELS   0x0C500000ULL
#define ERHAI_SDAM_PPID       0x071u
#define ERHAI_SDAM_OFFSET     0x50u

#define SPMI_APID_MAP_OFFSET  0x2000u
#define SPMI_MAX_APIDS        1024u
#define SPMI_OBSV_STRIDE      0x20u
#define SPMI_CHNL_STRIDE      0x1000u
#define SPMI_REG_CMD          0x00u
#define SPMI_REG_STATUS       0x08u
#define SPMI_REG_WDATA0       0x10u
#define SPMI_REG_RDATA0       0x18u
#define SPMI_OP_EXT_WRITEL    0u
#define SPMI_OP_EXT_READL     1u
#define SPMI_STATUS_DONE      0x01u
#define SPMI_STATUS_ERRORS    0x0Eu
#define SPMI_POLL_LIMIT_US    1000u

#define TARGET_ANDROID        1u
#define TARGET_FASTBOOT       5u
#define TARGET_EXTRA_BASE     16u
#define TARGET_EXTRA_COUNT    4u

static inline uint32_t mmio_rd32(uint64_t addr)
{
	uint32_t v = *(volatile uint32_t *)(uintptr_t)addr;
	__asm__ volatile("dsb sy" ::: "memory");
	return v;
}

static inline void mmio_wr32(uint64_t addr, uint32_t val)
{
	__asm__ volatile("dsb sy" ::: "memory");
	*(volatile uint32_t *)(uintptr_t)addr = val;
	__asm__ volatile("dsb sy" ::: "memory");
}

static void print_ascii(EFI_SYSTEM_TABLE *st, const char *s)
{
	CHAR16 buf[128];
	size_t n = 0;

	if (!st || !st->ConOut || !st->ConOut->OutputString)
		return;
	while (*s) {
		if (*s == '\n' && n + 2 < sizeof(buf) / sizeof(buf[0])) {
			buf[n++] = L'\r';
			buf[n++] = L'\n';
		} else {
			buf[n++] = (CHAR16)(uint8_t)*s;
		}
		++s;
		if (n + 2 >= sizeof(buf) / sizeof(buf[0])) {
			buf[n] = 0;
			st->ConOut->OutputString(st->ConOut, buf);
			n = 0;
		}
	}
	if (n) {
		buf[n] = 0;
		st->ConOut->OutputString(st->ConOut, buf);
	}
}

static EFI_STATUS spmi_wait(EFI_BOOT_SERVICES *bs, uint64_t ch_base)
{
	for (uint32_t us = 0; us < SPMI_POLL_LIMIT_US; ++us) {
		uint32_t st = mmio_rd32(ch_base + SPMI_REG_STATUS);
		if (st & SPMI_STATUS_DONE)
			return (st & SPMI_STATUS_ERRORS) ? EFI_DEVICE_ERROR : EFI_SUCCESS;
		bs->Stall(1);
	}
	return EFI_TIMEOUT;
}

static EFI_STATUS spmi_find_ee0(uint16_t ppid, uint16_t *out_apid)
{
	uint32_t ver = mmio_rd32(ERHAI_SPMI_CORE);
	uint32_t cnt = mmio_rd32(ERHAI_SPMI_CORE + 4u) & 0x7FFu;

	if ((ver >> 28) != 7u || cnt == 0 || cnt > SPMI_MAX_APIDS)
		return EFI_UNSUPPORTED;
	for (uint32_t i = 0; i < cnt; ++i) {
		uint32_t map = mmio_rd32(ERHAI_SPMI_CORE + SPMI_APID_MAP_OFFSET + 4u * i);
		if (map == 0 || ((map >> 8) & 0xFFFu) != ppid)
			continue;
		if ((mmio_rd32(ERHAI_SPMI_CONFIG + 4u * i) & 0x7u) == 0u) {
			*out_apid = (uint16_t)i;
			return EFI_SUCCESS;
		}
	}
	return EFI_NOT_FOUND;
}

static EFI_STATUS sdam_read8(EFI_BOOT_SERVICES *bs, uint16_t apid, uint8_t reg, uint8_t *val)
{
	uint64_t obsv = ERHAI_SPMI_OBSERVER + (uint64_t)SPMI_OBSV_STRIDE * apid;
	mmio_wr32(obsv + SPMI_REG_CMD, (SPMI_OP_EXT_READL << 27) | ((uint32_t)reg << 4));
	EFI_STATUS st = spmi_wait(bs, obsv);
	if (!EFI_ERROR(st))
		*val = (uint8_t)mmio_rd32(obsv + SPMI_REG_RDATA0);
	return st;
}

static EFI_STATUS sdam_write8_verified(EFI_BOOT_SERVICES *bs, uint16_t apid, uint8_t reg, uint8_t val)
{
	uint64_t chnl = ERHAI_SPMI_CHANNELS + (uint64_t)SPMI_CHNL_STRIDE * apid;
	mmio_wr32(chnl + SPMI_REG_WDATA0, val);
	mmio_wr32(chnl + SPMI_REG_CMD, (SPMI_OP_EXT_WRITEL << 27) | ((uint32_t)reg << 4));
	EFI_STATUS st = spmi_wait(bs, chnl);
	if (EFI_ERROR(st))
		return st;
	uint8_t rb = (uint8_t)~val;
	st = sdam_read8(bs, apid, reg, &rb);
	if (EFI_ERROR(st))
		return st;
	return rb == val ? EFI_SUCCESS : EFI_DEVICE_ERROR;
}

static int parse_uint(const CHAR16 *s, uint32_t max_chars, uint32_t *out)
{
	uint32_t v = 0, i = 0;
	if (!max_chars || s[0] < L'0' || s[0] > L'9')
		return 0;
	while (i < max_chars && s[i] >= L'0' && s[i] <= L'9') {
		v = v * 10u + (uint32_t)(s[i] - L'0');
		if (v > 255u)
			return 0;
		++i;
	}
	*out = v;
	return 1;
}

static int starts_with(const CHAR16 *s, uint32_t rem, const char *lit)
{
	uint32_t i = 0;
	while (lit[i]) {
		if (i >= rem || s[i] != (CHAR16)(uint8_t)lit[i])
			return 0;
		++i;
	}
	return 1;
}

/* Parse "slot=0..3", "target=1..5|16..19", "android", "fastboot". Default: slot=0 (target=16). */
static int parse_target_args(const CHAR16 *opts, uint32_t bytes, uint8_t *target_out)
{
	uint32_t len = bytes / sizeof(CHAR16);
	uint32_t i = 0;

	*target_out = (uint8_t)TARGET_EXTRA_BASE;
	if (!opts || len == 0)
		return 1;

	while (i < len && opts[i] != 0) {
		while (i < len && (opts[i] == L' ' || opts[i] == L'\t' || opts[i] == L'\r' || opts[i] == L'\n'))
			++i;
		if (i >= len || opts[i] == 0)
			break;
		uint32_t rem = len - i;
		if (starts_with(opts + i, rem, "slot=")) {
			uint32_t slot = 0;
			if (!parse_uint(opts + i + 5, rem - 5, &slot) || slot >= TARGET_EXTRA_COUNT)
				return 0;
			*target_out = (uint8_t)(TARGET_EXTRA_BASE + slot);
			return 1;
		}
		if (starts_with(opts + i, rem, "target=")) {
			uint32_t t = 0;
			if (!parse_uint(opts + i + 7, rem - 7, &t))
				return 0;
			if ((t >= 1u && t <= 5u) || (t >= TARGET_EXTRA_BASE && t < TARGET_EXTRA_BASE + TARGET_EXTRA_COUNT)) {
				*target_out = (uint8_t)t;
				return 1;
			}
			return 0;
		}
		if (starts_with(opts + i, rem, "android")) {
			*target_out = TARGET_ANDROID;
			return 1;
		}
		if (starts_with(opts + i, rem, "fastboot")) {
			*target_out = TARGET_FASTBOOT;
			return 1;
		}
		while (i < len && opts[i] != 0 && opts[i] != L' ' && opts[i] != L'\t')
			++i;
	}
	return 1;
}

EFI_STATUS efi_main(EFI_HANDLE ImageHandle, EFI_SYSTEM_TABLE *SystemTable)
{
	EFI_BOOT_SERVICES *bs = SystemTable->BootServices;
	EFI_LOADED_IMAGE_PROTOCOL *loaded = NULL;
	uint8_t target = (uint8_t)TARGET_EXTRA_BASE;
	uint16_t apid = 0;
	EFI_STATUS st;

	if (!EFI_ERROR(bs->HandleProtocol(ImageHandle, &kLoadedImageGuid, (void **)&loaded)) && loaded != NULL) {
		if (!parse_target_args((const CHAR16 *)loaded->LoadOptions, loaded->LoadOptionsSize, &target)) {
			print_ascii(SystemTable, "slotboot: invalid args (expected slot=0..3 or target=N)\n");
			bs->Stall(2000000ULL);
			return EFI_INVALID_PARAMETER;
		}
	}

	st = spmi_find_ee0(ERHAI_SDAM_PPID, &apid);
	if (EFI_ERROR(st)) {
		print_ascii(SystemTable, "slotboot: PMIC SDAM2 not found on SPMI v7\n");
		bs->Stall(2000000ULL);
		return st;
	}

	/* Write complement byte first, then value byte, matching Stage 0 pair protocol. */
	st = sdam_write8_verified(bs, apid, (uint8_t)(ERHAI_SDAM_OFFSET + 1u), (uint8_t)~target);
	if (!EFI_ERROR(st))
		st = sdam_write8_verified(bs, apid, (uint8_t)ERHAI_SDAM_OFFSET, target);
	if (EFI_ERROR(st)) {
		print_ascii(SystemTable, "slotboot: failed to write PMIC SDAM2 target\n");
		bs->Stall(2000000ULL);
		return st;
	}

	print_ascii(SystemTable, "slotboot: target programmed, cold resetting...\n");
	SystemTable->RuntimeServices->ResetSystem(EfiResetCold, EFI_SUCCESS, 0, NULL);

	/* Should not return. */
	bs->Stall(2000000ULL);
	return EFI_DEVICE_ERROR;
}
