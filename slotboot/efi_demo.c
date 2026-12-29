/* SPDX-License-Identifier: BSD-2-Clause-Patent */
/*
 * efi-demo.efi: Tiny standalone AArch64 UEFI visual test app.
 * Draws a dark-mode GOP banner + animated countdown bar, prints UEFI firmware/GOP/args info
 * to ConOut, and cleanly returns EFI_SUCCESS to the UniXNU boot menu (no keyboard required).
 */
#include <stdint.h>
#include <stddef.h>

typedef uint64_t EFI_STATUS;
typedef void    *EFI_HANDLE;
typedef uint16_t CHAR16;

#define EFI_SUCCESS  0ULL
#define EFI_ERROR(s) (((int64_t)(s)) < 0)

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

typedef struct {
	uint16_t ScanCode;
	CHAR16   UnicodeChar;
} EFI_INPUT_KEY;

typedef struct EFI_SIMPLE_TEXT_INPUT_PROTOCOL EFI_SIMPLE_TEXT_INPUT_PROTOCOL;
struct EFI_SIMPLE_TEXT_INPUT_PROTOCOL {
	EFI_STATUS (*Reset)(EFI_SIMPLE_TEXT_INPUT_PROTOCOL *This, uint8_t Extended);
	EFI_STATUS (*ReadKeyStroke)(EFI_SIMPLE_TEXT_INPUT_PROTOCOL *This, EFI_INPUT_KEY *Key);
	void *WaitForKey;
};

typedef struct EFI_SIMPLE_TEXT_OUTPUT_PROTOCOL EFI_SIMPLE_TEXT_OUTPUT_PROTOCOL;
struct EFI_SIMPLE_TEXT_OUTPUT_PROTOCOL {
	EFI_STATUS (*Reset)(EFI_SIMPLE_TEXT_OUTPUT_PROTOCOL *This, uint8_t Extended);
	EFI_STATUS (*OutputString)(EFI_SIMPLE_TEXT_OUTPUT_PROTOCOL *This, const CHAR16 *String);
	void *TestString;
	void *QueryMode;
	void *SetMode;
	EFI_STATUS (*SetAttribute)(EFI_SIMPLE_TEXT_OUTPUT_PROTOCOL *This, uint64_t Attribute);
	EFI_STATUS (*ClearScreen)(EFI_SIMPLE_TEXT_OUTPUT_PROTOCOL *This);
	EFI_STATUS (*SetCursorPosition)(EFI_SIMPLE_TEXT_OUTPUT_PROTOCOL *This, uint64_t Column, uint64_t Row);
};

typedef struct {
	uint8_t Blue, Green, Red, Reserved;
} EFI_GRAPHICS_OUTPUT_BLT_PIXEL;

typedef struct {
	uint32_t Version;
	uint32_t HorizontalResolution;
	uint32_t VerticalResolution;
	uint32_t PixelFormat;
	uint32_t PixelInfo[4];
	uint32_t PixelsPerScanLine;
} EFI_GRAPHICS_OUTPUT_MODE_INFORMATION;

typedef struct {
	uint32_t                              MaxMode;
	uint32_t                              Mode;
	EFI_GRAPHICS_OUTPUT_MODE_INFORMATION *Info;
	uint64_t                              SizeOfInfo;
	uint64_t                              FrameBufferBase;
	uint64_t                              FrameBufferSize;
} EFI_GRAPHICS_OUTPUT_PROTOCOL_MODE;

typedef struct EFI_GRAPHICS_OUTPUT_PROTOCOL EFI_GRAPHICS_OUTPUT_PROTOCOL;
struct EFI_GRAPHICS_OUTPUT_PROTOCOL {
	void *QueryMode;
	void *SetMode;
	EFI_STATUS (*Blt)(
		EFI_GRAPHICS_OUTPUT_PROTOCOL *This,
		EFI_GRAPHICS_OUTPUT_BLT_PIXEL *BltBuffer,
		uint32_t BltOperation,
		uint64_t SrcX, uint64_t SrcY,
		uint64_t DstX, uint64_t DstY,
		uint64_t Width, uint64_t Height,
		uint64_t Delta);
	EFI_GRAPHICS_OUTPUT_PROTOCOL_MODE *Mode;
};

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
	void *ConnectController;
	void *DisconnectController;
	void *OpenProtocol;
	void *CloseProtocol;
	void *OpenProtocolInformation;
	void *ProtocolsPerHandle;
	void *LocateHandleBuffer;
	EFI_STATUS (*LocateProtocol)(const EFI_GUID *Protocol, void *Registration, void **Interface);
} EFI_BOOT_SERVICES;

typedef struct {
	EFI_TABLE_HEADER                 Hdr;
	CHAR16                          *FirmwareVendor;
	uint32_t                         FirmwareRevision;
	EFI_HANDLE                       ConsoleInHandle;
	EFI_SIMPLE_TEXT_INPUT_PROTOCOL  *ConIn;
	EFI_HANDLE                       ConsoleOutHandle;
	EFI_SIMPLE_TEXT_OUTPUT_PROTOCOL *ConOut;
	EFI_HANDLE                       StandardErrorHandle;
	void                            *StdErr;
	void                            *RuntimeServices;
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

_Static_assert(offsetof(EFI_BOOT_SERVICES, LocateProtocol) == 320, "LocateProtocol offset");
_Static_assert(offsetof(EFI_GRAPHICS_OUTPUT_PROTOCOL, Blt) == 16, "GOP Blt offset");
_Static_assert(offsetof(EFI_GRAPHICS_OUTPUT_PROTOCOL, Mode) == 24, "GOP Mode offset");

static const EFI_GUID kLoadedImageGuid = {
	0x5B1B31A1u, 0x9562u, 0x11D2u, { 0x8Eu, 0x3Fu, 0x00u, 0xA0u, 0xC9u, 0x69u, 0x72u, 0x3Bu }
};
static const EFI_GUID kGopGuid = {
	0x9042A9DEu, 0x23DCu, 0x4A38u, { 0x96u, 0xFBu, 0x7Au, 0xDEu, 0xD0u, 0x80u, 0x51u, 0x6Au }
};

static void print_str(EFI_SYSTEM_TABLE *st, const char *s)
{
	CHAR16 buf[128];
	size_t n = 0;
	if (!st || !st->ConOut || !st->ConOut->OutputString)
		return;
	while (*s) {
		if (*s == '\n' && n + 2 < 128) {
			buf[n++] = L'\r';
			buf[n++] = L'\n';
		} else {
			buf[n++] = (CHAR16)(uint8_t)*s;
		}
		++s;
		if (n + 2 >= 128) {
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

static void print_dec(EFI_SYSTEM_TABLE *st, uint64_t v)
{
	char buf[32];
	int i = 0;
	if (v == 0) {
		print_str(st, "0");
		return;
	}
	while (v > 0 && i < 31) {
		buf[i++] = (char)('0' + (v % 10));
		v /= 10;
	}
	for (int a = 0, b = i - 1; a < b; ++a, --b) {
		char t = buf[a]; buf[a] = buf[b]; buf[b] = t;
	}
	buf[i] = 0;
	print_str(st, buf);
}

static void print_hex(EFI_SYSTEM_TABLE *st, uint64_t v)
{
	static const char H[] = "0123456789ABCDEF";
	char buf[20];
	buf[0] = '0'; buf[1] = 'x';
	for (int i = 0; i < 16; ++i)
		buf[2 + i] = H[(v >> ((15 - i) * 4)) & 0xFu];
	buf[18] = 0;
	print_str(st, buf);
}

static void fill_rect(EFI_GRAPHICS_OUTPUT_PROTOCOL *gop, uint32_t x, uint32_t y, uint32_t w, uint32_t h,
                      uint8_t r, uint8_t g, uint8_t b)
{
	EFI_GRAPHICS_OUTPUT_BLT_PIXEL px = { b, g, r, 0 };
	gop->Blt(gop, &px, 0 /* EfiBltVideoFill */, 0, 0, x, y, w, h, 0);
}

EFI_STATUS efi_main(EFI_HANDLE ImageHandle, EFI_SYSTEM_TABLE *SystemTable)
{
	EFI_BOOT_SERVICES *bs = SystemTable->BootServices;
	EFI_GRAPHICS_OUTPUT_PROTOCOL *gop = NULL;
	EFI_LOADED_IMAGE_PROTOCOL *loaded = NULL;

	if (SystemTable->ConOut) {
		if (SystemTable->ConOut->SetAttribute)
			SystemTable->ConOut->SetAttribute(SystemTable->ConOut, 0x0F); /* Bright white on black */
		if (SystemTable->ConOut->ClearScreen)
			SystemTable->ConOut->ClearScreen(SystemTable->ConOut);
	}

	uint32_t sw = 0, sh = 0;
	if (!EFI_ERROR(bs->LocateProtocol(&kGopGuid, NULL, (void **)&gop)) && gop && gop->Mode && gop->Mode->Info) {
		sw = gop->Mode->Info->HorizontalResolution;
		sh = gop->Mode->Info->VerticalResolution;
		/* Draw a crisp colorful test strip + dark card in the lower half of the screen */
		if (sw >= 800 && sh >= 600) {
			uint32_t cy = sh / 2 + 40;
			uint32_t cw = sw - 320;
			uint32_t ch = sh / 3;
			fill_rect(gop, 160, cy, cw, ch, 0x14, 0x16, 0x1B);
			/* 5-color SMPTE-like accent strip across top of card */
			static const uint8_t cols[5][3] = {
				{ 0x9C, 0xBE, 0xFF }, { 0x82, 0xDA, 0xA4 }, { 0xF5, 0xB9, 0x71 },
				{ 0xF8, 0x71, 0x71 }, { 0xC0, 0x84, 0xFC },
			};
			uint32_t seg = cw / 5;
			for (uint32_t i = 0; i < 5; ++i)
				fill_rect(gop, 160 + i * seg, cy, (i == 4) ? (cw - 4 * seg) : seg, 24,
				          cols[i][0], cols[i][1], cols[i][2]);
		}
	}

	print_str(SystemTable, "\n  =====================================================\n");
	print_str(SystemTable, "    Erhai MultiBoot - ARM64 UEFI Test Application OK!\n");
	print_str(SystemTable, "  =====================================================\n\n");

	print_str(SystemTable, "  Firmware Vendor : ");
	if (SystemTable->FirmwareVendor && SystemTable->ConOut && SystemTable->ConOut->OutputString)
		SystemTable->ConOut->OutputString(SystemTable->ConOut, SystemTable->FirmwareVendor);
	print_str(SystemTable, "\n  UEFI Revision   : ");
	print_dec(SystemTable, SystemTable->Hdr.Revision >> 16);
	print_str(SystemTable, ".");
	print_dec(SystemTable, SystemTable->Hdr.Revision & 0xFFFFu);
	print_str(SystemTable, "\n");

	if (gop && gop->Mode && gop->Mode->Info) {
		print_str(SystemTable, "  GOP Display     : ");
		print_dec(SystemTable, sw);
		print_str(SystemTable, " x ");
		print_dec(SystemTable, sh);
		print_str(SystemTable, "   FB=");
		print_hex(SystemTable, gop->Mode->FrameBufferBase);
		print_str(SystemTable, "\n");
	}

	print_str(SystemTable, "  Launch Args     : ");
	if (!EFI_ERROR(bs->HandleProtocol(ImageHandle, &kLoadedImageGuid, (void **)&loaded)) &&
	    loaded && loaded->LoadOptions && loaded->LoadOptionsSize >= 2) {
		CHAR16 tmp[128];
		uint32_t chars = loaded->LoadOptionsSize / 2;
		if (chars > 127) chars = 127;
		const CHAR16 *src = (const CHAR16 *)loaded->LoadOptions;
		uint32_t i = 0;
		for (; i < chars && src[i] != 0; ++i)
			tmp[i] = src[i];
		tmp[i] = 0;
		if (SystemTable->ConOut && SystemTable->ConOut->OutputString)
			SystemTable->ConOut->OutputString(SystemTable->ConOut, tmp);
	} else {
		print_str(SystemTable, "(none)");
	}
	print_str(SystemTable, "\n\n  Press any key (or wait 8s) to return to UniXNU boot menu...\n");

	/* Drain stale keys */
	EFI_INPUT_KEY key;
	if (SystemTable->ConIn && SystemTable->ConIn->ReadKeyStroke) {
		while (!EFI_ERROR(SystemTable->ConIn->ReadKeyStroke(SystemTable->ConIn, &key))) {}
	}

	/* 8-second animated progress bar (80 steps x 100ms) */
	for (uint32_t step = 0; step <= 80; ++step) {
		if (gop && sw >= 800 && sh >= 600) {
			uint32_t bx = 240, by = sh / 2 + sh / 6, bw = sw - 480, bh = 36;
			if (step == 0)
				fill_rect(gop, bx, by, bw, bh, 0x26, 0x2A, 0x33);
			uint32_t fw = (bw * step) / 80;
			if (fw > 0)
				fill_rect(gop, bx, by, fw, bh, 0x82, 0xDA, 0xA4);
		}
		if (SystemTable->ConIn && SystemTable->ConIn->ReadKeyStroke) {
			if (!EFI_ERROR(SystemTable->ConIn->ReadKeyStroke(SystemTable->ConIn, &key)))
				break;
		}
		bs->Stall(100000ULL);
	}

	return EFI_SUCCESS;
}
