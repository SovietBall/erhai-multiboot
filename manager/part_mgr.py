#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Partition & SHNGDATA storage management backend for Erhai MultiBoot Manager.

Safety invariants (enforced unconditionally):
  1. Every partition up to and including `macos_nvram` (i.e. all partitions with
     number < macos.number or first_lba <= macos.first_lba) is strictly READ-ONLY.
  2. `macos` (SHNGDATA) may only be shrunk when inner APFS reclaimable space >= 1 GiB
     (shrinking SHNGDATA first, then shrinking the UFS partition end LBA), or grown
     into contiguous free space >= 1 GiB immediately after `macos` (expanding the UFS
     partition end LBA first, then growing SHNGDATA).
  3. Only partitions strictly after `macos` (first_lba > macos.last_lba and
     number > macos.number) may be created, formatted, or deleted.
  4. Every GPT write backs up the current GPT to macos_esp/EFI/MultiBoot/backups/ first,
     unmounts macos_esp before modifying GPT, verifies with `sgdisk --verify`, rereads
     the partition table, refreshes /dev/disk/by-partlabel/*, and remounts macos_esp.
"""
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import time

MIB = 1 << 20
GIB = 1 << 30
ALIGN_BYTES = 8 * MIB
MIN_FREE_GAP_BYTES = 64 * MIB
MIN_RESIZE_DELTA_BYTES = 1 * GIB

APFS_TYPE_GUID = '7C3457EF-0000-11AA-AA11-00306543ECAC'
EFI_TYPE_GUID = 'C12A7328-F81F-11D2-BA4B-00A0C93EC93B'
LINUX_TYPE_GUID = '0FC63DAF-8483-4772-8E79-3D69D8477DE4'
MS_BASIC_GUID = 'EBD0A0A2-B9E5-4433-87C0-68B6B72699C7'

FS_PRESETS = {
    'fat32_esp': {'sgdisk_code': 'EF00', 'guid': EFI_TYPE_GUID, 'label': 'FAT32 (EFI 系统分区)'},
    'fat32':     {'sgdisk_code': '0700', 'guid': MS_BASIC_GUID, 'label': 'FAT32 (通用数据)'},
    'ext4':      {'sgdisk_code': '8300', 'guid': LINUX_TYPE_GUID, 'label': 'EXT4 (Linux)'},
    'raw_ntfs':  {'sgdisk_code': '0700', 'guid': MS_BASIC_GUID, 'label': 'NTFS (Windows / 8GB+ 大文件)'},
    'ntfs':      {'sgdisk_code': '0700', 'guid': MS_BASIC_GUID, 'label': 'NTFS (Windows / 8GB+ 大文件)'},
}


def fmt_cap(nbytes):
    if nbytes >= GIB:
        return f'{nbytes / GIB:.1f} GiB'
    return f'{nbytes / MIB:.0f} MiB'


def sanitize_part_name(name):
    cleaned = re.sub(r'[^A-Za-z0-9._-]+', '', (name or '').strip())
    if not cleaned:
        raise ValueError('分区名称不能为空（仅支持英文、数字、下划线与连字符）')
    if cleaned.lower() in ('super', 'userdata', 'persist', 'macos_esp', 'macos_nvram', 'macos'):
        raise ValueError(f'分区名 {cleaned!r} 为系统保留名称，请换一个')
    return cleaned[:24]


def parse_sgdisk_print(text):
    """Parse `sgdisk --print <disk>` output into disk geometry + list of partitions."""
    sector_size = 4096
    m = re.search(r'Sector size \(logical(?:/physical)?\):\s*(\d+)', text)
    if m:
        sector_size = int(m[1])
    total_sectors = 0
    m = re.search(r'Disk\s+\S+:\s+(\d+)\s+sectors', text)
    if m:
        total_sectors = int(m[1])
    first_usable = 6
    last_usable = max(6, total_sectors - 6)
    m = re.search(r'First usable sector is\s+(\d+),\s+last usable sector is\s+(\d+)', text)
    if m:
        first_usable, last_usable = int(m[1]), int(m[2])
    disk_guid = ''
    m = re.search(r'Disk identifier \(GUID\):\s*([0-9A-Fa-f-]+)', text)
    if m:
        disk_guid = m[1].upper()

    parts = []
    in_table = False
    for line in text.splitlines():
        if re.match(r'^\s*Number\s+Start\s+', line):
            in_table = True
            continue
        if not in_table:
            continue
        m = re.match(r'^\s*(\d+)\s+(\d+)\s+(\d+)\s+\S+\s+\S+\s+([0-9A-Fa-f]{4})\s*(.*)$', line)
        if not m:
            continue
        num = int(m[1])
        first = int(m[2])
        last = int(m[3])
        code = m[4].upper()
        name = m[5].strip()
        parts.append({
            'number': num,
            'first_lba': first,
            'last_lba': last,
            'sectors': last - first + 1,
            'size_bytes': (last - first + 1) * sector_size,
            'code': code,
            'name': name,
            'type_guid': '',
            'unique_guid': '',
            'fs': '',
        })
    parts.sort(key=lambda p: p['first_lba'])
    return {
        'sector_size': sector_size,
        'total_sectors': total_sectors,
        'disk_bytes': total_sectors * sector_size,
        'first_usable': first_usable,
        'last_usable': last_usable,
        'disk_guid': disk_guid,
        'parts': parts,
    }


def parse_sgdisk_info(text):
    tguid = ''
    uguid = ''
    m = re.search(r'Partition GUID code:\s*([0-9A-Fa-f-]+)', text)
    if m:
        tguid = m[1].upper()
    m = re.search(r'Partition unique GUID:\s*([0-9A-Fa-f-]+)', text)
    if m:
        uguid = m[1].upper()
    return tguid, uguid


def refresh_partlabels():
    root = Path('/dev/disk/by-partlabel')
    if not root.is_dir():
        return
    for p in list(root.iterdir()):
        try:
            p.unlink()
        except OSError:
            pass
    for uev in Path('/sys/class/block').glob('*/uevent'):
        try:
            txt = uev.read_text(errors='replace')
        except OSError:
            continue
        name = dev = ''
        for ln in txt.splitlines():
            if ln.startswith('PARTNAME='):
                name = ln.split('=', 1)[1].strip()
            elif ln.startswith('DEVNAME='):
                dev = ln.split('=', 1)[1].strip()
        if name and dev:
            try:
                (root / name).symlink_to(f'/dev/{dev}')
            except OSError:
                pass


class DeviceDiskOps:
    """Live tablet UFS partition operations backed by sgdisk, blkid, and mkfs."""

    def __init__(self, env, disk='/dev/disk/internal'):
        self.env = env
        self.disk = disk

    def read_table(self):
        out = subprocess.check_output(['sgdisk', '--print', self.disk], text=True)
        tbl = parse_sgdisk_print(out)
        # Populate GUIDs and filesystem types for macos + tail partitions only (fast!)
        macos_idx = next((i for i, p in enumerate(tbl['parts']) if p['name'] == 'macos'), None)
        for i, p in enumerate(tbl['parts']):
            if macos_idx is not None and i >= macos_idx:
                info = subprocess.check_output(['sgdisk', f'--info={p["number"]}', self.disk], text=True)
                p['type_guid'], p['unique_guid'] = parse_sgdisk_info(info)
                if i > macos_idx:
                    p['fs'] = self._probe_fs(f'{self.disk}{p["number"]}')
            elif p['name'] == 'macos_esp':
                p['fs'] = 'FAT32'
            elif p['name'] == 'userdata':
                p['fs'] = 'Android'
        return tbl

    def _probe_fs(self, dev):
        if not Path(dev).exists():
            return '未格式化'
        r = subprocess.run(['blkid', '-o', 'value', '-s', 'TYPE', dev], capture_output=True, text=True)
        t = (r.stdout or '').strip().lower()
        if t == 'vfat':
            return 'FAT32'
        if t == 'ntfs':
            return 'NTFS'
        if t == 'ext4':
            return 'EXT4'
        if t == 'exfat':
            return 'exFAT'
        return t.upper() if t else '未格式化'

    def macos_dev_path(self, macos_part):
        return f'{self.disk}{macos_part["number"]}'

    def part_dev_path(self, number):
        return f'{self.disk}{number}'

    def _backup_gpt(self):
        bdir = self.env.esp_root / 'EFI/MultiBoot/backups'
        bdir.mkdir(parents=True, exist_ok=True)
        orig = bdir / 'gpt-orig.bin'
        if not orig.is_file():
            subprocess.run(['sgdisk', f'--backup={orig}', self.disk], check=True)
        last = bdir / 'gpt-last.bin'
        subprocess.run(['sgdisk', f'--backup={last}', self.disk], check=True)
        subprocess.run(['sync'], check=False)

    def run_gpt_transaction(self, sgdisk_args):
        """Unmount ESP -> setrw -> sgdisk -> verify -> rereadpt -> refresh symlinks -> remount ESP."""
        self._backup_gpt()
        self.env.umount_esp()
        try:
            subprocess.run(['blockdev', '--setrw', self.disk], check=True)
            res = subprocess.run(['sgdisk', '--set-alignment=1', *sgdisk_args, self.disk], capture_output=True, text=True)
            if res.returncode != 0:
                raise RuntimeError((res.stderr or res.stdout).strip() or 'sgdisk failed')
            ver = subprocess.run(['sgdisk', '--verify', self.disk], capture_output=True, text=True)
            if 'No problems found' not in (ver.stdout + ver.stderr):
                raise RuntimeError(f'GPT verify failed: {(ver.stdout + ver.stderr).strip()}')
            subprocess.run(['blockdev', '--rereadpt', self.disk], check=False)
            time.sleep(0.5)
            refresh_partlabels()
        finally:
            self.env.mount_esp(write=True)

    def ensure_rw(self, dev):
        subprocess.run(['blockdev', '--setrw', self.disk], check=True)
        subprocess.run(['blockdev', '--setrw', str(dev)], check=False)

    def format_partition(self, number, fs_kind, label=''):
        dev = f'{self.disk}{number}'
        if not Path(dev).exists():
            raise RuntimeError(f'找不到分区设备节点 {dev}')
        subprocess.run(['blockdev', '--setrw', self.disk], check=True)
        subprocess.run(['wipefs', '-a', dev], check=False)
        if fs_kind in ('fat32_esp', 'fat32'):
            cmd = ['mkfs.fat', '-F', '32', '-S', '4096']
            if label:
                cmd += ['-n', re.sub(r'[^A-Za-z0-9_-]', '', label)[:11].upper()]
            cmd.append(dev)
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode != 0:
                raise RuntimeError((r.stderr or r.stdout).strip() or 'mkfs.fat failed')
        elif fs_kind == 'ext4':
            cmd = ['mkfs.ext4', '-F', '-b', '4096']
            if label:
                cmd += ['-L', re.sub(r'[^A-Za-z0-9._-]', '', label)[:16]]
            cmd.append(dev)
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode != 0:
                raise RuntimeError((r.stderr or r.stdout).strip() or 'mkfs.ext4 failed')
        elif fs_kind in ('raw_ntfs', 'ntfs'):
            mkntfs = shutil.which('mkntfs') or ('/bin/mkntfs' if Path('/bin/mkntfs').is_file() else None)
            if not mkntfs:
                raise RuntimeError('当前环境缺少 mkntfs 工具')
            cmd = [mkntfs, '-F', '-Q', '-s', '4096', '-c', '4096']
            if label:
                cmd += ['-L', re.sub(r'[^A-Za-z0-9._-]', '', label)[:32]]
            cmd.append(dev)
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode != 0:
                raise RuntimeError((r.stderr or r.stdout).strip() or 'mkntfs failed')
        else:
            raise ValueError(f'不支持的文件系统类型：{fs_kind}')
        subprocess.run(['sync'], check=False)


class MockDiskOps:
    """In-memory / local-file partition table simulator for host unit tests."""

    def __init__(self, root_dir, macos_img_path=None):
        self.root = Path(root_dir)
        self.macos_img = Path(macos_img_path) if macos_img_path else None
        self.sector_size = 4096
        self.total_sectors = (474 * GIB) // 4096
        self.first_usable = 6
        self.last_usable = self.total_sectors - 6
        self.disk_guid = 'A1B2C3D4-E5F6-4789-ABCD-0123456789AB'
        # Realistic OPD2413 512GB table with Windows partitions after macos (100 GiB)
        gb_sec = GIB // 4096
        mb_sec = MIB // 4096
        self.parts = [
            {'number': 14, 'first_lba': 2048, 'last_lba': 18 * gb_sec - 1, 'code': '0700', 'name': 'super', 'type_guid': '', 'unique_guid': '', 'fs': 'system'},
            {'number': 15, 'first_lba': 18 * gb_sec, 'last_lba': 210 * gb_sec - 1, 'code': '0700', 'name': 'userdata', 'type_guid': '', 'unique_guid': '', 'fs': 'Android'},
            {'number': 16, 'first_lba': 210 * gb_sec, 'last_lba': 211 * gb_sec - 1, 'code': 'EF00', 'name': 'macos_esp', 'type_guid': EFI_TYPE_GUID, 'unique_guid': '', 'fs': 'FAT32'},
            {'number': 17, 'first_lba': 211 * gb_sec, 'last_lba': 211 * gb_sec + 8 * mb_sec - 1, 'code': '0700', 'name': 'macos_nvram', 'type_guid': '', 'unique_guid': '', 'fs': 'nvram'},
            {'number': 18, 'first_lba': 211 * gb_sec + 8 * mb_sec, 'last_lba': 311 * gb_sec + 8 * mb_sec - 1, 'code': 'AF0A', 'name': 'macos', 'type_guid': APFS_TYPE_GUID, 'unique_guid': '11111111-2222-3333-4444-555555555555', 'fs': 'APFS'},
            {'number': 19, 'first_lba': 311 * gb_sec + 8 * mb_sec, 'last_lba': 311 * gb_sec + 520 * mb_sec - 1, 'code': 'EF00', 'name': 'esp', 'type_guid': EFI_TYPE_GUID, 'unique_guid': '22222222-3333-4444-5555-666666666666', 'fs': 'FAT32'},
            {'number': 20, 'first_lba': 311 * gb_sec + 520 * mb_sec, 'last_lba': 468 * gb_sec - 1, 'code': '0700', 'name': 'win', 'type_guid': MS_BASIC_GUID, 'unique_guid': '33333333-4444-5555-6666-777777777777', 'fs': 'NTFS'},
        ]
        self._recalc()

    def _recalc(self):
        self.parts.sort(key=lambda p: p['first_lba'])
        for p in self.parts:
            p['sectors'] = p['last_lba'] - p['first_lba'] + 1
            p['size_bytes'] = p['sectors'] * self.sector_size

    def read_table(self):
        self._recalc()
        return {
            'sector_size': self.sector_size,
            'total_sectors': self.total_sectors,
            'disk_bytes': self.total_sectors * self.sector_size,
            'first_usable': self.first_usable,
            'last_usable': self.last_usable,
            'disk_guid': self.disk_guid,
            'parts': [dict(p) for p in self.parts],
        }

    def macos_dev_path(self, macos_part):
        return str(self.macos_img) if self.macos_img else None

    def part_dev_path(self, number):
        mdir = self.root / 'mock_parts'
        mdir.mkdir(parents=True, exist_ok=True)
        p = mdir / f'part{number}.img'
        if not p.is_file():
            # Create a compact 2 MiB sparse backing file for host USB block export tests
            with p.open('wb') as f:
                f.truncate(2 * MIB)
        return str(p)

    def run_gpt_transaction(self, sgdisk_args):
        i = 0
        while i < len(sgdisk_args):
            a = sgdisk_args[i]
            if a.startswith('--delete='):
                num = int(a.split('=', 1)[1])
                self.parts = [p for p in self.parts if p['number'] != num]
            elif a.startswith('--new='):
                num_s, first_s, last_s = a.split('=', 1)[1].split(':')
                self.parts.append({
                    'number': int(num_s), 'first_lba': int(first_s), 'last_lba': int(last_s),
                    'code': '0700', 'name': '', 'type_guid': '', 'unique_guid': '', 'fs': '未格式化',
                })
            elif a.startswith('--typecode='):
                num_s, val = a.split('=', 1)[1].split(':', 1)
                for p in self.parts:
                    if p['number'] == int(num_s):
                        p['type_guid'] = val.upper()
            elif a.startswith('--partition-guid='):
                num_s, val = a.split('=', 1)[1].split(':', 1)
                for p in self.parts:
                    if p['number'] == int(num_s):
                        p['unique_guid'] = val.upper()
            elif a.startswith('--change-name='):
                num_s, val = a.split('=', 1)[1].split(':', 1)
                for p in self.parts:
                    if p['number'] == int(num_s):
                        p['name'] = val
            i += 1
        self._recalc()
        if self.macos_img and self.macos_img.is_file():
            mp = next((p for p in self.parts if p['name'] == 'macos'), None)
            if mp:
                # For small synthetic host test images, resize file if test opted in
                pass

    def ensure_rw(self, dev):
        pass

    def format_partition(self, number, fs_kind, label=''):
        fs_map = {'fat32_esp': 'FAT32', 'fat32': 'FAT32', 'ext4': 'EXT4', 'raw_ntfs': 'NTFS', 'ntfs': 'NTFS'}
        for p in self.parts:
            if p['number'] == number:
                p['fs'] = fs_map[fs_kind]
                return
        raise ValueError(f'分区 #{number} 不存在')


class PartitionManager:
    """High-level safe storage & SHNGDATA manager."""

    def __init__(self, ops, esp_root, tools_dir):
        self.ops = ops
        self.esp_root = Path(esp_root)
        self.shng = runpy.run_path(str(Path(tools_dir) / 'shng-shrink.py'))

    def _find_macos(self, tbl):
        mp = next((p for p in tbl['parts'] if p['name'] == 'macos'), None)
        if not mp:
            raise RuntimeError('未找到 macos (SHNGDATA) 分区')
        if mp.get('type_guid') and mp['type_guid'] != APFS_TYPE_GUID:
            raise RuntimeError(f'macos 分区类型异常：{mp["type_guid"]}')
        return mp

    def _tail_free_gaps(self, tbl, mp):
        """Find all unallocated gaps strictly after `macos` (>= MIN_FREE_GAP_BYTES)."""
        sec = tbl['sector_size']
        align_sec = ALIGN_BYTES // sec
        tail_parts = [p for p in tbl['parts'] if p['first_lba'] > mp['last_lba']]
        gaps = []
        cursor = mp['last_lba'] + 1
        for p in tail_parts:
            start = ((cursor + align_sec - 1) // align_sec) * align_sec
            end = p['first_lba'] - 1
            if end >= start and (end - start + 1) * sec >= MIN_FREE_GAP_BYTES:
                gaps.append({
                    'first_lba': start, 'last_lba': end,
                    'size_bytes': (end - start + 1) * sec,
                    'adjacent_to_macos': (cursor == mp['last_lba'] + 1),
                })
            cursor = p['last_lba'] + 1
        start = ((cursor + align_sec - 1) // align_sec) * align_sec
        end = tbl['last_usable']
        if end >= start and (end - start + 1) * sec >= MIN_FREE_GAP_BYTES:
            gaps.append({
                'first_lba': start, 'last_lba': end,
                'size_bytes': (end - start + 1) * sec,
                'adjacent_to_macos': (cursor == mp['last_lba'] + 1),
            })
        return gaps

    def inspect(self):
        tbl = self.ops.read_table()
        sec = tbl['sector_size']
        mp = self._find_macos(tbl)
        gaps = self._tail_free_gaps(tbl, mp)
        adj_gap = next((g for g in gaps if g['adjacent_to_macos']), None)
        grow_free_bytes = (adj_gap['last_lba'] - mp['last_lba']) * sec if adj_gap else 0
        # Align max expanded macos partition size down to 8 MiB
        max_grow_part_bytes = ((mp['size_bytes'] + grow_free_bytes) // ALIGN_BYTES) * ALIGN_BYTES

        # Inspect SHNGDATA store inside macos partition
        shng_info = {
            'ok': False, 'error': '',
            'logical_mib': mp['size_bytes'] // MIB,
            'apfs_mib': 0, 'min_logical_mib': mp['size_bytes'] // MIB,
            'reclaimable_mib': 0, 'can_shrink': False, 'shrink_reason': '',
            'grow_free_mib': max(0, (max_grow_part_bytes - mp['size_bytes']) // MIB),
            'max_grow_part_mib': max_grow_part_bytes // MIB,
            'can_grow': False, 'grow_reason': '',
        }
        macos_dev = self.ops.macos_dev_path(mp)
        if macos_dev and Path(macos_dev).exists():
            try:
                res = self.shng['open_and_inspect'](macos_dev)
                st = res['store']
                apfs = res['apfs']
                max_part_end = max(p['end_bytes'] for p in res['gpt']['parts'])
                min_logical = ((max_part_end + MIB + MIB - 1) // MIB) * MIB
                reclaim = max(0, st['logical_bytes'] - min_logical)
                clean_apfs = (apfs['block0_count'] == apfs['block_count'])

                can_shrink = clean_apfs and reclaim >= MIN_RESIZE_DELTA_BYTES and (min_logical < st['logical_bytes'])
                shrink_reason = ''
                if not clean_apfs:
                    shrink_reason = 'APFS 检查点未干净落盘，请先正常开机并关机 macOS 再操作'
                elif reclaim < MIN_RESIZE_DELTA_BYTES:
                    shrink_reason = '内部 APFS 可回收空间不足 1 GiB，请先进入 macOS 终端运行 diskutil apfs resizeContainer 收缩后再来缩容'

                grow_gain = max(0, max_grow_part_bytes - mp['size_bytes'])
                can_grow = clean_apfs and grow_gain >= MIN_RESIZE_DELTA_BYTES
                grow_reason = ''
                if not clean_apfs:
                    grow_reason = 'APFS 检查点未干净落盘，请先正常开机并关机 macOS 再操作'
                elif grow_gain < MIN_RESIZE_DELTA_BYTES:
                    grow_reason = 'macos 后方无可用连续空闲空间（如需扩容，请先删除紧邻在 macos 后方的尾部分区）'

                shng_info.update({
                    'ok': True,
                    'logical_mib': st['logical_bytes'] // MIB,
                    'apfs_mib': apfs['bytes'] // MIB,
                    'min_logical_mib': min_logical // MIB,
                    'reclaimable_mib': reclaim // MIB,
                    'can_shrink': can_shrink,
                    'shrink_reason': shrink_reason,
                    'can_grow': can_grow,
                    'grow_reason': grow_reason,
                })
            except Exception as exc:
                shng_info['error'] = str(exc)
                shng_info['shrink_reason'] = f'无法解析 SHNGDATA：{exc}'
                shng_info['grow_reason'] = f'无法解析 SHNGDATA：{exc}'
        else:
            # Mock without backing store image: still allow testing UI/grow bounds
            grow_gain = max(0, max_grow_part_bytes - mp['size_bytes'])
            shng_info.update({
                'ok': True,
                'apfs_mib': max(0, (mp['size_bytes'] - 512 * MIB) // MIB),
                'min_logical_mib': max(0, (mp['size_bytes'] - 256 * MIB) // MIB),
                'reclaimable_mib': 256,
                'can_shrink': False,
                'shrink_reason': '内部 APFS 可回收空间不足 1 GiB，请先进入 macOS 终端运行 diskutil apfs resizeContainer 收缩后再来缩容',
                'can_grow': grow_gain >= MIN_RESIZE_DELTA_BYTES,
                'grow_reason': '' if grow_gain >= MIN_RESIZE_DELTA_BYTES else 'macos 后方无可用连续空闲空间（如需扩容，请先删除紧邻在 macos 后方的尾部分区）',
            })

        # Build UI list items (protected summary + core protected + macos + interleaved tail parts & free gaps)
        items = []
        sys_parts = [p for p in tbl['parts'] if p['first_lba'] < mp['first_lba'] and p['name'] not in ('userdata', 'macos_esp', 'macos_nvram')]
        if sys_parts:
            sys_bytes = sum(p['size_bytes'] for p in sys_parts)
            first_n, last_n = sys_parts[0]['number'], sys_parts[-1]['number']
            items.append({
                'key': f'sys:{first_n}-{last_n}',
                'kind': 'protected_group',
                'title': f'系统底层分区 (#{first_n}–#{last_n})',
                'size_mib': sys_bytes // MIB,
                'size_str': fmt_cap(sys_bytes),
                'detail': '只读保护 · Android 底层与系统分区（不可修改）',
                'fs': 'system',
            })

        for p in tbl['parts']:
            if p['first_lba'] >= mp['first_lba']:
                continue
            if p['name'] in ('userdata', 'macos_esp', 'macos_nvram'):
                role = {
                    'userdata': 'Android 用户数据分区（只读保护）',
                    'macos_esp': 'EFI 启动分区（分区表只读 · 豁免支持 USB 挂载）',
                    'macos_nvram': '启动保护 NVRAM 分区（只读保护）',
                }[p['name']]
                items.append({
                    'key': f'part:{p["number"]}',
                    'kind': 'protected',
                    'number': p['number'],
                    'name': p['name'],
                    'title': f'#{p["number"]} {p["name"]}',
                    'size_mib': p['size_bytes'] // MIB,
                    'size_str': fmt_cap(p['size_bytes']),
                    'detail': role,
                    'fs': p['fs'] or 'protected',
                    'exportable': p['name'] == 'macos_esp',
                    'is_esp': p['name'] == 'macos_esp',
                })

        # macos (SHNGDATA)
        if shng_info['can_grow']:
            mac_det = f'APFS {shng_info["apfs_mib"] / 1024:.1f} GiB · 后方可扩容 +{shng_info["grow_free_mib"] / 1024:.1f} GiB'
        elif shng_info['can_shrink']:
            mac_det = f'APFS {shng_info["apfs_mib"] / 1024:.1f} GiB · 可回收 {shng_info["reclaimable_mib"] / 1024:.1f} GiB'
        else:
            mac_det = f'APFS {shng_info["apfs_mib"] / 1024:.1f} GiB · 逻辑盘 {shng_info["logical_mib"] / 1024:.1f} GiB'
        items.append({
            'key': f'part:{mp["number"]}',
            'kind': 'macos',
            'number': mp['number'],
            'name': 'macos',
            'title': f'#{mp["number"]} macos (SHNGDATA)',
            'size_mib': mp['size_bytes'] // MIB,
            'size_str': fmt_cap(mp['size_bytes']),
            'detail': mac_det,
            'fs': 'APFS/SHNGDATA',
            'shng': shng_info,
        })

        # Interleave tail partitions and free gaps in ascending LBA order
        tail_entries = []
        for p in tbl['parts']:
            if p['first_lba'] > mp['last_lba']:
                tail_entries.append((p['first_lba'], {
                    'key': f'part:{p["number"]}',
                    'kind': 'tail',
                    'number': p['number'],
                    'name': p['name'] or f'part{p["number"]}',
                    'title': f'#{p["number"]} {p["name"] or "unnamed"}',
                    'size_mib': p['size_bytes'] // MIB,
                    'size_str': fmt_cap(p['size_bytes']),
                    'fs': p['fs'] or '未格式化',
                    'detail': f'{p["fs"] or "未格式化"} · 尾部分区（可改名、格式化、USB 挂载或删除）',
                    'exportable': True,
                    'is_esp': p.get('type_guid') == EFI_TYPE_GUID,
                }))
        for g in gaps:
            tail_entries.append((g['first_lba'], {
                'key': f'free:{g["first_lba"]}',
                'kind': 'free',
                'first_lba': g['first_lba'],
                'last_lba': g['last_lba'],
                'size_mib': g['size_bytes'] // MIB,
                'size_str': fmt_cap(g['size_bytes']),
                'adjacent_to_macos': g['adjacent_to_macos'],
                'title': '尾部空闲空间',
                'detail': '未分配空间 · 可新建分区' + ('或供 macOS 扩容' if g['adjacent_to_macos'] else ''),
            }))
        tail_entries.sort(key=lambda x: x[0])
        for _, it in tail_entries:
            items.append(it)

        # Build horizontal bar segments
        disk_b = max(1, tbl['disk_bytes'])
        bars = []
        def add_bar(label, nbytes, kind):
            if nbytes <= 0:
                return
            bars.append({'label': label, 'bytes': nbytes, 'pct': round(nbytes * 100.0 / disk_b, 2), 'kind': kind})

        sys_b = sum(p['size_bytes'] for p in tbl['parts'] if p['first_lba'] < mp['first_lba'] and p['name'] != 'userdata')
        and_b = sum(p['size_bytes'] for p in tbl['parts'] if p['name'] == 'userdata')
        add_bar('系统', sys_b, 'sys')
        add_bar('Android', and_b, 'android')
        add_bar('macOS', mp['size_bytes'], 'macos')
        for _, it in tail_entries:
            if it['kind'] == 'tail':
                add_bar(it['name'], it['size_mib'] * MIB, 'tail')
            else:
                add_bar('空闲', it['size_mib'] * MIB, 'free')

        return {
            'disk_bytes': tbl['disk_bytes'],
            'disk_str': fmt_cap(tbl['disk_bytes']),
            'sector_size': sec,
            'macos_number': mp['number'],
            'bars': bars,
            'items': items,
        }

    def rename_tail_partition(self, number, new_name):
        clean_name = sanitize_part_name(new_name)
        tbl = self.ops.read_table()
        mp = self._find_macos(tbl)
        target = next((p for p in tbl['parts'] if p['number'] == number), None)
        if not target:
            raise ValueError(f'找不到分区 #{number}')
        if target['number'] <= mp['number'] or target['first_lba'] <= mp['last_lba']:
            raise ValueError(f'安全拦截：分区 #{number} ({target["name"]}) 属于受保护区域，禁止改名！')
        self.ops.run_gpt_transaction([f'--change-name={number}:{clean_name}'])
        return clean_name

    def resolve_export_partitions(self, numbers):
        if not numbers:
            raise ValueError('请至少选择一个允许挂载的分区')
        tbl = self.ops.read_table()
        mp = self._find_macos(tbl)
        by_num = {p['number']: p for p in tbl['parts']}
        seen = set()
        exports = []
        includes_esp = False
        for raw_n in numbers:
            num = int(raw_n)
            if num in seen:
                continue
            seen.add(num)
            p = by_num.get(num)
            if not p:
                raise ValueError(f'找不到分区 #{num}')
            is_macos_esp = (p['name'] == 'macos_esp')
            is_tail = (p['number'] > mp['number'] and p['first_lba'] > mp['last_lba'])
            if not (is_macos_esp or is_tail):
                raise ValueError(f'安全拦截：分区 #{num} ({p["name"]}) 属于受保护区域，禁止挂载给电脑！')
            dev = self.ops.part_dev_path(num)
            if not Path(dev).exists():
                raise RuntimeError(f'找不到分区设备节点 {dev}')
            self.ops.ensure_rw(dev)
            is_esp = is_macos_esp or (p.get('type_guid') == EFI_TYPE_GUID) or (p.get('code') == 'EF00')
            if is_macos_esp:
                includes_esp = True
            exports.append({
                'number': p['number'],
                'name': p['name'] or f'part{p["number"]}',
                'dev_path': dev,
                'size_bytes': p['size_bytes'] if isinstance(self.ops, DeviceDiskOps) else 0,
                'type_guid': p.get('type_guid') or (EFI_TYPE_GUID if is_esp else MS_BASIC_GUID),
                'unique_guid': p.get('unique_guid') or '',
                'is_esp': is_esp,
            })
        exports.sort(key=lambda e: e['number'])
        return exports, includes_esp

    def mount_web_volumes(self, esp_root, ntfs_bin=None):
        """Prepare Web File Manager volumes: macos_esp + tail FAT32/EXT4/NTFS partitions.

        Returns (volumes_list, mounted_dirs_to_unmount). Protected partitions (<= macos,
        other than macos_esp) are NEVER exposed or mounted.
        """
        volumes = [{
            'id': 'esp',
            'label': 'macos_esp',
            'fs': 'FAT32',
            'size_str': '',
            'kind': 'dir',
            'root': str(esp_root),
            'protect_efi_core': True,
            'note': 'EFI 启动分区（/EFI/DARWIN 与 /EFI/UniXNU 受保护不可误删；单文件上限 4 GiB）',
        }]
        mounted_dirs = []
        try:
            tbl = self.ops.read_table()
            mp = self._find_macos(tbl)
        except Exception:
            return volumes, mounted_dirs

        is_dev = isinstance(self.ops, DeviceDiskOps)
        for p in tbl['parts']:
            if p['name'] == 'macos_esp':
                volumes[0]['size_str'] = fmt_cap(p['size_bytes'])
                continue
            if p['number'] <= mp['number'] or p['first_lba'] <= mp['last_lba']:
                continue
            num = p['number']
            name = p['name'] or f'part{num}'
            fs = (p.get('fs') or '').upper()
            dev = self.ops.part_dev_path(num)
            if fs == 'NTFS':
                if ntfs_bin and Path(ntfs_bin).is_file() and Path(dev).exists():
                    self.ops.ensure_rw(dev)
                    volumes.append({
                        'id': f'part{num}',
                        'label': f'#{num} {name}',
                        'fs': 'NTFS',
                        'size_str': fmt_cap(p['size_bytes']),
                        'kind': 'ntfs',
                        'dev': dev,
                        'ntfs_bin': str(ntfs_bin),
                        'protect_efi_core': False,
                        'note': '纯用户态 NTFS 引擎（支持 8GB+ Windows 镜像流式直写，无需内核模块）',
                    })
            elif fs in ('FAT32', 'EXT4'):
                if is_dev:
                    if not Path(dev).exists():
                        continue
                    self.ops.ensure_rw(dev)
                    mnt = Path(f'/run/mb-mnt/part{num}')
                    mnt.mkdir(parents=True, exist_ok=True)
                    fstype = 'vfat' if fs == 'FAT32' else 'ext4'
                    r = subprocess.run(['mount', '-t', fstype, '-w', dev, str(mnt)], capture_output=True)
                    if r.returncode != 0:
                        continue
                    mounted_dirs.append(mnt)
                    root_dir = str(mnt)
                else:
                    mdir = self.ops.root / f'mock_mnt_part{num}'
                    mdir.mkdir(parents=True, exist_ok=True)
                    root_dir = str(mdir)
                note = 'EXT4 分区（支持 8GB+ 超大单文件）' if fs == 'EXT4' else 'FAT32 分区（单文件上限 4 GiB）'
                volumes.append({
                    'id': f'part{num}',
                    'label': f'#{num} {name}',
                    'fs': fs,
                    'size_str': fmt_cap(p['size_bytes']),
                    'kind': 'dir',
                    'root': root_dir,
                    'protect_efi_core': False,
                    'note': note,
                })
        return volumes, mounted_dirs

    def unmount_web_volumes(self, mounted_dirs):
        if not mounted_dirs:
            return
        subprocess.run(['sync'], check=False)
        for mnt in mounted_dirs:
            subprocess.run(['umount', str(mnt)], check=False)

    def delete_tail_partition(self, number):
        tbl = self.ops.read_table()
        mp = self._find_macos(tbl)
        target = next((p for p in tbl['parts'] if p['number'] == number), None)
        if not target:
            raise ValueError(f'找不到分区 #{number}')
        if target['number'] <= mp['number'] or target['first_lba'] <= mp['last_lba']:
            raise ValueError(f'安全拦截：分区 #{number} ({target["name"]}) 属于受保护区域，禁止删除！')
        self.ops.run_gpt_transaction([f'--delete={number}'])
        return target['name'] or f'#{number}'

    def format_tail_partition(self, number, fs_kind, label=''):
        if fs_kind not in FS_PRESETS:
            raise ValueError(f'不支持的文件系统：{fs_kind}')
        tbl = self.ops.read_table()
        mp = self._find_macos(tbl)
        target = next((p for p in tbl['parts'] if p['number'] == number), None)
        if not target:
            raise ValueError(f'找不到分区 #{number}')
        if target['number'] <= mp['number'] or target['first_lba'] <= mp['last_lba']:
            raise ValueError(f'安全拦截：分区 #{number} ({target["name"]}) 属于受保护区域，禁止格式化！')
        code = FS_PRESETS[fs_kind]['sgdisk_code']
        self.ops.run_gpt_transaction([f'--typecode={number}:{code}'])
        self.ops.format_partition(number, fs_kind, label=label or target['name'])
        return target['name'] or f'#{number}'

    def create_tail_partition(self, first_lba, size_mib, name, fs_kind):
        if fs_kind not in FS_PRESETS:
            raise ValueError(f'不支持的文件系统：{fs_kind}')
        clean_name = sanitize_part_name(name)
        tbl = self.ops.read_table()
        sec = tbl['sector_size']
        mp = self._find_macos(tbl)
        gaps = self._tail_free_gaps(tbl, mp)
        gap = next((g for g in gaps if g['first_lba'] == first_lba), None)
        if not gap:
            raise ValueError('所选空闲空间已变化，请刷新后重试')
        if gap['first_lba'] <= mp['last_lba']:
            raise ValueError('安全拦截：禁止在 macos 分区之前创建分区')

        max_mib = gap['size_bytes'] // MIB
        req_mib = max_mib if (size_mib <= 0 or size_mib >= max_mib) else int(size_mib)
        if req_mib < 64:
            raise ValueError('新建分区容量不能小于 64 MiB')
        req_sectors = (req_mib * MIB) // sec
        last_lba = min(gap['last_lba'], gap['first_lba'] + req_sectors - 1)
        if req_mib >= max_mib:
            last_lba = gap['last_lba']

        used_nums = {p['number'] for p in tbl['parts']}
        new_num = mp['number'] + 1
        while new_num in used_nums:
            new_num += 1

        code = FS_PRESETS[fs_kind]['sgdisk_code']
        self.ops.run_gpt_transaction([
            f'--new={new_num}:{gap["first_lba"]}:{last_lba}',
            f'--typecode={new_num}:{code}',
            f'--change-name={new_num}:{clean_name}',
        ])
        self.ops.format_partition(new_num, fs_kind, label=clean_name)
        return new_num, clean_name, (last_lba - gap['first_lba'] + 1) * sec

    def shrink_macos(self, new_logical_mib, progress_cb=None):
        def report(pct, msg):
            if progress_cb:
                progress_cb(pct, msg)

        tbl = self.ops.read_table()
        sec = tbl['sector_size']
        mp = self._find_macos(tbl)
        macos_dev = self.ops.macos_dev_path(mp)
        if not macos_dev or not Path(macos_dev).exists():
            raise RuntimeError('找不到 macos 分区设备节点')

        res = self.shng['open_and_inspect'](macos_dev)
        max_part_end = max(p['end_bytes'] for p in res['gpt']['parts'])
        min_logical = ((max_part_end + MIB + MIB - 1) // MIB) * MIB
        reclaim = res['store']['logical_bytes'] - min_logical
        if reclaim < MIN_RESIZE_DELTA_BYTES:
            raise ValueError('内部 APFS 可回收空间不足 1 GiB，拒绝缩容！请先在 macOS 内使用 diskutil 收缩 APFS。')

        target_mib = int(new_logical_mib)
        if target_mib < (min_logical // MIB):
            target_mib = min_logical // MIB
        if (res['store']['logical_bytes'] - target_mib * MIB) < MIN_RESIZE_DELTA_BYTES:
            raise ValueError('缩容幅度不足 1 GiB，无需执行')

        self.ops.ensure_rw(macos_dev)
        journal_dir = self.esp_root / 'EFI/MultiBoot/backups/shng-journal'
        plan = self.shng['shrink_store'](
            macos_dev, target_mib,
            esp=self.esp_root, journal=journal_dir,
            execute=True, progress_cb=progress_cb,
        )

        # Now safely shrink the outer UFS `macos` partition to plan['new_part_bytes']
        report(98, '正在调整 UFS macos 分区表大小…')
        new_part_sectors = plan['new_part_bytes'] // sec
        new_last_lba = mp['first_lba'] + new_part_sectors - 1
        if new_last_lba >= mp['last_lba']:
            report(100, '完成')
            return plan
        args = [
            f'--delete={mp["number"]}',
            f'--new={mp["number"]}:{mp["first_lba"]}:{new_last_lba}',
            f'--typecode={mp["number"]}:{APFS_TYPE_GUID}',
            f'--change-name={mp["number"]}:macos',
        ]
        if mp.get('unique_guid'):
            args.insert(3, f'--partition-guid={mp["number"]}:{mp["unique_guid"]}')
        self.ops.run_gpt_transaction(args)
        report(100, 'SHNGDATA 缩容全部完成！')
        return plan

    def grow_macos(self, target_part_mib=None, progress_cb=None):
        def report(pct, msg):
            if progress_cb:
                progress_cb(pct, msg)

        tbl = self.ops.read_table()
        sec = tbl['sector_size']
        mp = self._find_macos(tbl)
        gaps = self._tail_free_gaps(tbl, mp)
        adj = next((g for g in gaps if g['adjacent_to_macos']), None)
        if not adj:
            raise ValueError('macos 后方没有紧邻的连续空闲空间，请先删除紧邻其后的尾部分区')

        max_part_bytes = ((mp['size_bytes'] + (adj['last_lba'] - mp['last_lba']) * sec) // ALIGN_BYTES) * ALIGN_BYTES
        if target_part_mib is None or target_part_mib <= 0:
            new_part_bytes = max_part_bytes
        else:
            new_part_bytes = min(max_part_bytes, (int(target_part_mib) * MIB // ALIGN_BYTES) * ALIGN_BYTES)

        if new_part_bytes - mp['size_bytes'] < MIN_RESIZE_DELTA_BYTES:
            raise ValueError('可扩容空间不足 1 GiB')

        new_last_lba = mp['first_lba'] + (new_part_bytes // sec) - 1
        if new_last_lba > adj['last_lba']:
            raise ValueError('计算出的新分区末尾越过可用空闲区')

        # Step 1: Expand outer UFS `macos` partition FIRST
        report(2, '正在扩展 UFS macos 分区表…')
        args = [
            f'--delete={mp["number"]}',
            f'--new={mp["number"]}:{mp["first_lba"]}:{new_last_lba}',
            f'--typecode={mp["number"]}:{APFS_TYPE_GUID}',
            f'--change-name={mp["number"]}:macos',
        ]
        if mp.get('unique_guid'):
            args.insert(3, f'--partition-guid={mp["number"]}:{mp["unique_guid"]}')
        self.ops.run_gpt_transaction(args)

        # Step 2: Expand SHNGDATA store in place into the enlarged partition
        macos_dev = self.ops.macos_dev_path(mp)
        if not macos_dev or not Path(macos_dev).exists():
            return {'new_logical': new_part_bytes, 'new_part_bytes': new_part_bytes}

        self.ops.ensure_rw(macos_dev)
        journal_dir = self.esp_root / 'EFI/MultiBoot/backups/shng-journal'
        plan = self.shng['grow_store'](
            macos_dev, new_size_mib=None,
            esp=self.esp_root, journal=journal_dir,
            execute=True, progress_cb=progress_cb,
        )
        report(100, 'SHNGDATA 扩容全部完成！')
        return plan

    def deploy_tail_candidates(self):
        """Return strictly-tail partitions eligible for Windows deployment (never <= macos)."""
        tbl = self.ops.read_table()
        mp = self._find_macos(tbl)
        # Windows diskpart numbers partitions sequentially by ascending start LBA (or GPT order)
        ordered = sorted(tbl['parts'], key=lambda x: x['first_lba'])
        dp_map = {p['number']: idx + 1 for idx, p in enumerate(ordered)}

        tail = []
        for p in tbl['parts']:
            if p['number'] <= mp['number'] or p['first_lba'] <= mp['last_lba']:
                continue
            item = {
                'number': p['number'],
                'diskpart_num': dp_map.get(p['number'], p['number']),
                'name': p['name'] or f'part{p["number"]}',
                'fs': p.get('fs') or '未格式化',
                'code': p.get('code') or '',
                'type_guid': p.get('type_guid') or '',
                'unique_guid': p.get('unique_guid') or '',
                'size_bytes': p['size_bytes'],
                'size_str': fmt_cap(p['size_bytes']),
                'dev': self.ops.part_dev_path(p['number']),
            }
            tail.append(item)

        esp_parts = [p for p in tail if p['fs'] == 'FAT32']
        win_parts = [p for p in tail if p['fs'] == 'NTFS']
        # Zero-WinPE direct apply reads ISOs natively from NTFS (ntfs-slice) or EXT4 (file-slice)
        src_parts = [p for p in tail if p['fs'] in ('NTFS', 'EXT4')]
        return {
            'disk_guid': tbl.get('disk_guid') or '',
            'esp_parts': esp_parts,
            'win_parts': win_parts,
            'src_parts': src_parts,
            'tail_parts': tail,
        }
