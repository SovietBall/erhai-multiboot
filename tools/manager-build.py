#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Pack Erhai MultiBoot Manager RAM boot image and macos_esp boot bundle.

Takes an upstream yzddmr6/onepluspad-2pro-macos v1.0.1 installer.img as the base
Linux kernel, DTB, and userspace (BusyBox, Python 3.12, Noto Sans CJK SC, sgdisk,
avbtool, boot_slot.py), overlays Erhai MultiBoot Manager (/init, /bin/erhai-multiboot-ui,
/opt/erhai-multiboot/), and produces:

  1. OUTDIR/multiboot-manager.img         (Android boot v2 image for `fastboot boot`)
  2. OUTDIR/esp-manager/{Image,initramfs.img,erhai.dtb,cmdline}
                                          (ready to copy to macos_esp/EFI/MultiBoot/manager/)
"""
import argparse
import hashlib
import io
import lzma
import os
from pathlib import Path
import re
import shutil
import struct
import sys

ROOT = Path(__file__).resolve().parent.parent


def align_up(val, boundary):
    return (val + boundary - 1) // boundary * boundary


def parse_android_v2(data):
    if data[:8] != b'ANDROID!':
        raise ValueError('Not an Android boot image')
    k_sz, k_addr, r_sz, r_addr, s_sz, s_addr, t_addr, page_sz, h_ver, os_ver = struct.unpack_from('<10I', data, 8)
    if h_ver != 2:
        raise ValueError(f'Expected Android boot header v2, got v{h_ver}')
    name = data[48:64]
    cmdline = data[64:576].split(b'\0', 1)[0].decode('utf-8', errors='replace')
    extra_cmdline = data[608:1632].split(b'\0', 1)[0].decode('utf-8', errors='replace')
    rec_sz, rec_off, h_sz, dtb_sz, dtb_addr = struct.unpack_from('<IQIIQ', data, 1632)

    off = page_sz
    kernel = data[off:off + k_sz]
    off += align_up(k_sz, page_sz)
    ramdisk = data[off:off + r_sz]
    off += align_up(r_sz, page_sz)
    second = data[off:off + s_sz]
    off += align_up(s_sz, page_sz)
    recovery_dtbo = data[off:off + rec_sz]
    off += align_up(rec_sz, page_sz)
    dtb = data[off:off + dtb_sz]

    return {
        'k_addr': k_addr, 'r_addr': r_addr, 's_addr': s_addr, 't_addr': t_addr,
        'page_sz': page_sz, 'os_ver': os_ver, 'name': name,
        'cmdline': cmdline, 'extra_cmdline': extra_cmdline,
        'dtb_addr': dtb_addr, 'h_sz': h_sz,
        'kernel': kernel, 'ramdisk': ramdisk, 'second': second,
        'recovery_dtbo': recovery_dtbo, 'dtb': dtb,
    }


def build_android_v2(meta, kernel, ramdisk, dtb, cmdline):
    page_sz = meta['page_sz']
    hdr = bytearray(page_sz)
    hdr[0:8] = b'ANDROID!'
    struct.pack_into(
        '<10I', hdr, 8,
        len(kernel), meta['k_addr'],
        len(ramdisk), meta['r_addr'],
        len(meta['second']), meta['s_addr'],
        meta['t_addr'], page_sz, 2, meta['os_ver'],
    )
    hdr[48:64] = meta['name']
    cmd_bytes = cmdline.encode('utf-8')
    if len(cmd_bytes) >= 512:
        raise ValueError('cmdline exceeds 511 bytes')
    hdr[64:64 + len(cmd_bytes)] = cmd_bytes

    # Compute standard SHA-1 boot id (matching mkbootimg v2)
    h = hashlib.sha1()
    for part in (kernel, ramdisk, meta['second'], meta['recovery_dtbo'], dtb):
        h.update(part)
        h.update(struct.pack('<I', len(part)))
    hdr[576:596] = h.digest()

    struct.pack_into(
        '<IQIIQ', hdr, 1632,
        len(meta['recovery_dtbo']), 0, 1660,
        len(dtb), meta['dtb_addr'],
    )

    out = bytearray(hdr)
    for part in (kernel, ramdisk, meta['second'], meta['recovery_dtbo'], dtb):
        if part:
            out.extend(part)
            pad = align_up(len(part), page_sz) - len(part)
            out.extend(b'\0' * pad)
    return bytes(out)


def parse_cpio_newc(raw):
    """Yield (name, header_fields, data) tuples from a SVR4 newc cpio archive."""
    entries = []
    pos = 0
    n = len(raw)
    while pos + 110 <= n:
        magic = raw[pos:pos + 6]
        if magic not in (b'070701', b'070702'):
            raise ValueError(f'Unexpected cpio magic {magic!r} at offset {pos}')
        vals = [int(raw[pos + 6 + i * 8:pos + 14 + i * 8], 16) for i in range(13)]
        ino, mode, uid, gid, nlink, mtime, filesize, devmaj, devmin, rdevmaj, rdevmin, namesize, check = vals
        name_start = pos + 110
        name = raw[name_start:name_start + namesize - 1].decode('utf-8', errors='surrogateescape')
        data_start = align_up(name_start + namesize, 4)
        data = raw[data_start:data_start + filesize]
        pos = align_up(data_start + filesize, 4)
        if name == 'TRAILER!!!':
            break
        entries.append((name, (ino, mode, uid, gid, nlink, mtime, devmaj, devmin, rdevmaj, rdevmin), data))
    return entries


def encode_cpio_entry(name, mode, data, ino, nlink=1):
    name_b = name.encode('utf-8', errors='surrogateescape') + b'\0'
    hdr = (
        f'070701'
        f'{ino:08x}{mode:08x}{0:08x}{0:08x}{nlink:08x}{0:08x}'
        f'{len(data):08x}{0:08x}{0:08x}{0:08x}{0:08x}{len(name_b):08x}{0:08x}'
    ).encode('ascii')
    out = bytearray(hdr)
    out.extend(name_b)
    while len(out) & 3:
        out.append(0)
    out.extend(data)
    while len(out) & 3:
        out.append(0)
    return bytes(out)


def overlay_cpio(base_entries, overlays):
    """Replace or append files/dirs in a parsed cpio archive and emit SVR4 newc bytes."""
    replace_set = {name for name, _, _ in overlays}
    out = bytearray()
    max_ino = 1000
    existing_dirs = set()

    for name, fields, data in base_entries:
        ino, mode, uid, gid, nlink, mtime, devmaj, devmin, rdevmaj, rdevmin = fields
        if ino > max_ino:
            max_ino = ino
        if name in replace_set:
            continue
        if (mode & 0o170000) == 0o040000:
            existing_dirs.add(name)
        name_b = name.encode('utf-8', errors='surrogateescape') + b'\0'
        hdr = (
            f'070701'
            f'{ino:08x}{mode:08x}{uid:08x}{gid:08x}{nlink:08x}{mtime:08x}'
            f'{len(data):08x}{devmaj:08x}{devmin:08x}{rdevmaj:08x}{rdevmin:08x}{len(name_b):08x}{0:08x}'
        ).encode('ascii')
        out.extend(hdr)
        out.extend(name_b)
        while len(out) & 3:
            out.append(0)
        out.extend(data)
        while len(out) & 3:
            out.append(0)

    next_ino = max_ino + 1
    for name, mode, data in overlays:
        if (mode & 0o170000) == 0o040000:
            if name in existing_dirs:
                continue
            existing_dirs.add(name)
        nlink = 2 if (mode & 0o170000) == 0o040000 else 1
        out.extend(encode_cpio_entry(name, mode, data, next_ino, nlink=nlink))
        next_ino += 1

    out.extend(encode_cpio_entry('TRAILER!!!', 0, b'', 0, nlink=1))
    # Pad to 512-byte block
    rem = len(out) % 512
    if rem:
        out.extend(b'\0' * (512 - rem))
    return bytes(out)


def collect_overlays(ui_bin, ntfs_bin, mkntfs_bin, wimlib_bin, sevenz_bin, stage0_bin, slotboot_efi):
    overlays = []
    dirs = [
        'opt/erhai-multiboot',
        'opt/erhai-multiboot/manager',
        'opt/erhai-multiboot/tools',
    ]
    for d in dirs:
        overlays.append((d, 0o040755, b''))

    files = [
        ('init', 0o100755, ROOT / 'manager/init'),
        ('bin/erhai-multiboot-ui', 0o100755, ui_bin),
        ('bin/erhai-ntfs', 0o100755, ntfs_bin),
        ('bin/mkntfs', 0o100755, mkntfs_bin),
        ('bin/wimlib-imagex', 0o100755, wimlib_bin),
        ('bin/7zzs', 0o100755, sevenz_bin),
        ('opt/erhai-multiboot/stage0-multi.bin', 0o100644, stage0_bin),
        ('opt/erhai-multiboot/slotboot.efi', 0o100644, slotboot_efi),
        ('opt/erhai-multiboot/manager/mb_server.py', 0o100755, ROOT / 'manager/mb_server.py'),
        ('opt/erhai-multiboot/manager/usb_web.py', 0o100644, ROOT / 'manager/usb_web.py'),
        ('opt/erhai-multiboot/manager/usb_block.py', 0o100644, ROOT / 'manager/usb_block.py'),
        ('opt/erhai-multiboot/manager/part_mgr.py', 0o100644, ROOT / 'manager/part_mgr.py'),
        ('opt/erhai-multiboot/manager/win_deploy.py', 0o100644, ROOT / 'manager/win_deploy.py'),
        ('opt/erhai-multiboot/tools/boot-pack.py', 0o100755, ROOT / 'tools/boot-pack.py'),
        ('opt/erhai-multiboot/tools/menu-ctl.py', 0o100755, ROOT / 'tools/menu-ctl.py'),
        ('opt/erhai-multiboot/tools/shng-shrink.py', 0o100755, ROOT / 'tools/shng-shrink.py'),
    ]
    for cpio_name, mode, src in files:
        if not src.is_file():
            raise FileNotFoundError(f'Missing required file: {src}')
        overlays.append((cpio_name, mode, src.read_bytes()))
    return overlays


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--base-installer', type=Path, required=True, help='upstream 1.0.1 installer.img')
    p.add_argument('--ui-bin', type=Path, default=ROOT / 'out/ui/erhai-multiboot-ui')
    p.add_argument('--ntfs-bin', type=Path, default=ROOT / 'out/ntfs/erhai-ntfs')
    p.add_argument('--mkntfs-bin', type=Path, default=ROOT / 'out/ntfs/mkntfs')
    p.add_argument('--wimlib-bin', type=Path, default=ROOT / 'out/windeploy/wimlib-imagex')
    p.add_argument('--sevenz-bin', type=Path, default=ROOT / 'out/windeploy/7zzs')
    p.add_argument('--stage0', type=Path, default=ROOT / 'out/stage0-multi.bin')
    p.add_argument('--slotboot', type=Path, default=ROOT / 'out/slotboot.efi')
    p.add_argument('--outdir', type=Path, default=ROOT / 'out')
    args = p.parse_args()

    print(f'Unpacking base installer {args.base_installer} ...', flush=True)
    meta = parse_android_v2(args.base_installer.read_bytes())
    raw_cpio = lzma.decompress(meta['ramdisk'])
    base_entries = parse_cpio_newc(raw_cpio)
    print(f'  Base kernel: {len(meta["kernel"])} B, DTB: {len(meta["dtb"])} B, cpio entries: {len(base_entries)}')

    overlays = collect_overlays(
        args.ui_bin, args.ntfs_bin, args.mkntfs_bin, args.wimlib_bin, args.sevenz_bin,
        args.stage0, args.slotboot,
    )

    # Also build standalone overlay.cpio.xz so the tablet can self-install/update into macos_esp
    # by concatenating base initramfs.img + uncompressed overlay.cpio without recursion.
    overlay_only_cpio = overlay_cpio([], overlays)
    overlay_only_xz = lzma.compress(overlay_only_cpio, format=lzma.FORMAT_XZ, check=lzma.CHECK_CRC32, preset=6)
    args.outdir.mkdir(parents=True, exist_ok=True)
    (args.outdir / 'overlay.cpio.xz').write_bytes(overlay_only_xz)
    overlays.append(('opt/erhai-multiboot/overlay.cpio.xz', 0o100644, overlay_only_xz))

    new_cpio = overlay_cpio(base_entries, overlays)
    print(f'Compressing initramfs ({len(new_cpio) / (1 << 20):.1f} MiB raw, overlay {len(overlay_only_xz) / 1024:.0f} KiB) with XZ CRC32 ...', flush=True)
    # Linux kernel embedded XZ decompressor requires CRC32 check (not default CRC64)
    new_ramdisk = lzma.compress(new_cpio, format=lzma.FORMAT_XZ, check=lzma.CHECK_CRC32, preset=3)
    ramdisk_sha = hashlib.sha256(new_ramdisk).hexdigest()

    # Replace erhai.initrd_sha256 in cmdline
    cmdline = re.sub(r'\berhai\.initrd_sha256=[0-9a-fA-F]+\b', f'erhai.initrd_sha256={ramdisk_sha}', meta['cmdline'])
    if 'erhai.initrd_sha256=' not in cmdline:
        cmdline = f'{cmdline} erhai.initrd_sha256={ramdisk_sha}'.strip()

    boot_img = args.outdir / 'multiboot-manager.img'
    boot_bytes = build_android_v2(meta, meta['kernel'], new_ramdisk, meta['dtb'], cmdline)
    boot_img.write_bytes(boot_bytes)

    esp_dir = args.outdir / 'esp-manager'
    esp_dir.mkdir(parents=True, exist_ok=True)
    (esp_dir / 'Image').write_bytes(meta['kernel'])
    (esp_dir / 'initramfs.img').write_bytes(new_ramdisk)
    (esp_dir / 'erhai.dtb').write_bytes(meta['dtb'])
    (esp_dir / 'cmdline').write_text(cmdline + '\n', encoding='utf-8')

    print(f'Built {boot_img} ({len(boot_bytes) / (1 << 20):.2f} MiB)')
    print(f'Built {esp_dir}/ (initramfs {len(new_ramdisk) / (1 << 20):.2f} MiB, sha256={ramdisk_sha[:12]}...)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
