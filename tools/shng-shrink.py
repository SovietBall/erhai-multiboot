#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Inspect and shrink a onepluspad-2pro-macos SHNGDATA system disk store in place,
after `diskutil apfs resizeContainer` has already shrunk the inner APFS
container inside macOS.

Updates:
  1. Inner virtual GPT (protective MBR, primary & backup GPT headers/entries)
  2. SHNGDATA presence bitmap & forward-compacted present pages (if bitmap block count shrinks)
  3. SHNGDATA Block 0 header (pages, seed identity SHA-256, present count, CRCs)
  4. macos_esp EFI/DARWIN/BOOT.BIN (and BOOT.PREV.BIN if matching), VERSION, scan/disk.json
  5. Outputs exact 8 MiB-aligned UFS partition end LBA & sgdisk shrink command.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import uuid
import zlib

PAGE = 4096
SECTOR = 512
UFS_SECTOR = 4096
MIB = 1 << 20
GIB = 1 << 30
UFS_ALIGN = 8 * MIB
PLAIN_HASH_LIMIT = 2 * GIB
SELF_CONTAINED = 1
SYSTEM = 4
APFS_GUID = uuid.UUID('7c3457ef-0000-11aa-aa11-00306543ecac')
APFS_ISC_GUID = uuid.UUID('69646961-6700-11aa-aa11-00306543ecac')
BUNDLE_HEADER_STRUCT = struct.Struct('<4I1024s')
DBRDISK_STRUCT = struct.Struct('<8sIIQQ')
NXSB_MAGIC = b'NXSB'
BATCH_PAGES = 1024  # 4 MiB copy chunks


def fail(msg):
    raise ValueError(msg)


def need(cond, msg):
    if not cond:
        fail(msg)


def crc32(data):
    return zlib.crc32(bytes(data)) & 0xFFFFFFFF


def fletcher64(data):
    lo = hi = 0
    for (word,) in struct.iter_unpack('<I', data):
        lo = (lo + word) % 0xFFFFFFFF
        hi = (hi + lo) % 0xFFFFFFFF
    c0 = 0xFFFFFFFF - ((lo + hi) % 0xFFFFFFFF)
    c1 = 0xFFFFFFFF - ((lo + c0) % 0xFFFFFFFF)
    return struct.pack('<II', c0, c1)


def bitmap_blocks(pages):
    return (pages + 8 * PAGE - 1) // (8 * PAGE)


def min_partition_bytes(pages):
    """Smallest UFS partition (8 MiB aligned) that fits a store of PAGES logical pages."""
    raw = (1 + bitmap_blocks(pages) + pages) * PAGE
    return (raw + UFS_ALIGN - 1) // UFS_ALIGN * UFS_ALIGN


def max_logical_bytes_for_partition(part_bytes):
    """Largest whole-MiB logical_bytes that fits cleanly inside a UFS partition of PART_BYTES."""
    avail_blocks = part_bytes // PAGE
    if avail_blocks <= 512:
        return 0
    pages = ((avail_blocks - 1 - bitmap_blocks(avail_blocks)) // 256) * 256
    while pages > 0 and (1 + bitmap_blocks(pages) + pages) > avail_blocks:
        pages -= 256
    return pages * PAGE


def empty_seed_hash(logical_bytes):
    """Matches image/packed_ramdisk.py logical_hash(logical_bytes, []) and NativeRamBlock SeedDisk.h."""
    if logical_bytes > PLAIN_HASH_LIMIT:
        return hashlib.sha256(b'SHNGSEED2' + struct.pack('<Q', logical_bytes)).digest()
    h = hashlib.sha256()
    zero = bytes(MIB)
    rem = logical_bytes
    while rem > 0:
        n = min(len(zero), rem)
        h.update(memoryview(zero)[:n])
        rem -= n
    return h.digest()


def encode_store_header(pages, generation, present, flags=SELF_CONTAINED | SYSTEM):
    block = bytearray(PAGE)
    struct.pack_into('<8sIIQ32sI', block, 0, b'SHNGDATA', 1, 64, pages, empty_seed_hash(pages * PAGE), generation)
    struct.pack_into('<I', block, 60, crc32(block[:60]))
    struct.pack_into('<8sIIQ', block, 64, b'SHNGEXT1', flags, 0, present)
    struct.pack_into('<I', block, 124, crc32(block[:60] + block[64:124]))
    return bytes(block)


def parse_store_header(block):
    need(len(block) == PAGE, 'header block must be 4096 bytes')
    magic, version, hdr_bytes, pages, seed_digest, generation, hdr_crc = struct.unpack_from('<8sIIQ32sII', block, 0)
    need(magic == b'SHNGDATA' and version == 1 and hdr_bytes == 64, 'not a valid SHNGDATA v1 store')
    need(hdr_crc == crc32(block[:60]), 'SHNGDATA header CRC mismatch')
    ext_magic, flags, _, present = struct.unpack_from('<8sIIQ', block, 64)
    ext_crc, = struct.unpack_from('<I', block, 124)
    need(ext_magic == b'SHNGEXT1' and ext_crc == crc32(block[:60] + block[64:124]), 'missing or corrupt SHNGEXT1 extension')
    need((flags & (SELF_CONTAINED | SYSTEM)) == (SELF_CONTAINED | SYSTEM), f'store flags {flags:#x} is not a self-contained system disk')
    need(seed_digest == empty_seed_hash(pages * PAGE), 'store header seed digest does not match empty seed of its size')
    return dict(pages=pages, logical_bytes=pages * PAGE, generation=generation, flags=flags, present=present)


def bit_get(bitmap, page):
    return (bitmap[page >> 3] >> (page & 7)) & 1


def bit_set(bitmap, page):
    bitmap[page >> 3] |= 1 << (page & 7)


def bit_clear(bitmap, page):
    bitmap[page >> 3] &= ~(1 << (page & 7))


class StoreView:
    """Read/write logical 4 KiB pages through an open SHNGDATA store file descriptor."""

    def __init__(self, fd, info, bitmap):
        self.fd = fd
        self.pages = info['pages']
        self.bblocks = bitmap_blocks(self.pages)
        self.bitmap = bitmap

    def phys_block(self, page):
        return 1 + self.bblocks + page

    def read_page(self, page):
        need(0 <= page < self.pages, f'logical page {page} out of range 0..{self.pages - 1}')
        if not bit_get(self.bitmap, page):
            return bytes(PAGE)
        data = os.pread(self.fd, PAGE, self.phys_block(page) * PAGE)
        need(len(data) == PAGE, f'short read at physical block {self.phys_block(page)}')
        return data

    def read_bytes(self, byte_off, length):
        out = bytearray()
        cur = byte_off
        end = byte_off + length
        while cur < end:
            page = cur // PAGE
            in_page = cur % PAGE
            take = min(PAGE - in_page, end - cur)
            out += self.read_page(page)[in_page:in_page + take]
            cur += take
        return bytes(out)


def parse_virtual_gpt(view):
    """Parse and verify the inner 512B-sector GPT of the logical system disk."""
    sectors = view.pages * PAGE // SECTOR
    hdr = view.read_bytes(SECTOR, SECTOR)
    sig, rev, hsize, hcrc, _, cur_lba, bak_lba, first_lba, last_lba, disk_guid, part_lba, num_parts, part_sz, entries_crc = \
        struct.unpack_from('<8sIIIIQQQQ16sQIII', hdr, 0)
    need(sig == b'EFI PART' and rev == 0x10000 and hsize == 92, 'invalid inner virtual GPT header')
    check_hdr = bytearray(hdr[:hsize])
    struct.pack_into('<I', check_hdr, 16, 0)
    need(crc32(check_hdr) == hcrc, 'inner virtual GPT header CRC mismatch')
    need(cur_lba == 1 and bak_lba == sectors - 1, f'inner GPT backup LBA {bak_lba} != {sectors - 1}')
    need(part_lba == 2 and part_sz == 128 and num_parts == 128, 'unexpected inner GPT table geometry')

    entries = view.read_bytes(2 * SECTOR, num_parts * part_sz)
    need(crc32(entries) == entries_crc, 'inner virtual GPT entries CRC mismatch')

    parts = []
    for idx in range(num_parts):
        raw = entries[idx * 128:(idx + 1) * 128]
        tbytes, ubytes, first, last, attrs, name_raw = struct.unpack('<16s16sQQQ72s', raw)
        if not any(tbytes):
            continue
        tguid = uuid.UUID(bytes_le=tbytes)
        uguid = uuid.UUID(bytes_le=ubytes)
        name = name_raw.decode('utf-16-le', errors='replace').split('\0', 1)[0]
        parts.append(dict(index=idx, type_guid=tguid, unique_guid=uguid, first_lba=first, last_lba=last,
                          attrs=attrs, name=name, start_bytes=first * SECTOR, end_bytes=(last + 1) * SECTOR))
    return dict(disk_guid=disk_guid, entries_raw=entries, parts=parts, sectors=sectors)


def inspect_apfs_container(view, container_offset_bytes):
    """Read block 0 and the latest valid NXSB checkpoint superblock of an APFS container."""
    need(container_offset_bytes % PAGE == 0, 'APFS container offset not 4 KiB aligned')
    base_page = container_offset_bytes // PAGE
    b0 = view.read_page(base_page)
    need(b0[32:36] == NXSB_MAGIC, 'APFS container block 0 missing NXSB magic')
    need(fletcher64(b0[8:]) == b0[:8], 'APFS container block 0 Fletcher-64 checksum mismatch')
    b0_blocks, = struct.unpack_from('<Q', b0, 40)
    desc_blocks, = struct.unpack_from('<I', b0, 104)
    desc_base, = struct.unpack_from('<q', b0, 112)
    need((desc_blocks & 0x80000000) == 0 and desc_base >= 0 and desc_blocks <= 4096,
         'unsupported non-contiguous APFS checkpoint descriptor area')

    latest = None
    for i in range(desc_blocks):
        blk = view.read_page(base_page + desc_base + i)
        if blk[32:36] == NXSB_MAGIC and fletcher64(blk[8:]) == blk[:8]:
            xid, = struct.unpack_from('<Q', blk, 16)
            if latest is None or xid > latest[0]:
                latest = (xid, desc_base + i, blk)
    need(latest is not None, 'no valid APFS checkpoint NXSB found')
    xid, sb_blk, sb = latest
    nx_block_size, = struct.unpack_from('<I', sb, 36)
    nx_block_count, = struct.unpack_from('<Q', sb, 40)
    need(nx_block_size == PAGE, f'unexpected APFS block size {nx_block_size}')
    return dict(xid=xid, sb_block=sb_blk, block0_count=b0_blocks, block_count=nx_block_count,
                bytes=nx_block_count * PAGE)


def build_new_virtual_gpt_pages(gpt_info, new_logical_bytes):
    """Build {logical_page: 4096-byte page} for protective MBR, primary GPT, and backup GPT at NEW_LOGICAL_BYTES."""
    sectors = new_logical_bytes // SECTOR
    entries = gpt_info['entries_raw']
    entries_crc = crc32(entries)

    def make_header(current, backup, table_lba):
        blk = bytearray(SECTOR)
        struct.pack_into('<8sIIIIQQQQ16sQIII', blk, 0, b'EFI PART', 0x10000, 92, 0, 0,
                         current, backup, 34, sectors - 34, gpt_info['disk_guid'], table_lba, 128, 128, entries_crc)
        struct.pack_into('<I', blk, 16, crc32(blk[:92]))
        return bytes(blk)

    mbr = bytearray(SECTOR)
    struct.pack_into('<8BII', mbr, 446, 0, 0, 2, 0, 0xEE, 0xFF, 0xFF, 0xFF, 1, min(sectors - 1, 0xFFFFFFFF))
    mbr[510:512] = b'\x55\xAA'

    chunks = [
        (0, bytes(mbr)),
        (SECTOR, make_header(1, sectors - 1, 2)),
        (2 * SECTOR, entries),
        ((sectors - 33) * SECTOR, entries),
        ((sectors - 1) * SECTOR, make_header(sectors - 1, 1, sectors - 33)),
    ]
    pages = {}
    for offset, data in chunks:
        for at in range(offset, offset + len(data), SECTOR):
            pg = at // PAGE
            buf = pages.setdefault(pg, bytearray(PAGE))
            buf[at % PAGE:at % PAGE + SECTOR] = data[at - offset:at - offset + SECTOR]
    return {pg: bytes(buf) for pg, buf in pages.items()}


def inspect_boot_bin(path):
    data = Path(path).read_bytes()
    need(len(data) >= BUNDLE_HEADER_STRUCT.size, f'{path}: too small for BOOT.BIN')
    klen, tlen, slen, trlen, _ = BUNDLE_HEADER_STRUCT.unpack_from(data, 0)
    need(BUNDLE_HEADER_STRUCT.size + klen + tlen + slen + trlen == len(data), f'{path}: length mismatch')
    seed_off = BUNDLE_HEADER_STRUCT.size + klen + tlen
    need(slen >= DBRDISK_STRUCT.size, f'{path}: seed field too small')
    magic, ver, page, logical, count = DBRDISK_STRUCT.unpack_from(data, seed_off)
    need(magic == b'DBRDISK1' and ver == 1 and page == PAGE and count == 0,
         f'{path}: first seed is not an empty DBRDISK1 seed (magic={magic!r}, count={count})')
    return dict(seed_offset=seed_off, logical_bytes=logical, total_bytes=len(data))


def patch_boot_bin(path, new_logical_bytes, expected_old_bytes=None):
    info = inspect_boot_bin(path)
    if expected_old_bytes is not None and info['logical_bytes'] != expected_old_bytes:
        return False
    buf = bytearray(Path(path).read_bytes())
    struct.pack_into('<Q', buf, info['seed_offset'] + 16, new_logical_bytes)
    p = Path(path).resolve()
    fd, tmp = tempfile.mkstemp(prefix='.bootbin.', dir=p.parent)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(buf)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    except Exception:
        Path(tmp).unlink(missing_ok=True)
        raise
    verify = inspect_boot_bin(p)
    need(verify['logical_bytes'] == new_logical_bytes, f'{path}: read-back verification failed')
    return True


def patch_esp_metadata(esp_dir, new_logical_bytes, new_container_bytes=None, old_logical_bytes=None):
    esp = Path(esp_dir)
    boot_bin = esp / 'EFI/DARWIN/BOOT.BIN'
    need(boot_bin.is_file(), f'missing {boot_bin}')
    patch_boot_bin(boot_bin, new_logical_bytes, expected_old_bytes=old_logical_bytes)
    print(f'Patched {boot_bin}: empty_seed logical_bytes -> {new_logical_bytes}')

    prev_bin = esp / 'EFI/DARWIN/BOOT.PREV.BIN'
    if prev_bin.is_file():
        if patch_boot_bin(prev_bin, new_logical_bytes, expected_old_bytes=old_logical_bytes):
            print(f'Patched {prev_bin}: empty_seed logical_bytes -> {new_logical_bytes}')

    ver_path = esp / 'EFI/DARWIN/VERSION'
    if ver_path.is_file():
        ver = json.loads(ver_path.read_text(encoding='utf-8'))
        ver['disk_bytes'] = new_logical_bytes
        tmp = ver_path.with_suffix('.tmp')
        tmp.write_text(json.dumps(ver, sort_keys=True) + '\n', encoding='utf-8')
        os.replace(tmp, ver_path)
        print(f'Updated {ver_path}: disk_bytes -> {new_logical_bytes}')

    disk_json = esp / 'EFI/DARWIN/scan/disk.json'
    if disk_json.is_file() and new_container_bytes is not None:
        dj = json.loads(disk_json.read_text(encoding='utf-8'))
        if 'main' in dj:
            dj['main']['size'] = new_container_bytes
            tmp = disk_json.with_suffix('.tmp')
            tmp.write_text(json.dumps(dj, indent=2) + '\n', encoding='utf-8')
            os.replace(tmp, disk_json)
            print(f'Updated {disk_json}: main.size -> {new_container_bytes}')


def open_and_inspect(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        dev_size = os.lseek(fd, 0, os.SEEK_END)
        header = os.pread(fd, PAGE, 0)
        info = parse_store_header(header)
        bb = bitmap_blocks(info['pages'])
        need((1 + bb + info['pages']) * PAGE <= dev_size, 'store extends past partition/file size')
        bitmap = bytearray(os.pread(fd, bb * PAGE, PAGE))
        # Verify tail bits past info['pages'] are clear.
        for bit_idx in range(info['pages'], bb * 8 * PAGE):
            need(bit_get(bitmap, bit_idx) == 0, f'dirty bitmap tail bit {bit_idx} >= pages')
        view = StoreView(fd, info, bitmap)
        gpt = parse_virtual_gpt(view)
        main_part = next((p for p in gpt['parts'] if p['type_guid'] == APFS_GUID), None)
        need(main_part is not None, 'no APFS main container partition found in inner virtual GPT')
        apfs = inspect_apfs_container(view, main_part['start_bytes'])
        return dict(dev_size=dev_size, store=info, bitmap_blocks=bb, gpt=gpt, main_part=main_part, apfs=apfs)
    finally:
        os.close(fd)


def cmd_inspect(args):
    res = open_and_inspect(args.target)
    st = res['store']
    mp = res['main_part']
    apfs = res['apfs']
    max_part_end = max(p['end_bytes'] for p in res['gpt']['parts'])
    min_logical = ((max_part_end + MIB + MIB - 1) // MIB) * MIB
    print(f'Target:         {args.target} (device/file size: {res["dev_size"]} B = {res["dev_size"] / GIB:.2f} GiB)')
    print(f'SHNGDATA store: {st["pages"]} pages ({st["logical_bytes"] / GIB:.2f} GiB), '
          f'bitmap={res["bitmap_blocks"]} blocks, gen={st["generation"]}, present={st["present"]} pages')
    print('Inner virtual GPT partitions:')
    for p in res['gpt']['parts']:
        print(f'  [{p["index"]}] {p["name"]!r:24} {p["start_bytes"] / MIB:8.2f} MiB .. {p["end_bytes"] / MIB:10.2f} MiB '
              f'({(p["end_bytes"] - p["start_bytes"]) / GIB:.2f} GiB) type={p["type_guid"]}')
    print(f'APFS main container: xid={apfs["xid"]}, nx_block_count={apfs["block_count"]} '
          f'({apfs["bytes"] / GIB:.2f} GiB), ends at {(mp["start_bytes"] + apfs["bytes"]) / MIB:.2f} MiB')
    print(f'Safe minimum logical size: {min_logical // MIB} MiB ({min_logical / GIB:.2f} GiB)')
    print(f'Reclaimable space at tail: {(st["logical_bytes"] - min_logical) / GIB:.2f} GiB')
    if args.esp:
        bb = inspect_boot_bin(args.esp / 'EFI/DARWIN/BOOT.BIN')
        match = 'OK' if bb['logical_bytes'] == st['logical_bytes'] else 'MISMATCH'
        print(f'ESP BOOT.BIN empty_seed:   {bb["logical_bytes"]} B ({bb["logical_bytes"] / GIB:.2f} GiB) [{match}]')
    return 0


def shrink_store(target, new_size_mib, esp=None, journal=None, execute=False, allow_small_test=False, progress_cb=None):
    def report(pct, msg):
        if progress_cb:
            progress_cb(pct, msg)

    report(2, '正在校验 SHNGDATA 与 APFS 容器…')
    res = open_and_inspect(target)
    st = res['store']
    mp = res['main_part']
    apfs = res['apfs']
    old_pages = st['pages']
    old_logical = st['logical_bytes']
    old_bb = res['bitmap_blocks']

    new_logical = new_size_mib * MIB
    min_floor = 64 * MIB if allow_small_test else 24 * GIB
    need(new_logical >= min_floor, f'--new-size-mib must be at least {min_floor // MIB} MiB')
    need(new_logical < old_logical, f'new size ({new_logical // MIB} MiB) must be smaller than current ({old_logical // MIB} MiB)')

    max_part_end = max(p['end_bytes'] for p in res['gpt']['parts'])
    apfs_end = mp['start_bytes'] + apfs['bytes']
    need(apfs_end <= mp['end_bytes'],
         f'APFS container ({apfs_end} B) extends past its inner GPT partition ({mp["end_bytes"]} B)!')
    need(max_part_end + MIB <= new_logical,
         f'inner GPT ends at {max_part_end / MIB:.2f} MiB; run `diskutil apfs resizeContainer` inside macOS first '
         f'(need at least {(max_part_end + MIB) // MIB} MiB)')
    need(apfs['block0_count'] == apfs['block_count'],
         f'APFS block 0 count ({apfs["block0_count"]}) != latest checkpoint count ({apfs["block_count"]}); '
         'shut down macOS cleanly before shrinking')

    new_pages = new_logical // PAGE
    new_bb = bitmap_blocks(new_pages)
    delta = old_bb - new_bb
    need(delta >= 0, 'internal error: new bitmap larger than old')
    new_part_bytes = min_partition_bytes(new_pages)

    plan = dict(
        old_pages=old_pages, new_pages=new_pages, old_bb=old_bb, new_bb=new_bb,
        old_logical=old_logical, new_logical=new_logical,
        old_part_bytes=res['dev_size'], new_part_bytes=new_part_bytes, delta=delta,
    )
    print(f'Plan for {target}:')
    print(f'  Logical disk:  {old_logical // MIB} MiB ({old_pages} pages) -> {new_logical // MIB} MiB ({new_pages} pages)')
    print(f'  Bitmap blocks: {old_bb} -> {new_bb} (shift left by {delta} blocks = {delta * PAGE // 1024} KiB)')
    print(f'  UFS partition: {res["dev_size"] // MIB} MiB -> {new_part_bytes // MIB} MiB '
          f'(frees {(res["dev_size"] - new_part_bytes) / GIB:.2f} GiB at tail)')
    if not execute:
        print('Dry run only (nothing written). Re-run with --execute to apply.')
        return plan

    fd = os.open(target, os.O_RDWR)
    try:
        old_header = os.pread(fd, PAGE, 0)
        old_bitmap = bytearray(os.pread(fd, old_bb * PAGE, PAGE))

        if journal:
            report(5, '正在备份 SHNGDATA 头部与位图…')
            jdir = Path(journal)
            jdir.mkdir(parents=True, exist_ok=True)
            (jdir / 'shng-backup-header.bin').write_bytes(old_header)
            (jdir / 'shng-backup-bitmap.bin').write_bytes(old_bitmap)
            (jdir / 'shng-plan.json').write_text(json.dumps(dict(op='shrink', **plan), indent=2) + '\n', encoding='utf-8')
            print(f'Saved pre-shrink header+bitmap backup to {jdir}')

        gpt_pages = build_new_virtual_gpt_pages(res['gpt'], new_logical)

        new_bitmap = bytearray(new_bb * PAGE)
        full_bytes = new_pages // 8
        new_bitmap[:full_bytes] = old_bitmap[:full_bytes]
        rem_bits = new_pages & 7
        if rem_bits:
            new_bitmap[full_bytes] = old_bitmap[full_bytes] & ((1 << rem_bits) - 1)
        for pg in gpt_pages:
            need(0 <= pg < new_pages, f'new GPT page {pg} out of range')
            bit_set(new_bitmap, pg)

        moved = 0
        if delta > 0:
            total_present = max(1, st['present'])
            last_pct = 5
            i = 0
            while i < new_pages:
                if not bit_get(old_bitmap, i) or i in gpt_pages:
                    i += 1
                    continue
                run_start = i
                while i < new_pages and (i - run_start) < BATCH_PAGES and bit_get(old_bitmap, i) and i not in gpt_pages:
                    i += 1
                count = i - run_start
                buf = os.pread(fd, count * PAGE, (1 + old_bb + run_start) * PAGE)
                need(len(buf) == count * PAGE, f'short read during compaction at page {run_start}')
                written = os.pwrite(fd, buf, (1 + new_bb + run_start) * PAGE)
                need(written == len(buf), f'short write during compaction at page {run_start}')
                moved += count
                pct = 6 + min(79, int(moved * 79 / total_present))
                if pct > last_pct:
                    last_pct = pct
                    report(pct, f'正在前向紧缩 SHNGDATA 数据页 ({moved * PAGE / GIB:.1f} GiB)…')

        report(87, '正在写入新虚拟 GPT 与位图…')
        for pg, data in sorted(gpt_pages.items()):
            written = os.pwrite(fd, data, (1 + new_bb + pg) * PAGE)
            need(written == PAGE, f'short write writing GPT page {pg}')
        os.fsync(fd)

        written = os.pwrite(fd, new_bitmap, PAGE)
        need(written == len(new_bitmap), 'short write writing new bitmap')
        os.fsync(fd)

        report(91, '正在更新 SHNGDATA 头部并落盘…')
        present_count = sum(b.bit_count() for b in new_bitmap)
        new_header = encode_store_header(new_pages, st['generation'] + 1, present_count, st['flags'])
        written = os.pwrite(fd, new_header, 0)
        need(written == PAGE, 'short write writing new SHNGDATA header')
        os.fsync(fd)
    finally:
        os.close(fd)

    report(94, '正在回读校验 SHNGDATA 与 APFS…')
    verified = open_and_inspect(target)
    need(verified['store']['pages'] == new_pages, 'post-shrink page count mismatch')
    need(verified['apfs']['block_count'] == apfs['block_count'], 'post-shrink APFS container check mismatch')
    print(f'SHNGDATA shrink complete and verified! (compacted {moved} pages, {present_count} present pages)')

    if esp:
        report(96, '正在同步修补 BOOT.BIN 与 VERSION…')
        patch_esp_metadata(esp, new_logical, new_container_bytes=mp['end_bytes'] - mp['start_bytes'],
                           old_logical_bytes=old_logical)

    print(f'You can now shrink the UFS `macos` partition to {new_part_bytes // UFS_SECTOR} 4K-sectors '
          f'({new_part_bytes // MIB} MiB) and create Linux/Windows partitions in the freed tail.')
    return plan


def grow_store(target, new_size_mib=None, esp=None, journal=None, execute=False, allow_small_test=False, progress_cb=None):
    """Expand an existing SHNGDATA store in place to fill an already-expanded UFS `macos` partition."""
    def report(pct, msg):
        if progress_cb:
            progress_cb(pct, msg)

    report(4, '正在校验扩展后的 macos 分区与 SHNGDATA…')
    res = open_and_inspect(target)
    st = res['store']
    mp = res['main_part']
    apfs = res['apfs']
    old_pages = st['pages']
    old_logical = st['logical_bytes']
    old_bb = res['bitmap_blocks']
    dev_size = res['dev_size']

    max_logical = max_logical_bytes_for_partition(dev_size)
    new_logical = max_logical if new_size_mib is None else (new_size_mib * MIB)
    need(new_logical > old_logical,
         f'target size ({new_logical // MIB} MiB) must be larger than current ({old_logical // MIB} MiB)')
    new_pages = new_logical // PAGE
    new_bb = bitmap_blocks(new_pages)
    need((1 + new_bb + new_pages) * PAGE <= dev_size,
         f'target logical size ({new_logical // MIB} MiB) exceeds current partition size ({dev_size // MIB} MiB); expand UFS partition first')
    need(apfs['block0_count'] == apfs['block_count'],
         f'APFS block 0 count ({apfs["block0_count"]}) != latest checkpoint count ({apfs["block_count"]}); '
         'shut down macOS cleanly before growing')

    max_part_end = max(p['end_bytes'] for p in res['gpt']['parts'])
    old_sectors = old_logical // SECTOR
    old_bak_start_pg = ((old_sectors - 33) * SECTOR) // PAGE
    need(old_bak_start_pg * PAGE >= max_part_end, 'old backup GPT overlaps inner partition')

    delta = new_bb - old_bb
    need(delta >= 0, 'internal error: grown bitmap smaller than old')

    plan = dict(
        old_pages=old_pages, new_pages=new_pages, old_bb=old_bb, new_bb=new_bb,
        old_logical=old_logical, new_logical=new_logical, dev_size=dev_size, delta=delta,
    )
    print(f'Grow plan for {target}:')
    print(f'  Logical disk:  {old_logical // MIB} MiB ({old_pages} pages) -> {new_logical // MIB} MiB ({new_pages} pages)')
    print(f'  Bitmap blocks: {old_bb} -> {new_bb} (shift right by {delta} blocks = {delta * PAGE // 1024} KiB)')
    if not execute:
        print('Dry run only (nothing written). Re-run with --execute to apply.')
        return plan

    fd = os.open(target, os.O_RDWR)
    try:
        old_header = os.pread(fd, PAGE, 0)
        old_bitmap = bytearray(os.pread(fd, old_bb * PAGE, PAGE))

        if journal:
            report(7, '正在备份 SHNGDATA 头部与位图…')
            jdir = Path(journal)
            jdir.mkdir(parents=True, exist_ok=True)
            (jdir / 'shng-backup-header.bin').write_bytes(old_header)
            (jdir / 'shng-backup-bitmap.bin').write_bytes(old_bitmap)
            (jdir / 'shng-plan.json').write_text(json.dumps(dict(op='grow', **plan), indent=2) + '\n', encoding='utf-8')
            print(f'Saved pre-grow header+bitmap backup to {jdir}')

        gpt_pages = build_new_virtual_gpt_pages(res['gpt'], new_logical)

        # New bitmap inherits old_bitmap[0..old_bak_start_pg), clears stale old backup GPT pages, sets new GPT pages.
        new_bitmap = bytearray(new_bb * PAGE)
        new_bitmap[:len(old_bitmap)] = old_bitmap
        for pg in range(old_bak_start_pg, old_pages):
            bit_clear(new_bitmap, pg)
        for pg in gpt_pages:
            need(0 <= pg < new_pages, f'new GPT page {pg} out of range')
            bit_set(new_bitmap, pg)

        # Step 1: Backward-sweep shift all present pages right by `delta` blocks (never clobbers unread lower pages!).
        moved = 0
        if delta > 0:
            total_present = max(1, st['present'])
            last_pct = 8
            i = old_bak_start_pg - 1
            while i >= 0:
                if not bit_get(old_bitmap, i) or i in gpt_pages:
                    i -= 1
                    continue
                run_end = i + 1
                while i >= 0 and (run_end - i) <= BATCH_PAGES and bit_get(old_bitmap, i) and i not in gpt_pages:
                    i -= 1
                run_start = i + 1
                count = run_end - run_start
                buf = os.pread(fd, count * PAGE, (1 + old_bb + run_start) * PAGE)
                need(len(buf) == count * PAGE, f'short read during expansion at page {run_start}')
                written = os.pwrite(fd, buf, (1 + new_bb + run_start) * PAGE)
                need(written == len(buf), f'short write during expansion at page {run_start}')
                moved += count
                pct = 8 + min(79, int(moved * 79 / total_present))
                if pct > last_pct:
                    last_pct = pct
                    report(pct, f'正在后向迁移 SHNGDATA 数据页 ({moved * PAGE / GIB:.1f} GiB)…')

        # Step 2: Write updated primary + new tail backup virtual GPT pages and sync.
        report(89, '正在写入新虚拟 GPT 与位图…')
        for pg, data in sorted(gpt_pages.items()):
            written = os.pwrite(fd, data, (1 + new_bb + pg) * PAGE)
            need(written == PAGE, f'short write writing GPT page {pg}')
        os.fsync(fd)

        # Step 3: Write expanded presence bitmap and sync.
        written = os.pwrite(fd, new_bitmap, PAGE)
        need(written == len(new_bitmap), 'short write writing grown bitmap')
        os.fsync(fd)

        # Step 4: Write new Block 0 header and sync.
        report(93, '正在更新 SHNGDATA 头部并落盘…')
        present_count = sum(b.bit_count() for b in new_bitmap)
        new_header = encode_store_header(new_pages, st['generation'] + 1, present_count, st['flags'])
        written = os.pwrite(fd, new_header, 0)
        need(written == PAGE, 'short write writing grown SHNGDATA header')
        os.fsync(fd)
    finally:
        os.close(fd)

    # Step 5: Read-back verification.
    report(96, '正在回读校验 SHNGDATA 与 APFS…')
    verified = open_and_inspect(target)
    need(verified['store']['pages'] == new_pages, 'post-grow page count mismatch')
    need(verified['apfs']['block_count'] == apfs['block_count'], 'post-grow APFS container check mismatch')
    print(f'SHNGDATA grow complete and verified! (shifted {moved} pages, {present_count} present pages)')

    if esp:
        report(98, '正在同步修补 BOOT.BIN 与 VERSION…')
        patch_esp_metadata(esp, new_logical, new_container_bytes=None, old_logical_bytes=old_logical)

    print('Boot macOS and run `sudo diskutil apfs resizeContainer disk2s2 0` to expand APFS into the new free space.')
    return plan


def cmd_shrink(args):
    shrink_store(
        args.target, args.new_size_mib,
        esp=args.esp, journal=args.journal,
        execute=args.execute, allow_small_test=args.allow_small_test,
    )
    return 0


def cmd_grow(args):
    grow_store(
        args.target, new_size_mib=args.new_size_mib,
        esp=args.esp, journal=args.journal,
        execute=args.execute, allow_small_test=args.allow_small_test,
    )
    return 0


def cmd_patch_esp(args):
    patch_esp_metadata(args.esp, args.logical_bytes, new_container_bytes=args.container_bytes)
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='cmd', required=True)

    ins = sub.add_parser('inspect', help='read-only inspect SHNGDATA store, virtual GPT, APFS container, and optional ESP')
    ins.add_argument('target', type=Path, help='macos partition block device or raw store image')
    ins.add_argument('--esp', type=Path, help='optional mounted macos_esp root directory')

    sh = sub.add_parser('shrink', help='shrink SHNGDATA store in place after macOS diskutil apfs resizeContainer')
    sh.add_argument('target', type=Path, help='macos partition block device or raw store image')
    sh.add_argument('--new-size-mib', type=int, required=True, help='target logical disk size in whole MiB')
    sh.add_argument('--esp', type=Path, help='mounted macos_esp root to patch BOOT.BIN / VERSION / disk.json')
    sh.add_argument('--journal', type=Path, help='directory to back up old header+bitmap before writing')
    sh.add_argument('--execute', action='store_true', help='actually perform writes (default is dry-run)')
    sh.add_argument('--allow-small-test', action='store_true', help=argparse.SUPPRESS)

    gr = sub.add_parser('grow', help='grow SHNGDATA store in place into an expanded UFS macos partition')
    gr.add_argument('target', type=Path, help='macos partition block device or raw store image')
    gr.add_argument('--new-size-mib', type=int, help='target logical disk size in whole MiB (default: fill partition)')
    gr.add_argument('--esp', type=Path, help='mounted macos_esp root to patch BOOT.BIN / VERSION')
    gr.add_argument('--journal', type=Path, help='directory to back up old header+bitmap before writing')
    gr.add_argument('--execute', action='store_true', help='actually perform writes (default is dry-run)')
    gr.add_argument('--allow-small-test', action='store_true', help=argparse.SUPPRESS)

    pe = sub.add_parser('patch-esp', help='patch BOOT.BIN / VERSION / disk.json on a mounted macos_esp')
    pe.add_argument('--esp', type=Path, required=True)
    pe.add_argument('--logical-bytes', type=int, required=True)
    pe.add_argument('--container-bytes', type=int)

    args = p.parse_args()
    try:
        return {'inspect': cmd_inspect, 'shrink': cmd_shrink, 'grow': cmd_grow, 'patch-esp': cmd_patch_esp}[args.cmd](args)
    except ValueError as err:
        print(f'error: {err}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
