#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Pack or inspect a multi-slot Stage 0 boot_a image for OnePlus Pad 2 Pro (erhai).

Supports:
  - Extracting Android kernel + primary macOS UEFI directly from an existing
    onepluspad-2pro-macos boot_a.img (upstream STAGE0-META-V1) or an already
    multi-slot STAGE0-MULTI-V1 boot_a.img (idempotent repack).
  - Attaching up to 4 extra ARM64 boot payloads (e.g. WoA erhai-uefi*.img,
    alternative UEFI images, or raw ARM64 kernels without ramdisk).
  - Preserving AVB hash footer and os_version / security_patch properties.
"""
import argparse
import hashlib
import hmac
import os
from pathlib import Path
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import tomllib
import zlib

ROOT = Path(__file__).resolve().parents[1]
MACOS_REPO = Path(os.environ.get('ERHAI_MACOS_REPO', Path(__file__).resolve().parents[2] / 'onepluspad-2pro-macos'))
DEFAULT_STAGE0 = ROOT / 'out/stage0-multi.bin'
DEFAULT_BOARD = MACOS_REPO / 'boards/erhai/board.toml'
DEFAULT_GOP = MACOS_REPO / 'boards/erhai/gop.toml'
DEFAULT_AVBTOOL = MACOS_REPO / 'tools/build-support/avbtool.py'

PAGE = 4096
SHIM_ALIGN = 2 << 20
BRANCH_LIMIT = 1 << 27
V4_HEADER_BYTES = 1584
STAGE0_LIMIT = 65536
STAGE0_BOOTARG_CAP = 64
STAGE0_STACK_BYTES = 8192
STAGE0_MAX_EXTRA = 4
STAGE0_EXTRA_FLAG_CLEAN_SPLASH = 1

UPSTREAM_MAGIC = b'STAGE0-META-V1\0\0'
UPSTREAM_META_BYTES = 272
MULTI_MAGIC = b'STAGE0-MULTI-V1\0'
MULTI_META_BYTES = 368

META_BASE = struct.Struct('<QII4Q7QHHH7B11x64s64s')
EXTRA_SLOT = struct.Struct('<QQII')
assert 16 + META_BASE.size == UPSTREAM_META_BYTES
assert 16 + META_BASE.size + STAGE0_MAX_EXTRA * EXTRA_SLOT.size == MULTI_META_BYTES

BOOT_VERSION_PROPS = ('com.android.build.boot.os_version', 'com.android.build.boot.security_patch')


def fail(msg):
    raise ValueError(msg)


def need(cond, msg):
    if not cond:
        fail(msg)


def align(n, boundary=PAGE):
    return (n + boundary - 1) // boundary * boundary


def u32(buf, off):
    return struct.unpack_from('<I', buf, off)[0]


def sha256_hex(data):
    return hashlib.sha256(data).hexdigest()


def encode_bootarg_tokens(tokens, name):
    need(isinstance(tokens, list) and all(isinstance(t, str) and t and not any(c.isspace() for c in t) for t in tokens),
         f'{name}: invalid bootarg list')
    joined = ' '.join(tokens).encode('ascii')
    need(len(joined) < STAGE0_BOOTARG_CAP, f'{name}: exceeds {STAGE0_BOOTARG_CAP - 1} bytes')
    return joined.ljust(STAGE0_BOOTARG_CAP, b'\0')


def load_board(board_path, gop_path):
    raw = tomllib.loads(Path(board_path).read_text(encoding='utf-8'))
    stage0 = raw['boot']['stage0']
    inp = raw['input']
    if 'spmi_core' in stage0:
        spmi = (stage0['spmi_core'], stage0['spmi_cnfg'], stage0['spmi_obsv'], stage0['spmi_chnl'])
    else:
        torch = raw['adt']['chosen']['erhai-torch']['u64']
        spmi = (torch['spmi-core'], torch['spmi-config'], torch['spmi-observer'], torch['spmi-channels'])
    gop = tomllib.loads(Path(gop_path).read_text(encoding='utf-8'))['arm-io']['gop-display']['u64']
    return dict(
        kernel_load=stage0['kernel_load'],
        initrd_top=stage0['initrd_top'],
        dtb_window=stage0['dtb_window'],
        boot_bytes=stage0['boot_bytes'],
        spmi_core=spmi[0],
        spmi_cnfg=spmi[1],
        spmi_obsv=spmi[2],
        spmi_chnl=spmi[3],
        mailbox_base=stage0['mailbox_base'],
        splash_base=gop['framebuffer-base'],
        splash_size=gop['framebuffer-size'],
        pon_ppid=inp['pon_ppid'],
        gpio_ppid=inp['gpio_ppid'],
        sdam_ppid=stage0['sdam_ppid'],
        sdam_offset=stage0.get('sdam_offset', 0),
        sdam_stage_offset=stage0.get('sdam_stage_offset', 0),
        pon_power_bit=inp['pon_power_bit'],
        pon_vol_up_bit=inp['pon_vol_up_bit'],
        pon_vol_down_bit=inp['pon_vol_down_bit'],
        gpio_vol_up_bit=inp['gpio_vol_up_bit'],
        gpio_vol_down_bit=inp['gpio_vol_down_bit'],
        charger_args=encode_bootarg_tokens(stage0.get('charger_bootargs', []), 'charger_bootargs'),
        recovery_args=encode_bootarg_tokens(stage0.get('recovery_bootargs', []), 'recovery_bootargs'),
    )


def parse_avb_footer(data):
    if len(data) < 64 or data[-64:-60] != b'AVBf':
        return None
    footer = data[-64:]
    _, _, orig_size, vb_off, vb_size = struct.unpack_from('>IIQQQ', footer, 4)
    need(0 < orig_size <= vb_off and 256 <= vb_size and vb_off + vb_size <= len(data) - 64,
         'invalid AVB footer bounds')
    vb = data[vb_off:vb_off + vb_size]
    need(vb[:4] == b'AVB0', 'missing AVB0 header')
    fields = struct.unpack_from('>IIQQIQQQQQQQQQQQII', vb, 4)
    auth_size, aux_size, alg = fields[2], fields[3], fields[4]
    desc_off, desc_size = fields[13], fields[14]
    rollback, flags, rollback_loc = fields[15], fields[16], fields[17]
    pos = 256 + auth_size + desc_off
    end = pos + desc_size
    props = {}
    partition_name = None
    while pos < end:
        tag, num_bytes = struct.unpack_from('>QQ', vb, pos)
        pos += 16
        body = vb[pos:pos + num_bytes]
        pos += num_bytes
        if tag == 0:
            klen, vlen = struct.unpack_from('>QQ', body, 0)
            key = body[16:16 + klen].decode('utf-8')
            val = body[17 + klen:17 + klen + vlen].decode('utf-8')
            props[key] = val
        elif tag == 2:
            img_len = struct.unpack_from('>Q', body, 0)[0]
            hash_alg = body[8:40].split(b'\0', 1)[0].decode('ascii', errors='replace')
            nlen, slen, dlen = struct.unpack_from('>III', body, 40)
            partition_name = body[116:116 + nlen].decode('utf-8')
            salt = body[116 + nlen:116 + nlen + slen]
            digest = body[116 + nlen + slen:116 + nlen + slen + dlen]
            need(img_len == orig_size, 'AVB image_size mismatch')
            h = hashlib.new(hash_alg, salt)
            h.update(memoryview(data)[:orig_size])
            need(hmac.compare_digest(h.digest(), digest), 'AVB hash digest mismatch')
    need(partition_name == 'boot', f'expected AVB partition "boot", got {partition_name!r}')
    return dict(
        original_size=orig_size,
        partition_size=len(data),
        algorithm=alg,
        rollback_index=rollback,
        rollback_index_location=rollback_loc,
        flags=flags,
        props=props,
    )


def inspect_arm64_image(blob, label='image'):
    need(len(blob) >= 64 and blob[56:60] == b'ARMd', f'{label}: not an uncompressed arm64 Image (missing ARMd magic)')
    code1, text_off, image_size, flags = struct.unpack_from('<IQQQ', blob, 4)
    need((flags & 1) == 0, f'{label}: big-endian arm64 Image unsupported')
    return code1, text_off, image_size


def decompress_kernel_stream(raw):
    """Decompress a gzipped kernel (possibly with an appended DTB) into (kernel, tail)."""
    if raw[:2] != b'\x1f\x8b':
        return raw, b''
    dec = zlib.decompressobj(wbits=31)
    kernel = dec.decompress(raw) + dec.flush()
    return kernel, dec.unused_data


def extract_extra_payload(path):
    """Extract an uncompressed ARM64 Image from an Android v2/v4 boot.img (gzipped or raw) or a raw Image file."""
    data = Path(path).read_bytes()
    avb = parse_avb_footer(data)
    body = data[:avb['original_size']] if avb else data
    if len(body) >= PAGE and body[:8] == b'ANDROID!':
        ver = u32(body, 40)
        if ver == 4:
            ksize, rsize, _, hsize = struct.unpack_from('<4I', body, 8)
            need(hsize == V4_HEADER_BYTES and PAGE + align(ksize) <= len(body), f'{path}: malformed v4 boot.img')
            need(rsize <= 64, f'{path}: carries a {rsize}-byte ramdisk; extract Image+initrd+dtb to ESP with type="linux" instead')
            raw = bytes(body[PAGE:PAGE + ksize])
            kernel, _ = decompress_kernel_stream(raw)
        elif ver == 2:
            ksize, rsize = u32(body, 8), u32(body, 16)
            need(rsize <= 64, f'{path}: carries a {rsize}-byte ramdisk; extract Image+initrd+dtb to ESP with type="linux" instead')
            raw = bytes(body[PAGE:PAGE + ksize])
            kernel, _ = decompress_kernel_stream(raw)
        else:
            fail(f'{path}: unsupported Android boot header version {ver}')
    else:
        kernel, _ = decompress_kernel_stream(body)

    # Reject if already Stage 0 hooked.
    need(UPSTREAM_MAGIC not in kernel and MULTI_MAGIC not in kernel,
         f'{path}: payload is already Stage 0 hooked; pass an unhooked UEFI/kernel boot.img')
    inspect_arm64_image(kernel, str(path))
    return kernel


def unhook_kernel(kernel):
    """Parse upstream STAGE0-META-V1 or STAGE0-MULTI-V1 hooked kernel.
    Returns dict(kind, have_android, android_kernel, uefi_shim, extras) or None if unhooked."""
    pos_multi = kernel.find(MULTI_MAGIC)
    pos_up = kernel.find(UPSTREAM_MAGIC)
    if pos_multi >= 0:
        need(kernel.find(MULTI_MAGIC, pos_multi + 1) < 0, 'duplicate STAGE0-MULTI-V1 markers')
        kind, pos = 'multi', pos_multi
    elif pos_up >= 0:
        need(kernel.find(UPSTREAM_MAGIC, pos_up + 1) < 0, 'duplicate STAGE0-META-V1 markers')
        kind, pos = 'upstream', pos_up
    else:
        return None

    need(len(kernel) >= 64 and kernel[56:60] == b'ARMd', 'corrupt hooked kernel header')
    fields = META_BASE.unpack_from(kernel, pos + 16)
    stage0_off, orig_code1, have_android, uefi_off, uefi_size, orig_img_size, orig_kern_size = fields[:7]
    code1 = u32(kernel, 4)
    need(code1 >> 26 == 0b000101 and 4 + ((code1 & 0x03FFFFFF) << 2) == stage0_off,
         'hooked code1 does not branch to stage0_offset')
    need(uefi_size > 0 and uefi_off + uefi_size <= len(kernel), 'invalid uefi bounds')
    shim = bytes(kernel[uefi_off:uefi_off + uefi_size])

    extras = {}
    if kind == 'multi':
        base = pos + 16 + META_BASE.size
        for i in range(STAGE0_MAX_EXTRA):
            off, sz, flg, _ = EXTRA_SLOT.unpack_from(kernel, base + i * EXTRA_SLOT.size)
            if off and sz:
                need(off + sz <= len(kernel), f'extra slot {i} out of bounds')
                extras[i] = dict(offset=off, size=sz, flags=flg, data=bytes(kernel[off:off + sz]))

    android_kernel = None
    if have_android:
        need(64 <= orig_kern_size <= orig_img_size <= stage0_off, 'invalid original Android kernel bounds')
        restored = bytearray(kernel[:orig_kern_size])
        struct.pack_into('<I', restored, 4, orig_code1)
        struct.pack_into('<Q', restored, 16, orig_img_size)
        android_kernel = bytes(restored)

    return dict(
        kind=kind,
        have_android=bool(have_android),
        android_kernel=android_kernel,
        uefi_shim=shim,
        uefi_offset=uefi_off,
        uefi_size=uefi_size,
        stage0_offset=stage0_off,
        extras=extras,
    )


def parse_boot_image(data):
    avb = parse_avb_footer(data)
    body = data[:avb['original_size']] if avb else data
    need(len(body) >= PAGE and body[:8] == b'ANDROID!', 'not an Android boot.img')
    ver = u32(body, 40)
    need(ver == 4, f'expected Android v4 boot.img, got v{ver}')
    ksize, rsize, osv, hsize = struct.unpack_from('<4I', body, 8)
    need(hsize == V4_HEADER_BYTES, f'unexpected v4 header size {hsize}')
    sig_size = u32(body, V4_HEADER_BYTES - 4)
    ramdisk_off = PAGE + align(ksize)
    need(ramdisk_off + align(rsize) + align(sig_size) <= len(body), 'truncated v4 boot.img')
    raw_kernel = bytes(body[PAGE:PAGE + ksize])
    kernel, _ = decompress_kernel_stream(raw_kernel)
    ramdisk = bytes(body[ramdisk_off:ramdisk_off + rsize])
    hooked = unhook_kernel(kernel)
    return dict(
        header=bytearray(body[:hsize]),
        kernel=kernel,
        ramdisk=ramdisk,
        os_version=osv,
        avb=avb,
        hooked=hooked,
    )


def validate_stage0_multi(stage0):
    need(MULTI_META_BYTES + STAGE0_STACK_BYTES < len(stage0) <= STAGE0_LIMIT and len(stage0) % 4 == 0,
         f'invalid stage0-multi.bin size ({len(stage0)} bytes)')
    pos = stage0.find(MULTI_MAGIC)
    need(pos >= 0 and stage0.find(MULTI_MAGIC, pos + 1) < 0, 'STAGE0-MULTI-V1 marker not found uniquely')
    need(pos % 16 == 0, 'stage0_meta not 16-byte aligned')
    need(pos + MULTI_META_BYTES + STAGE0_STACK_BYTES <= len(stage0), 'stage0_meta/stack truncated')
    need(not any(stage0[pos + 16:pos + MULTI_META_BYTES]), 'stage0-multi template metadata is already populated')
    return pos


def compose_multi_kernel(android_kernel, stage0, meta_pos, uefi_shim, extra_slots, board, ramdisk_len):
    if android_kernel is not None:
        orig_code1, _, orig_img_size = inspect_arm64_image(android_kernel, 'Android kernel')
        need(orig_code1 >> 26 == 0b000101, 'Android kernel code1 is not an unconditional branch')
        stage0_off = align(orig_img_size, PAGE)
        need(stage0_off - 4 < BRANCH_LIMIT, 'stage0_offset exceeds arm64 branch range')
        have_android = 1
        orig_kern_size = len(android_kernel)
    else:
        orig_code1, orig_img_size, orig_kern_size = 0, 0, 0
        stage0_off = PAGE
        have_android = 0

    uefi_off = align(stage0_off + len(stage0), SHIM_ALIGN)
    cursor = uefi_off + len(uefi_shim)

    placed_extras = [(0, 0, 0)] * STAGE0_MAX_EXTRA
    extra_blobs = []
    for slot_idx in sorted(extra_slots):
        need(0 <= slot_idx < STAGE0_MAX_EXTRA, f'slot index {slot_idx} out of range 0..{STAGE0_MAX_EXTRA - 1}')
        blob = extra_slots[slot_idx]
        off = align(cursor, SHIM_ALIGN)
        placed_extras[slot_idx] = (off, len(blob), STAGE0_EXTRA_FLAG_CLEAN_SPLASH)
        extra_blobs.append((off, blob))
        cursor = off + len(blob)

    total_img_size = align(cursor, PAGE)
    window_limit = board['initrd_top'] - board['dtb_window'] - align(ramdisk_len, PAGE)
    need(board['kernel_load'] + total_img_size <= window_limit,
         f'combined image ({total_img_size:#x}) exceeds bootloader load window')

    populated = bytearray(stage0)
    META_BASE.pack_into(
        populated, meta_pos + 16,
        stage0_off, orig_code1, have_android,
        uefi_off, len(uefi_shim), orig_img_size, orig_kern_size,
        board['spmi_core'], board['spmi_cnfg'], board['spmi_obsv'],
        board['mailbox_base'], board['splash_base'], board['splash_size'],
        board['spmi_chnl'],
        board['pon_ppid'], board['gpio_ppid'], board['sdam_ppid'],
        board['sdam_offset'], board['pon_power_bit'], board['pon_vol_up_bit'],
        board['pon_vol_down_bit'], board['gpio_vol_up_bit'], board['gpio_vol_down_bit'],
        board['sdam_stage_offset'], board['charger_args'], board['recovery_args'],
    )
    extra_base = meta_pos + 16 + META_BASE.size
    for i, (off, sz, flg) in enumerate(placed_extras):
        EXTRA_SLOT.pack_into(populated, extra_base + i * EXTRA_SLOT.size, off, sz, flg, 0)

    out = bytearray(cursor)
    if android_kernel is not None:
        out[:len(android_kernel)] = android_kernel
        struct.pack_into('<I', out, 4, 0x14000000 | ((stage0_off - 4) >> 2))
        struct.pack_into('<Q', out, 16, total_img_size)
    else:
        struct.pack_into('<IIQQQ', out, 0, 0xD503201F, 0x14000000 | ((stage0_off - 4) >> 2), 0, total_img_size, 0x8)
        out[56:60] = b'ARMd'

    out[stage0_off:stage0_off + len(populated)] = populated
    out[uefi_off:uefi_off + len(uefi_shim)] = uefi_shim
    for off, blob in extra_blobs:
        out[off:off + len(blob)] = blob
    return bytes(out)


def write_android_v4(header, kernel, ramdisk):
    hdr = bytearray(header)
    struct.pack_into('<I', hdr, 8, len(kernel))
    struct.pack_into('<I', hdr, V4_HEADER_BYTES - 4, 0)
    out = bytearray(hdr) + bytes(PAGE - len(hdr))
    for sec in (kernel, ramdisk):
        if sec:
            out += sec + bytes((-len(sec)) % PAGE)
    return bytes(out)


def seal_boot(payload, capacity, avb_meta, avbtool, output_path):
    need(len(payload) + (1 << 20) <= capacity,
         f'payload ({len(payload)} B) leaves insufficient space in boot_a ({capacity} B)')
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if os.path.lexists(output_path):
        need(stat.S_ISREG(os.lstat(output_path).st_mode), f'{output_path}: not a regular file')

    rollback = avb_meta['rollback_index'] if avb_meta else 0
    location = avb_meta['rollback_index_location'] if avb_meta else 0
    flags = avb_meta['flags'] if avb_meta else 0
    props = avb_meta['props'] if avb_meta else {}

    salt_seed = bytearray(b'erhai-multiboot-avb-salt\0boot\0') + hashlib.sha256(payload).digest()
    for k in sorted(props):
        salt_seed += k.encode('utf-8') + b'\0' + props[k].encode('utf-8') + b'\0'
    salt = sha256_hex(salt_seed)

    cmd = [
        sys.executable, str(avbtool), 'add_hash_footer',
        '--partition_name', 'boot',
        '--partition_size', str(capacity),
        '--algorithm', 'NONE',
        '--hash_algorithm', 'sha256',
        '--salt', salt,
        '--rollback_index', str(rollback),
        '--rollback_index_location', str(location),
        '--flags', str(flags),
    ]
    for k in sorted(props):
        cmd.extend(['--prop', f'{k}:{props[k]}'])

    fd, tmp_name = tempfile.mkstemp(prefix='.boot-pack.', dir=output_path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(payload)
        subprocess.run([*cmd, '--image', str(tmp_path)], check=True, capture_output=True, text=True)
        os.replace(tmp_path, output_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def cmd_inspect(args):
    data = Path(args.image).read_bytes()
    info = parse_boot_image(data)
    print(f'Image: {args.image} ({len(data)} bytes)')
    if info['avb']:
        avb = info['avb']
        print(f'AVB: sealed, orig={avb["original_size"]} B, part={avb["partition_size"]} B, props={avb["props"]}')
    else:
        print('AVB: unsealed')
    h = info['hooked']
    if not h:
        print('Stage 0: none (plain Android v4 boot.img)')
        return 0
    print(f'Stage 0: {h["kind"]} at offset {h["stage0_offset"]:#x}')
    print(f'  Android kernel: {"present (" + str(len(h["android_kernel"])) + " B)" if h["have_android"] else "none"}')
    print(f'  Primary UEFI:   offset {h["uefi_offset"]:#x}, size {h["uefi_size"]} B ({h["uefi_size"] / (1 << 20):.2f} MiB)')
    if h['extras']:
        for idx, slot in sorted(h['extras'].items()):
            print(f'  Extra slot {idx} (target={16 + idx}): offset {slot["offset"]:#x}, size {slot["size"]} B '
                  f'({slot["size"] / (1 << 20):.2f} MiB), flags={slot["flags"]:#x}')
    else:
        print('  Extra slots:    none')
    return 0


def cmd_pack(args):
    board = load_board(args.board, args.gop)
    stage0 = Path(args.stage0).read_bytes()
    meta_pos = validate_stage0_multi(stage0)

    base_data = Path(args.base_boot).read_bytes()
    base = parse_boot_image(base_data)
    need(base['hooked'] is not None, f'{args.base_boot}: expected an existing onepluspad-2pro-macos hooked boot_a.img')

    android_kernel = base['hooked']['android_kernel']
    uefi_shim = base['hooked']['uefi_shim']
    extras = {}
    if not args.clear_slots:
        for idx, slot in base['hooked']['extras'].items():
            extras[idx] = slot['data']

    for spec in args.slot or ():
        need('=' in spec, f'invalid --slot {spec!r}; expected INDEX=PATH (e.g. 0=/path/to/woa-uefi.img)')
        idx_s, path_s = spec.split('=', 1)
        idx = int(idx_s)
        need(0 <= idx < STAGE0_MAX_EXTRA, f'slot index {idx} out of range 0..{STAGE0_MAX_EXTRA - 1}')
        if path_s == '':
            extras.pop(idx, None)
        else:
            extras[idx] = extract_extra_payload(path_s)

    for idx in args.remove_slot or ():
        extras.pop(idx, None)

    kernel = compose_multi_kernel(android_kernel, stage0, meta_pos, uefi_shim, extras, board, len(base['ramdisk']))
    payload = write_android_v4(base['header'], kernel, base['ramdisk'])

    avb_meta = base['avb']
    if args.seal_from:
        src_avb = parse_avb_footer(Path(args.seal_from).read_bytes())
        if src_avb:
            merged = dict(avb_meta['props']) if avb_meta else {}
            for k in BOOT_VERSION_PROPS:
                if k in src_avb['props']:
                    merged[k] = src_avb['props'][k]
            avb_meta = dict(avb_meta or src_avb, props=merged)

    seal_boot(payload, board['boot_bytes'], avb_meta, args.avbtool, args.output)
    out_bytes = Path(args.output).stat().st_size
    print(f'Packed {args.output} ({out_bytes} B, payload {len(payload)} B / {board["boot_bytes"]} B):')
    print(f'  Android:      {"yes" if android_kernel else "no"}')
    print(f'  Primary UEFI: {len(uefi_shim)} B')
    for idx in sorted(extras):
        print(f'  Extra slot {idx} (target={16 + idx}): {len(extras[idx])} B')
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='cmd', required=True)

    ins = sub.add_parser('inspect', help='inspect a boot_a.img')
    ins.add_argument('image', type=Path)

    pk = sub.add_parser('pack', help='repack an existing hooked boot_a.img with multi-slot Stage 0 and extra payloads')
    pk.add_argument('--base-boot', type=Path, required=True, help='existing onepluspad-2pro-macos boot_a.img')
    pk.add_argument('--slot', action='append', metavar='N=PATH',
                    help='attach extra payload to slot N (0..3); e.g. --slot 0=/path/to/erhai-uefi.img')
    pk.add_argument('--remove-slot', action='append', type=int, help='remove an existing extra slot')
    pk.add_argument('--clear-slots', action='store_true', help='discard previously packed extra slots before applying --slot')
    pk.add_argument('--stage0', type=Path, default=DEFAULT_STAGE0)
    pk.add_argument('--board', type=Path, default=DEFAULT_BOARD)
    pk.add_argument('--gop', type=Path, default=DEFAULT_GOP)
    pk.add_argument('--avbtool', type=Path, default=DEFAULT_AVBTOOL)
    pk.add_argument('--seal-from', type=Path, help='optional boot_a.img to inherit AVB os_version/security_patch from')
    pk.add_argument('-o', '--output', type=Path, required=True)

    args = p.parse_args()
    try:
        return cmd_inspect(args) if args.cmd == 'inspect' else cmd_pack(args)
    except ValueError as err:
        print(f'error: {err}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
