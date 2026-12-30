#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""End-to-end host tests for boot-pack.py, menu-ctl.py, and shng-shrink.py."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import struct
import subprocess
import sys
import tempfile
import tomllib
import uuid
import zlib

ROOT = Path(__file__).resolve().parents[1]
MACOS_REPO = Path(os.environ.get('ERHAI_MACOS_REPO', ROOT.parent / 'onepluspad-2pro-macos'))
WOA_IMG = Path(os.environ.get('ERHAI_TEST_WOA_IMG', '')) if os.environ.get('ERHAI_TEST_WOA_IMG') else None
PAGE = 4096
MIB = 1 << 20


def make_fake_arm64_kernel(size=128 * 1024, marker=b'FAKE-ANDROID'):
    buf = bytearray(size)
    # code0 = nop, code1 = b +0x40
    struct.pack_into('<IIQQQ', buf, 0, 0xD503201F, 0x14000000 | ((0x40 - 4) >> 2), 0, size, 0x8)
    buf[56:60] = b'ARMd'
    buf[0x40:0x40 + len(marker)] = marker
    return bytes(buf)


def make_fake_upstream_hooked_boot(tmp):
    """Build a valid synthetic upstream STAGE0-META-V1 Android v4 boot_a.img."""
    hook = runpy.run_path(str(MACOS_REPO / 'tools/boot-hook.py'))
    board = hook['load_board_config'](MACOS_REPO / 'boards/erhai/board.toml', MACOS_REPO / 'boards/erhai/gop.toml')
    android_k = make_fake_arm64_kernel(128 * 1024, b'STOCK-ANDROID-V4')
    macos_uefi = make_fake_arm64_kernel(256 * 1024, b'UPSTREAM-MACOS-UEFI')

    # Synthetic minimal upstream Stage 0 template (only used for unhooking/repacking test).
    stage0 = bytearray(16384)
    stage0[0x100:0x110] = hook['STAGE0_META_MAGIC']
    meta_pos = 0x100
    kernel = hook['compose_with_android'](android_k, bytes(stage0), meta_pos, macos_uefi, board, 0)
    hdr = bytearray(hook['V4_HEADER_BYTES'])
    struct.pack_into('<8s4I', hdr, 0, b'ANDROID!', len(kernel), 0, hook['OS_VERSION'], hook['V4_HEADER_BYTES'])
    struct.pack_into('<I', hdr, 40, 4)
    payload = hook['write_android_v4'](hdr, kernel, b'')
    out = tmp / 'upstream-boot_a.img'
    avb = dict(rollback_index=0, rollback_index_location=0, flags=0,
               props={'com.android.build.boot.os_version': '16', 'com.android.build.boot.security_patch': '2026-07-05'})
    hook['seal_boot_image'](payload, board['boot_bytes'], avb, MACOS_REPO / 'tools/build-support/avbtool.py', out)
    return out, android_k, macos_uefi


def test_boot_pack(tmp):
    print('=== Testing boot-pack.py ===')
    base_boot, orig_android, orig_uefi = make_fake_upstream_hooked_boot(tmp)
    extra1 = tmp / 'extra-slot1.img'
    extra1_blob = make_fake_arm64_kernel(64 * 1024, b'CUSTOM-EXTRA-SLOT-1')
    extra1.write_bytes(extra1_blob)

    slot0_arg = WOA_IMG if (WOA_IMG and WOA_IMG.is_file()) else extra1
    out1 = tmp / 'boot_a_multi.img'
    subprocess.run([
        sys.executable, str(ROOT / 'tools/boot-pack.py'), 'pack',
        '--base-boot', str(base_boot),
        '--slot', f'0={slot0_arg}',
        '-o', str(out1),
    ], check=True)
    assert out1.stat().st_size == 96 * MIB

    # Inspect output
    ins = subprocess.run([sys.executable, str(ROOT / 'tools/boot-pack.py'), 'inspect', str(out1)],
                         check=True, capture_output=True, text=True)
    print(ins.stdout.strip())
    assert 'Stage 0: multi' in ins.stdout
    assert 'Extra slot 0 (target=16)' in ins.stdout

    # Idempotent repack: add slot 1 while preserving slot 0, Android, macOS UEFI, and AVB props
    out2 = tmp / 'boot_a_multi2.img'
    subprocess.run([
        sys.executable, str(ROOT / 'tools/boot-pack.py'), 'pack',
        '--base-boot', str(out1),
        '--slot', f'1={extra1}',
        '-o', str(out2),
    ], check=True)

    bp = runpy.run_path(str(ROOT / 'tools/boot-pack.py'))
    parsed = bp['parse_boot_image'](out2.read_bytes())
    assert parsed['avb']['props']['com.android.build.boot.os_version'] == '16'
    assert parsed['avb']['props']['com.android.build.boot.security_patch'] == '2026-07-05'
    assert parsed['hooked']['android_kernel'] == orig_android
    assert parsed['hooked']['uefi_shim'] == orig_uefi
    assert parsed['hooked']['extras'][1]['data'] == extra1_blob
    if WOA_IMG and WOA_IMG.is_file():
        assert len(parsed['hooked']['extras'][0]['data']) == 0x300080
        assert parsed['hooked']['extras'][0]['data'][56:60] == b'ARMd'
    print('boot-pack.py: PASS')


def test_menu_ctl(tmp):
    print('=== Testing menu-ctl.py ===')
    esp = tmp / 'esp'
    cfg = esp / 'EFI/UniXNU/unixnu.toml'
    cfg.parent.mkdir(parents=True)
    menu_mod = runpy.run_path(str(MACOS_REPO / 'boot/menu/config.py'))
    cfg.write_text(menu_mod['generate_unixnu_toml'](('macos', 'android')), encoding='utf-8')

    subprocess.run([
        sys.executable, str(ROOT / 'tools/menu-ctl.py'), '--esp', str(esp),
        'add-slot', '--id', 'windows', '--title', 'Windows 11', '--slot', '0',
    ], check=True)
    assert (esp / 'EFI/MultiBoot/slotboot.efi').is_file()

    subprocess.run([
        sys.executable, str(ROOT / 'tools/menu-ctl.py'), '--esp', str(esp),
        'add-efi', '--id', 'shell', '--title', 'UEFI Shell', '--path', '/EFI/Tools/Shell.efi',
    ], check=True)

    doc = tomllib.loads(cfg.read_text(encoding='utf-8'))
    by_id = {e['id']: e for e in doc['entry']}
    assert by_id['windows']['type'] == 'efi'
    assert by_id['windows']['args'] == 'slot=0'
    assert by_id['shell']['path'] == '/EFI/Tools/Shell.efi'

    subprocess.run([sys.executable, str(ROOT / 'tools/menu-ctl.py'), '--esp', str(esp), 'set-default', '--id', 'windows'], check=True)
    assert tomllib.loads(cfg.read_text())['boot']['default'] == 'windows'

    subprocess.run([sys.executable, str(ROOT / 'tools/menu-ctl.py'), '--esp', str(esp), 'remove', '--id', 'windows'], check=True)
    doc2 = tomllib.loads(cfg.read_text())
    assert 'windows' not in {e['id'] for e in doc2['entry']}
    assert doc2['boot']['default'] == 'macos'
    print('menu-ctl.py: PASS')


def make_synthetic_shng_store(tmp, old_mib=200, container_mib=100):
    """Create a valid SHNGDATA store (crossing bitmap block boundary: 200 MiB = 2 bitmap blocks, 120 MiB = 1 bitmap block)."""
    sh = runpy.run_path(str(ROOT / 'tools/shng-shrink.py'))
    old_logical = old_mib * MIB
    old_pages = old_logical // PAGE
    old_bb = sh['bitmap_blocks'](old_pages)
    assert old_bb == 2  # 200 MiB = 51200 pages > 32768

    isc_off, isc_sz = 1 * MIB, 16 * MIB
    main_off, main_sz = 17 * MIB, container_mib * MIB

    # Build inner virtual GPT with Container already shrunk to container_mib (simulating diskutil apfs resizeContainer)
    sectors = old_logical // 512
    entries = bytearray(128 * 128)
    for idx, (guid, name, off, sz) in enumerate([
        (sh['APFS_ISC_GUID'], 'iBootSystemContainer', isc_off, isc_sz),
        (sh['APFS_GUID'], 'Container', main_off, main_sz),
    ]):
        struct.pack_into('<16s16sQQQ72s', entries, 128 * idx,
                         guid.bytes_le, uuid.uuid5(uuid.NAMESPACE_DNS, name).bytes_le,
                         off // 512, (off + sz) // 512 - 1, 0, name.encode('utf-16-le').ljust(72, b'\0'))
    gpt_info = dict(disk_guid=uuid.uuid5(uuid.NAMESPACE_DNS, 'erhai-test-disk').bytes_le, entries_raw=bytes(entries))
    gpt_pages = sh['build_new_virtual_gpt_pages'](gpt_info, old_logical)

    # Build a valid Fletcher-64 APFS NXSB block at main_off (block 0 and checkpoint desc_base=1, desc_blocks=2)
    nxsb = bytearray(PAGE)
    struct.pack_into('<Q', nxsb, 16, 42)          # xid
    struct.pack_into('<I', nxsb, 24, 0x80000001)  # NXSB type
    nxsb[32:36] = b'NXSB'
    struct.pack_into('<I', nxsb, 36, PAGE)
    struct.pack_into('<Q', nxsb, 40, main_sz // PAGE)
    struct.pack_into('<I', nxsb, 104, 2)          # desc_blocks
    struct.pack_into('<q', nxsb, 112, 1)          # desc_base
    nxsb[:8] = sh['fletcher64'](nxsb[8:])

    # Synthetic data pages inside the APFS container to prove compaction preserves every byte
    sentinel_pages = {}
    for p in (main_off // PAGE, main_off // PAGE + 1, main_off // PAGE + 50, (main_off + main_sz) // PAGE - 1):
        if p in (main_off // PAGE, main_off // PAGE + 1):
            sentinel_pages[p] = bytes(nxsb)
        else:
            sentinel_pages[p] = hashlib.sha256(f'page-{p}'.encode()).digest() * (PAGE // 32)

    store_path = tmp / 'macos-store.img'
    total_blocks = 1 + old_bb + old_pages
    with open(store_path, 'wb') as f:
        f.truncate(total_blocks * PAGE)
        bitmap = bytearray(old_bb * PAGE)
        for pg, data in {**gpt_pages, **sentinel_pages}.items():
            sh['bit_set'](bitmap, pg)
            os.pwrite(f.fileno(), data, (1 + old_bb + pg) * PAGE)
        os.pwrite(f.fileno(), bitmap, PAGE)
        present = sum(b.bit_count() for b in bitmap)
        os.pwrite(f.fileno(), sh['encode_store_header'](old_pages, 1, present), 0)

    # Create synthetic ESP with BOOT.BIN, VERSION, scan/disk.json
    esp = tmp / 'esp-shrink'
    (esp / 'EFI/DARWIN/scan').mkdir(parents=True)
    seed = struct.pack('<8sIIQQ', b'DBRDISK1', 1, PAGE, old_logical, 0)
    proj = b'DUMMY-PROJECT-IMAGE'
    bundle = struct.pack('<4I1024s', 8, 8, len(seed) + len(proj), 4, b'bootargs') + b'K' * 8 + b'T' * 8 + seed + proj + b'C' * 4
    (esp / 'EFI/DARWIN/BOOT.BIN').write_bytes(bundle)
    (esp / 'EFI/DARWIN/BOOT.PREV.BIN').write_bytes(bundle)
    (esp / 'EFI/DARWIN/VERSION').write_text(json.dumps({'disk_bytes': old_logical, 'version': '1.0.1'}) + '\n')
    (esp / 'EFI/DARWIN/scan/disk.json').write_text(json.dumps({'main': {'offset': main_off, 'size': old_logical - main_off - MIB}}) + '\n')
    return store_path, esp, sentinel_pages, sh


def test_shng_shrink(tmp):
    print('=== Testing shng-shrink.py ===')
    store_path, esp, sentinels, sh = make_synthetic_shng_store(tmp, old_mib=200, container_mib=100)

    # 1. Refusal test: trying to shrink smaller than container end (117 MiB + 1 MiB = 118 MiB) must fail!
    bad = subprocess.run([
        sys.executable, str(ROOT / 'tools/shng-shrink.py'), 'shrink', str(store_path),
        '--new-size-mib', '110', '--allow-small-test', '--execute',
    ], capture_output=True, text=True)
    assert bad.returncode != 0, 'shrink past APFS container end should have failed!'

    # 2. Valid shrink from 200 MiB (2 bitmap blocks) -> 120 MiB (1 bitmap block, delta = 1)
    journal = tmp / 'journal'
    subprocess.run([
        sys.executable, str(ROOT / 'tools/shng-shrink.py'), 'shrink', str(store_path),
        '--new-size-mib', '120', '--esp', str(esp), '--journal', str(journal),
        '--allow-small-test', '--execute',
    ], check=True)
    assert (journal / 'shng-backup-header.bin').is_file()
    assert (journal / 'shng-backup-bitmap.bin').is_file()

    # 3. Verify every sentinel page bit-for-bit via StoreView
    new_logical = 120 * MIB
    new_pages = new_logical // PAGE
    fd = os.open(store_path, os.O_RDONLY)
    try:
        info = sh['parse_store_header'](os.pread(fd, PAGE, 0))
        assert info['pages'] == new_pages
        assert info['generation'] == 2
        bm = bytearray(os.pread(fd, sh['bitmap_blocks'](new_pages) * PAGE, PAGE))
        view = sh['StoreView'](fd, info, bm)
        for pg, expected in sentinels.items():
            assert view.read_page(pg) == expected, f'sentinel page {pg} corrupted after compaction!'
    finally:
        os.close(fd)

    # 4. Verify ESP files updated
    assert sh['inspect_boot_bin'](esp / 'EFI/DARWIN/BOOT.BIN')['logical_bytes'] == new_logical
    assert sh['inspect_boot_bin'](esp / 'EFI/DARWIN/BOOT.PREV.BIN')['logical_bytes'] == new_logical
    assert json.loads((esp / 'EFI/DARWIN/VERSION').read_text())['disk_bytes'] == new_logical
    assert json.loads((esp / 'EFI/DARWIN/scan/disk.json').read_text())['main']['size'] == 100 * MIB

    # 5. Verify with real macOS C++ driver PersistOverlay.h!
    verifier = tmp / 'verify_persist_overlay'
    ramblock_inc = MACOS_REPO / 'drivers/common/ramblock'
    subprocess.run(['g++', '-std=c++17', '-O2', f'-I{ramblock_inc}', str(ROOT / 'tests/verify_persist_overlay.cpp'), '-o', str(verifier)], check=True)
    seed_hex = sh['empty_seed_hash'](new_logical).hex()
    subprocess.run([str(verifier), str(store_path), str(new_pages), seed_hex], check=True)

    # 6. Verify >2 GiB seed hash matches image/packed_ramdisk.py exactly
    pr = runpy.run_path(str(MACOS_REPO / 'image/packed_ramdisk.py'))
    for sz in (120 * MIB, 64 * (1 << 30), 256 * (1 << 30)):
        assert sh['empty_seed_hash'](sz).hex() == pr['logical_hash'](sz, []), f'seed hash mismatch at {sz}'

    # 7. Now expand the store image to 320 MiB and run `grow` (1 bitmap block -> 3 bitmap blocks!)
    grow_part_bytes = 320 * MIB
    with store_path.open('r+b') as f:
        f.truncate(grow_part_bytes)
    grow_logical = 300 * MIB
    grow_pages = grow_logical // PAGE
    subprocess.run([
        sys.executable, str(ROOT / 'tools/shng-shrink.py'), 'grow', str(store_path),
        '--new-size-mib', '300',
        '--esp', str(esp),
        '--journal', str(tmp / 'journal-grow'),
        '--execute',
        '--allow-small-test',
    ], check=True)

    # Verify all sentinel pages survived backward-sweep shift (delta = +2 bitmap blocks)
    fd = os.open(store_path, os.O_RDONLY)
    try:
        info = sh['parse_store_header'](os.pread(fd, PAGE, 0))
        assert info['pages'] == grow_pages
        assert info['generation'] == 3
        bm = bytearray(os.pread(fd, sh['bitmap_blocks'](grow_pages) * PAGE, PAGE))
        view = sh['StoreView'](fd, info, bm)
        for pg, expected in sentinels.items():
            assert view.read_page(pg) == expected, f'sentinel page {pg} corrupted after grow!'
        # Verify stale old backup GPT pages at end of 120 MiB were cleanly cleared
        assert not sh['bit_get'](bm, new_pages - 1), 'stale old backup GPT bit not cleared!'
    finally:
        os.close(fd)

    assert sh['inspect_boot_bin'](esp / 'EFI/DARWIN/BOOT.BIN')['logical_bytes'] == grow_logical
    assert json.loads((esp / 'EFI/DARWIN/VERSION').read_text())['disk_bytes'] == grow_logical

    # Verify grown store opens RESUMED with real macOS C++ driver PersistOverlay.h!
    grow_seed_hex = sh['empty_seed_hash'](grow_logical).hex()
    subprocess.run([str(verifier), str(store_path), str(grow_pages), grow_seed_hex], check=True)
    print('shng-shrink.py shrink + grow + PersistOverlay.h C++ verification: PASS')


def main():
    with tempfile.TemporaryDirectory(prefix='erhai-multiboot-test-') as d:
        tmp = Path(d)
        test_boot_pack(tmp)
        test_menu_ctl(tmp)
        test_shng_shrink(tmp)
    print('ALL PYTHON + C++ INTEGRATION TESTS PASSED!')


if __name__ == '__main__':
    main()
