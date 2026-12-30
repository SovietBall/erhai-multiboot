#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""On-tablet Zero-WinPE Direct Windows 11 ARM64 deployment engine for Erhai MultiBoot.

Deploys any user-provided Windows 11 ARM64 ISO (24H2 / 25H2 / 26H1 / 26H2, WIM or ESD)
and driver pack directly from Linux onto tail partitions (strictly after `macos`) with
ZERO WinPE boot required and ZERO redistribution of proprietary OS binaries:

  1. Parses UDF (ECMA-167) / ISO9660 directly over POSIX (EXT4/FAT32) or userspace NTFS
     (`erhai-ntfs`), locating `install.wim`/`install.esd` and EFI boot files in < 0.2s.
  2. Inspects the WIM/ESD XML header directly inside the ISO to list Windows editions.
  3. Streams `install.wim`/`install.esd` directly from the staging partition ISO into
     the target Windows NTFS partition in ONE pass via `wimlib-imagex apply` (linked
     with `libntfs-3g` + our virtual `ntfs-slice:` / `file-slice:` reader) — preserving
     100% of Microsoft NTFS ACLs, security descriptors, reparse points, and hardlinks.
  4. Extracts matching `bootmgfw.efi`, fonts, resources, and Code Integrity policies
     from `install.wim` onto the target FAT32 ESP, and builds a valid Microsoft `regf`
     Direct-Boot UEFI `BCD` hive pointing directly to `win_part_guid:\\Windows\\system32\\winload.efi`.
  5. Unpacks the driver pack `.zip` to `C:\\ErhaiWoA\\` and installs both
     `C:\\Windows\\Panther\\Unattend.xml` (`specialize` pass) and `SetupComplete.cmd`
     so certificates (`Root` + `TrustedPublisher`), `01_qcom_smmu`, and all 21 hardware
     drivers install automatically BEFORE the specialize reboot — activating Adreno 830
     GPU, touch, Wi-Fi 7, and audio cleanly on first OOBE boot!
"""
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import uuid
import xml.etree.ElementTree as ET
import zipfile

MIB = 1 << 20
GIB = 1 << 30
CHUNK_BYTES = 4 * MIB

WIN_ARCH_NAMES = {
    '0': 'x86',
    '5': 'ARM',
    '6': 'IA64',
    '9': 'x64',
    '12': 'ARM64',
}


def find_tool(name, env_var=None):
    if env_var and os.environ.get(env_var):
        p = Path(os.environ[env_var])
        if p.is_file():
            return str(p)
    repo_root = Path(__file__).resolve().parent.parent
    candidates = [
        f'/bin/{name}',
        f'/usr/bin/{name}',
        str(repo_root / 'out/windeploy/host' / name),
        str(repo_root / 'out/ntfs/host' / name),
        str(repo_root / 'out/windeploy' / name),
        str(repo_root / 'out/ntfs' / name),
    ]
    for c in candidates:
        if Path(c).is_file():
            return c
    w = shutil.which(name)
    if w:
        return w
    raise FileNotFoundError(f'Missing required binary: {name}')


# ---------------------------------------------------------------------------
# Partition filesystem abstraction (POSIX mounted vs userspace erhai-ntfs)
# ---------------------------------------------------------------------------

class PosixPartFs:
    """File access on a mounted FAT32/EXT4 partition (or host directory for tests)."""

    kind = 'posix'

    def __init__(self, root_dir):
        self.root = Path(root_dir)

    def _p(self, rel):
        rel = (rel or '').lstrip('/').replace('\\', '/')
        return self.root / rel if rel else self.root

    def wim_slice_uri(self, iso_path, offset, length):
        return f'file-slice:{self._p(iso_path)}|{int(offset)}|{int(length)}'

    def list_dir(self, path='/'):
        d = self._p(path)
        if not d.is_dir():
            return []
        out = []
        for entry in sorted(d.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
            try:
                st = entry.stat()
            except OSError:
                continue
            out.append({
                'name': entry.name,
                'is_dir': entry.is_dir(),
                'size': 0 if entry.is_dir() else st.st_size,
            })
        return out

    def stat(self, path):
        p = self._p(path)
        if not p.exists():
            return None
        st = p.stat()
        return {'exists': True, 'is_dir': p.is_dir(), 'size': 0 if p.is_dir() else st.st_size}

    def read_range(self, path, offset, length):
        p = self._p(path)
        with open(p, 'rb') as f:
            f.seek(offset)
            return f.read(length)

    def extract_to_local(self, path, offset, length, local_path, progress_cb=None):
        src = self._p(path)
        dst = Path(local_path)
        dst.parent.mkdir(parents=True, exist_ok=True)
        done = 0
        with open(src, 'rb') as fin, open(dst, 'wb') as fout:
            fin.seek(offset)
            while done < length:
                chunk = fin.read(min(CHUNK_BYTES, length - done))
                if not chunk:
                    raise EOFError(f'Unexpected EOF reading {path} at {offset + done}')
                fout.write(chunk)
                done += len(chunk)
                if progress_cb:
                    progress_cb(done, length)

    def copy_extents_internal(self, src_path, extents, dst_path, progress_cb=None):
        src = self._p(src_path)
        dst = self._p(dst_path)
        dst.parent.mkdir(parents=True, exist_ok=True)
        total = sum(ln for _, ln in extents)
        done = 0
        with open(src, 'rb') as fin, open(dst, 'wb') as fout:
            for off, ln in extents:
                fin.seek(off)
                rem = ln
                while rem > 0:
                    chunk = fin.read(min(CHUNK_BYTES, rem))
                    if not chunk:
                        raise EOFError(f'Unexpected EOF reading {src_path} at {off + (ln - rem)}')
                    fout.write(chunk)
                    rem -= len(chunk)
                    done += len(chunk)
                    if progress_cb:
                        progress_cb(done, total)

    def mkdir_p(self, path):
        self._p(path).mkdir(parents=True, exist_ok=True)

    def write_bytes(self, dst_path, data):
        p = self._p(dst_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def write_from_local(self, local_path, dst_path, progress_cb=None):
        src = Path(local_path)
        dst = self._p(dst_path)
        dst.parent.mkdir(parents=True, exist_ok=True)
        total = src.stat().st_size
        done = 0
        with open(src, 'rb') as fin, open(dst, 'wb') as fout:
            while True:
                chunk = fin.read(CHUNK_BYTES)
                if not chunk:
                    break
                fout.write(chunk)
                done += len(chunk)
                if progress_cb:
                    progress_cb(done, total)

    def import_local_dir(self, local_dir, dst_dir):
        src = Path(local_dir)
        dst = self._p(dst_dir)
        dst.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, dst, dirs_exist_ok=True)


class NtfsPartFs:
    """Userspace NTFS access via `erhai-ntfs` (zero kernel ntfs3/fuse dependency)."""

    kind = 'ntfs'

    def __init__(self, dev_path, erhai_ntfs_bin=None):
        self.dev = str(dev_path)
        self.bin = erhai_ntfs_bin or find_tool('erhai-ntfs', 'ERHAI_NTFS_BIN')

    @staticmethod
    def _norm(path):
        p = '/' + (path or '').replace('\\', '/').lstrip('/')
        while '//' in p:
            p = p.replace('//', '/')
        return p.rstrip('/') or '/'

    def wim_slice_uri(self, iso_path, offset, length):
        return f'ntfs-slice:{self.dev}|{self._norm(iso_path)}|{int(offset)}|{int(length)}'

    def list_dir(self, path='/'):
        r = subprocess.run([self.bin, 'ls', self.dev, self._norm(path)], capture_output=True, text=True)
        if r.returncode != 0:
            return []
        return json.loads(r.stdout)

    def stat(self, path):
        r = subprocess.run([self.bin, 'stat', self.dev, self._norm(path)], capture_output=True, text=True)
        if r.returncode != 0:
            return None
        return json.loads(r.stdout)

    def read_range(self, path, offset, length):
        r = subprocess.run(
            [self.bin, 'get', self.dev, self._norm(path), str(int(offset)), str(int(length))],
            capture_output=True,
        )
        if r.returncode != 0:
            raise RuntimeError(f'erhai-ntfs get failed: {r.stderr.decode("utf-8", errors="replace").strip()}')
        return r.stdout

    def mkdir_p(self, path):
        norm = self._norm(path)
        if norm == '/':
            return
        cur = ''
        for seg in norm.strip('/').split('/'):
            cur = f'{cur}/{seg}'
            r = subprocess.run([self.bin, 'mkdir', self.dev, cur], capture_output=True, text=True)
            if r.returncode != 0:
                raise RuntimeError(f'erhai-ntfs mkdir {cur} failed: {r.stderr.strip()}')

    def extract_to_local(self, path, offset, length, local_path, progress_cb=None):
        dst = Path(local_path)
        dst.parent.mkdir(parents=True, exist_ok=True)
        proc = subprocess.Popen(
            [self.bin, 'get', self.dev, self._norm(path), str(int(offset)), str(int(length))],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        done = 0
        with open(dst, 'wb') as fout:
            while True:
                chunk = proc.stdout.read(CHUNK_BYTES)
                if not chunk:
                    break
                fout.write(chunk)
                done += len(chunk)
                if progress_cb:
                    progress_cb(done, length)
        err = proc.stderr.read().decode('utf-8', errors='replace')
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError(f'erhai-ntfs get failed: {err.strip()}')
        if done != length:
            raise EOFError(f'Expected {length} bytes from {path}, got {done}')

    def copy_extents_internal(self, src_path, extents, dst_path, progress_cb=None):
        norm_src = self._norm(src_path)
        norm_dst = self._norm(dst_path)
        if len(extents) == 1:
            off, ln = extents[0]
            proc = subprocess.Popen(
                [self.bin, 'copy-range', self.dev, norm_src, str(int(off)), str(int(ln)), norm_dst],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
            )
            err_lines = []
            for line in proc.stderr:
                line = line.strip()
                if line.startswith('PROGRESS '):
                    parts = line.split()
                    if len(parts) == 3 and progress_cb:
                        progress_cb(int(parts[1]), int(parts[2]))
                elif line:
                    err_lines.append(line)
            rc = proc.wait()
            if rc != 0:
                raise RuntimeError(f'erhai-ntfs copy-range failed: {"; ".join(err_lines)}')
            return
        raise RuntimeError('Multi-extent copy-range is not supported on a single NTFS volume')

    def write_bytes(self, dst_path, data):
        norm = self._norm(dst_path)
        parent = norm.rsplit('/', 1)[0] or '/'
        self.mkdir_p(parent)
        r = subprocess.run([self.bin, 'put', self.dev, norm], input=data, capture_output=True)
        if r.returncode != 0:
            raise RuntimeError(f'erhai-ntfs put {norm} failed: {r.stderr.decode("utf-8", errors="replace").strip()}')

    def write_from_local(self, local_path, dst_path, progress_cb=None):
        norm = self._norm(dst_path)
        parent = norm.rsplit('/', 1)[0] or '/'
        self.mkdir_p(parent)
        src = Path(local_path)
        total = src.stat().st_size
        proc = subprocess.Popen(
            [self.bin, 'put', self.dev, norm],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        done = 0
        try:
            with open(src, 'rb') as fin:
                while True:
                    chunk = fin.read(CHUNK_BYTES)
                    if not chunk:
                        break
                    proc.stdin.write(chunk)
                    done += len(chunk)
                    if progress_cb:
                        progress_cb(done, total)
            proc.stdin.close()
        except BrokenPipeError:
            pass
        err = proc.stderr.read().decode('utf-8', errors='replace')
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError(f'erhai-ntfs put {norm} failed: {err.strip()}')

    def import_local_dir(self, local_dir, dst_dir):
        norm = self._norm(dst_dir)
        r = subprocess.run([self.bin, 'import-dir', self.dev, str(local_dir), norm], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f'erhai-ntfs import-dir failed: {r.stderr.strip()}')


# ---------------------------------------------------------------------------
# Pure-Python UDF (ECMA-167) + ISO9660 Random-Access Reader
# ---------------------------------------------------------------------------

def _decode_dstring(raw):
    if not raw:
        return ''
    comp = raw[0]
    body = raw[1:]
    if comp == 8:
        return body.decode('latin-1')
    if comp == 16:
        if len(body) & 1:
            body = body[:-1]
        return body.decode('utf-16-be', errors='replace')
    return raw.decode('utf-8', errors='replace')


def _coalesce_extents(extents):
    merged = []
    for off, ln in extents:
        if ln <= 0:
            continue
        if merged and merged[-1][0] + merged[-1][1] == off:
            merged[-1] = (merged[-1][0], merged[-1][1] + ln)
        else:
            merged.append((off, ln))
    return merged


class IsoEntry:
    __slots__ = ('path', 'is_dir', 'size', 'extents', 'inline_data')

    def __init__(self, path, is_dir, size, extents=None, inline_data=None):
        self.path = path
        self.is_dir = is_dir
        self.size = size
        self.extents = extents or []
        self.inline_data = inline_data


class IsoReader:
    """Fast random-access UDF 1.02+/2.x + ISO9660 reader over any read_at(off, len) source."""

    SECTOR = 2048

    def __init__(self, read_at, total_size=None):
        self._read_at_raw = read_at
        self.total_size = total_size
        self._cache = {}
        self.mode = None
        self._udf_part_start = 0
        self._udf_block_size = 2048
        self._udf_root_icb = None
        self._iso_root_rec = None
        self._dir_cache = {}
        self._init_fs()

    def _read_at(self, offset, length):
        if length <= 0:
            return b''
        if length <= 65536:
            blk = 65536
            start_blk = offset // blk
            end_blk = (offset + length - 1) // blk
            if start_blk == end_blk:
                buf = self._cache.get(start_blk)
                if buf is None:
                    b_off = start_blk * blk
                    b_len = blk
                    if self.total_size is not None and b_off + b_len > self.total_size:
                        b_len = max(0, self.total_size - b_off)
                    buf = self._read_at_raw(b_off, b_len)
                    if len(self._cache) > 64:
                        self._cache.clear()
                    self._cache[start_blk] = buf
                rel = offset - start_blk * blk
                return buf[rel:rel + length]
        return self._read_at_raw(offset, length)

    def _init_fs(self):
        if self._try_init_udf():
            self.mode = 'udf'
            return
        if self._try_init_iso9660():
            self.mode = 'iso9660'
            return
        raise ValueError('不支持的 ISO 格式（未检测到有效的 UDF 或 ISO9660 文件系统）')

    def _try_init_udf(self):
        avdp = self._read_at(256 * self.SECTOR, self.SECTOR)
        if len(avdp) < 32 or struct.unpack_from('<H', avdp, 0)[0] != 2:
            return False
        mvds_len, mvds_loc = struct.unpack_from('<II', avdp, 16)
        if mvds_len == 0 or mvds_len > 4 * MIB:
            return False
        vds = self._read_at(mvds_loc * self.SECTOR, mvds_len)
        part_start = None
        block_size = 2048
        fsd_loc = None
        fsd_len = None
        pos = 0
        while pos + 512 <= len(vds):
            tid = struct.unpack_from('<H', vds, pos)[0]
            if tid == 8 or tid == 0:
                break
            if tid == 5:
                part_start = struct.unpack_from('<I', vds, pos + 188)[0]
            elif tid == 6:
                block_size = struct.unpack_from('<I', vds, pos + 212)[0] or 2048
                fsd_len = struct.unpack_from('<I', vds, pos + 248)[0] & 0x3FFFFFFF
                fsd_loc = struct.unpack_from('<I', vds, pos + 252)[0]
            pos += self.SECTOR
        if part_start is None or fsd_loc is None:
            return False
        self._udf_part_start = part_start
        self._udf_block_size = block_size
        fsd = self._read_at((part_start + fsd_loc) * block_size, max(512, min(fsd_len or 2048, 4096)))
        if len(fsd) < 416 or struct.unpack_from('<H', fsd, 0)[0] != 256:
            return False
        root_len = struct.unpack_from('<I', fsd, 400)[0] & 0x3FFFFFFF
        root_loc = struct.unpack_from('<I', fsd, 404)[0]
        self._udf_root_icb = (root_loc, root_len or block_size)
        return True

    def _udf_parse_icb(self, block_loc, size_hint=2048):
        bs = self._udf_block_size
        fe = self._read_at((self._udf_part_start + block_loc) * bs, max(bs, min(size_hint, 4096)))
        if len(fe) < 176:
            raise ValueError(f'Truncated UDF ICB at block {block_loc}')
        tid = struct.unpack_from('<H', fe, 0)[0]
        file_type = fe[27]
        icb_flags = struct.unpack_from('<H', fe, 34)[0]
        ad_type = icb_flags & 7
        info_len = struct.unpack_from('<Q', fe, 56)[0]
        if tid == 261:
            l_ea = struct.unpack_from('<I', fe, 168)[0]
            l_ad = struct.unpack_from('<I', fe, 172)[0]
            ad_start = 176 + l_ea
        elif tid == 266:
            l_ea = struct.unpack_from('<I', fe, 208)[0]
            l_ad = struct.unpack_from('<I', fe, 212)[0]
            ad_start = 216 + l_ea
        else:
            raise ValueError(f'Unsupported UDF ICB tag {tid} at block {block_loc}')
        ad_bytes = fe[ad_start:ad_start + l_ad]
        is_dir = (file_type == 4)
        if ad_type == 3:
            return is_dir, info_len, [], ad_bytes[:info_len]

        extents = []
        if ad_type == 0:
            for off in range(0, len(ad_bytes) - 7, 8):
                raw_len, pos = struct.unpack_from('<II', ad_bytes, off)
                ext_type = (raw_len >> 30) & 3
                ext_len = raw_len & 0x3FFFFFFF
                if ext_len == 0:
                    continue
                if ext_type == 3:
                    extents.extend(self._udf_read_alloc_ext(pos, ext_len, ad_type))
                elif ext_type == 0:
                    extents.append(((self._udf_part_start + pos) * bs, ext_len))
        elif ad_type == 1:
            for off in range(0, len(ad_bytes) - 15, 16):
                raw_len, pos = struct.unpack_from('<II', ad_bytes, off)
                ext_type = (raw_len >> 30) & 3
                ext_len = raw_len & 0x3FFFFFFF
                if ext_len == 0:
                    continue
                if ext_type == 3:
                    extents.extend(self._udf_read_alloc_ext(pos, ext_len, ad_type))
                elif ext_type == 0:
                    extents.append(((self._udf_part_start + pos) * bs, ext_len))
        elif ad_type == 2:
            for off in range(0, len(ad_bytes) - 19, 20):
                raw_len = struct.unpack_from('<I', ad_bytes, off)[0]
                pos = struct.unpack_from('<I', ad_bytes, off + 12)[0]
                ext_type = (raw_len >> 30) & 3
                ext_len = raw_len & 0x3FFFFFFF
                if ext_len and ext_type == 0:
                    extents.append(((self._udf_part_start + pos) * bs, ext_len))
        else:
            raise ValueError(f'Unsupported UDF AD type {ad_type}')

        trimmed = []
        rem = info_len
        for e_off, e_len in extents:
            if rem <= 0:
                break
            take = min(rem, e_len)
            trimmed.append((e_off, take))
            rem -= take
        return is_dir, info_len, _coalesce_extents(trimmed), None

    def _udf_read_alloc_ext(self, pos, ext_len, ad_type):
        bs = self._udf_block_size
        raw = self._read_at((self._udf_part_start + pos) * bs, ext_len)
        if len(raw) < 24 or struct.unpack_from('<H', raw, 0)[0] != 258:
            return []
        l_ad = struct.unpack_from('<I', raw, 20)[0]
        ad_bytes = raw[24:24 + l_ad]
        out = []
        step = 8 if ad_type == 0 else 16
        for off in range(0, len(ad_bytes) - step + 1, step):
            raw_len, loc = struct.unpack_from('<II', ad_bytes, off)
            ext_type = (raw_len >> 30) & 3
            ln = raw_len & 0x3FFFFFFF
            if ln == 0:
                continue
            if ext_type == 3:
                out.extend(self._udf_read_alloc_ext(loc, ln, ad_type))
            elif ext_type == 0:
                out.append(((self._udf_part_start + loc) * bs, ln))
        return out

    def _udf_read_dir(self, icb_loc, icb_len):
        is_dir, info_len, extents, inline = self._udf_parse_icb(icb_loc, icb_len)
        if not is_dir:
            return {}
        buf = inline if inline is not None else b''.join(self._read_at(o, l) for o, l in extents)[:info_len]
        entries = {}
        pos = 0
        n = len(buf)
        while pos + 38 <= n:
            if struct.unpack_from('<H', buf, pos)[0] != 257:
                break
            chars = buf[pos + 18]
            l_fi = buf[pos + 19]
            child_len = struct.unpack_from('<I', buf, pos + 20)[0] & 0x3FFFFFFF
            child_loc = struct.unpack_from('<I', buf, pos + 24)[0]
            l_iu = struct.unpack_from('<H', buf, pos + 36)[0]
            fi_bytes = buf[pos + 38 + l_iu:pos + 38 + l_iu + l_fi]
            pos += (38 + l_iu + l_fi + 3) & ~3
            if chars & 0x0C:
                continue
            name = _decode_dstring(fi_bytes)
            if name:
                entries[name.lower()] = (name, bool(chars & 0x02), child_loc, child_len)
        return entries

    def _try_init_iso9660(self):
        for sec in range(16, 32):
            buf = self._read_at(sec * self.SECTOR, self.SECTOR)
            if len(buf) < 200:
                return False
            if buf[1:6] == b'CD001' and buf[0] == 1:
                self._iso_root_rec = buf[156:156 + 34]
                return True
            if buf[1:6] == b'CD001' and buf[0] == 255:
                break
        return False

    def _iso_read_dir(self, extent_lba, data_len):
        buf = self._read_at(extent_lba * self.SECTOR, data_len)
        entries = {}
        pos = 0
        n = len(buf)
        while pos < n:
            rec_len = buf[pos]
            if rec_len == 0:
                next_sec = ((pos // self.SECTOR) + 1) * self.SECTOR
                if next_sec >= n:
                    break
                pos = next_sec
                continue
            if pos + 33 > n:
                break
            loc = struct.unpack_from('<I', buf, pos + 2)[0]
            sz = struct.unpack_from('<I', buf, pos + 10)[0]
            flags = buf[pos + 25]
            name_len = buf[pos + 32]
            raw_name = buf[pos + 33:pos + 33 + name_len]
            pos += rec_len
            if raw_name in (b'\x00', b'\x01'):
                continue
            name = raw_name.decode('latin-1').split(';', 1)[0].rstrip('.')
            if name:
                entries[name.lower()] = (name, bool(flags & 0x02), loc, sz)
        return entries

    def _get_dir_entries(self, norm_dir):
        key = norm_dir.lower()
        if key in self._dir_cache:
            return self._dir_cache[key]
        parts = [p for p in norm_dir.strip('/').split('/') if p]
        if self.mode == 'udf':
            cur_loc, cur_len = self._udf_root_icb
            cur = self._udf_read_dir(cur_loc, cur_len)
            self._dir_cache[''] = cur
            acc = ''
            for seg in parts:
                acc = f'{acc}/{seg.lower()}'
                if acc in self._dir_cache:
                    cur = self._dir_cache[acc]
                    continue
                hit = cur.get(seg.lower())
                if not hit or not hit[1]:
                    return None
                cur = self._udf_read_dir(hit[2], hit[3])
                self._dir_cache[acc] = cur
            return cur
        r_loc = struct.unpack_from('<I', self._iso_root_rec, 2)[0]
        r_sz = struct.unpack_from('<I', self._iso_root_rec, 10)[0]
        cur = self._iso_read_dir(r_loc, r_sz)
        self._dir_cache[''] = cur
        acc = ''
        for seg in parts:
            acc = f'{acc}/{seg.lower()}'
            if acc in self._dir_cache:
                cur = self._dir_cache[acc]
                continue
            hit = cur.get(seg.lower())
            if not hit or not hit[1]:
                return None
            cur = self._iso_read_dir(hit[2], hit[3])
            self._dir_cache[acc] = cur
        return cur

    def lookup(self, path):
        norm = (path or '').replace('\\', '/').strip('/')
        if not norm:
            return IsoEntry('/', True, 0)
        parts = norm.split('/')
        parent_dir = '/'.join(parts[:-1])
        base = parts[-1].lower()
        d = self._get_dir_entries(parent_dir)
        if not d or base not in d:
            return None
        real_name, is_dir, loc, ln = d[base]
        full = f'{parent_dir}/{real_name}' if parent_dir else real_name
        if self.mode == 'udf':
            if is_dir:
                return IsoEntry(full, True, 0)
            _, info_len, extents, inline = self._udf_parse_icb(loc, ln)
            return IsoEntry(full, False, info_len, extents=extents, inline_data=inline)
        if is_dir:
            return IsoEntry(full, True, 0)
        return IsoEntry(full, False, ln, extents=[(loc * self.SECTOR, ln)])

    def list_dir(self, path=''):
        d = self._get_dir_entries((path or '').replace('\\', '/').strip('/'))
        if not d:
            return []
        return sorted([(v[0], v[1]) for v in d.values()], key=lambda x: (not x[1], x[0].lower()))

    def walk_files(self, path=''):
        norm = (path or '').replace('\\', '/').strip('/')
        for name, is_dir in self.list_dir(norm):
            child = f'{norm}/{name}' if norm else name
            if is_dir:
                yield from self.walk_files(child)
            else:
                entry = self.lookup(child)
                if entry is not None:
                    yield entry

    def read_entry_range(self, entry, offset, length):
        if entry.inline_data is not None:
            return entry.inline_data[offset:offset + length]
        out = bytearray()
        cur = 0
        rem = length
        for e_off, e_len in entry.extents:
            if rem <= 0:
                break
            if cur + e_len <= offset:
                cur += e_len
                continue
            start_in_ext = max(0, offset - cur)
            take = min(rem, e_len - start_in_ext)
            out.extend(self._read_at(e_off + start_in_ext, take))
            rem -= take
            cur += e_len
        return bytes(out)

    def read_entry_bytes(self, entry):
        return self.read_entry_range(entry, 0, entry.size)


# ---------------------------------------------------------------------------
# Fast WIM XML Edition Inspector (0.05s directly over ISO!)
# ---------------------------------------------------------------------------

def _parse_reshdr_short(raw):
    size = int.from_bytes(raw[0:7], 'little')
    flags = raw[7]
    offset, orig_size = struct.unpack_from('<QQ', raw, 8)
    return size, flags, offset, orig_size


def inspect_wim_header(read_wim_range):
    hdr = read_wim_range(0, 208)
    if len(hdr) < 128 or hdr[:8] != b'MSWIM\x00\x00\x00':
        raise ValueError('无效的 WIM/ESD 文件头（非 MSWIM 格式）')
    version = struct.unpack_from('<I', hdr, 12)[0]
    image_count = struct.unpack_from('<I', hdr, 44)[0]
    xml_sz, xml_flags, xml_off, _ = _parse_reshdr_short(hdr[72:96])
    boot_index = struct.unpack_from('<I', hdr, 120)[0]

    editions = []
    if xml_sz > 0 and xml_sz <= 16 * MIB and (xml_flags & 0x04) == 0:
        xml_raw = read_wim_range(xml_off, xml_sz)
        xml_text = xml_raw.decode('utf-16-le', errors='replace').lstrip('\ufeff').rstrip('\x00')
        root = ET.fromstring(xml_text)
        for img in root.findall('IMAGE'):
            idx = int(img.attrib.get('INDEX', '0'))
            name = (
                img.findtext('DISPLAYNAME')
                or img.findtext('NAME')
                or f'Windows Image {idx}'
            ).strip()
            desc = (img.findtext('DISPLAYDESCRIPTION') or img.findtext('DESCRIPTION') or '').strip()
            total_b = int(img.findtext('TOTALBYTES') or '0')
            win_el = img.find('WINDOWS')
            arch_code = (win_el.findtext('ARCH') if win_el is not None else '') or ''
            arch = WIN_ARCH_NAMES.get(arch_code.strip(), arch_code.strip() or 'Unknown')
            ver_el = win_el.find('VERSION') if win_el is not None else None
            build = ''
            if ver_el is not None:
                maj = ver_el.findtext('MAJOR') or ''
                minr = ver_el.findtext('MINOR') or ''
                bld = ver_el.findtext('BUILD') or ''
                sp = ver_el.findtext('SPBUILD') or ''
                build = f'{maj}.{minr}.{bld}.{sp}'.strip('.')
            lang_el = win_el.find('LANGUAGES') if win_el is not None else None
            default_lang = (lang_el.findtext('DEFAULT') if lang_el is not None else '') or 'en-US'
            editions.append({
                'index': idx,
                'name': name,
                'description': desc,
                'arch': arch,
                'build': build,
                'language': default_lang.strip(),
                'total_bytes': total_b,
                'size_gib': round(total_b / GIB, 1) if total_b else 0.0,
            })

    return {
        'version': version,
        'is_esd': version == 0x00000E00,
        'image_count': image_count,
        'boot_index': boot_index,
        'editions': editions,
    }


def inspect_iso_windows(fs, iso_path):
    """Inspect any Windows 11 ARM64 ISO on `fs` without extracting it."""
    st = fs.stat(iso_path)
    if not st or st.get('is_dir'):
        raise FileNotFoundError(f'找不到镜像文件：{iso_path}')
    iso = IsoReader(lambda off, ln: fs.read_range(iso_path, off, ln), total_size=st['size'])

    install_entry = iso.lookup('sources/install.wim') or iso.lookup('sources/install.esd')
    if not install_entry:
        raise ValueError('该 ISO 缺少 sources/install.wim 或 install.esd')
    bcd = iso.lookup('efi/microsoft/boot/bcd')
    efi_boot = iso.lookup('efi/boot/bootaa64.efi')
    if not efi_boot:
        raise ValueError('该 ISO 缺少 efi/boot/bootaa64.efi（请确认使用的是 ARM64 版 Windows 镜像）')
    if not bcd:
        raise ValueError('该 ISO 缺少 efi/microsoft/boot/bcd')

    wim_info = inspect_wim_header(lambda off, ln: iso.read_entry_range(install_entry, off, ln))
    known_arches = {e['arch'] for e in wim_info['editions'] if e['arch'] and e['arch'] != 'Unknown'}
    if known_arches and 'ARM64' not in known_arches:
        arches = ', '.join(sorted(known_arches))
        raise ValueError(f'检测到架构为 {arches}，本设备仅支持 ARM64 版 Windows 11 镜像')

    return {
        'iso_path': iso_path,
        'iso_size': st['size'],
        'iso_mode': iso.mode,
        'install_name': Path(install_entry.path).name.lower(),
        'install_size': install_entry.size,
        'editions': wim_info['editions'],
    }


# ---------------------------------------------------------------------------
# Microsoft `regf` Direct-Boot UEFI BCD Builder (Zero-WinPE!)
# ---------------------------------------------------------------------------

def _regf_find_nk(buf, key_path_parts):
    """Locate an `nk` cell body offset (at the `nk` signature) in a Microsoft `regf` hive."""
    if len(buf) < 0x1000 or buf[:4] != b'regf':
        raise ValueError('无效的 BCD regf 文件头')

    def read_cell(rel_off):
        pos = 0x1000 + rel_off
        sz = abs(struct.unpack_from('<i', buf, pos)[0])
        return pos, sz

    cur_off = struct.unpack_from('<I', buf, 0x24)[0]
    for seg in key_path_parts:
        pos, _ = read_cell(cur_off)
        if buf[pos + 4:pos + 6] != b'nk':
            return None
        n_sub = struct.unpack_from('<I', buf, pos + 4 + 20)[0]
        sub_off = struct.unpack_from('<I', buf, pos + 4 + 28)[0]
        if not n_sub or sub_off == 0xFFFFFFFF:
            return None
        spos, _ = read_cell(sub_off)
        sig = buf[spos + 4:spos + 6]
        cnt = struct.unpack_from('<H', buf, spos + 6)[0]
        found = None
        for i in range(cnt):
            if sig in (b'lf', b'lh'):
                child = struct.unpack_from('<I', buf, spos + 8 + i * 8)[0]
            elif sig == b'li':
                child = struct.unpack_from('<I', buf, spos + 8 + i * 4)[0]
            else:
                break
            cpos, _ = read_cell(child)
            nlen = struct.unpack_from('<H', buf, cpos + 4 + 72)[0]
            cname = buf[cpos + 4 + 76:cpos + 4 + 76 + nlen].decode('ascii', errors='replace')
            if cname.lower() == seg.lower():
                found = child
                break
        if found is None:
            return None
        cur_off = found

    pos, _ = read_cell(cur_off)
    if buf[pos + 4:pos + 6] != b'nk':
        return None
    return pos + 4


def _regf_find_vk(buf, key_path_parts, val_name='Element'):
    """Locate a `vk` cell offset in a Microsoft `regf` hive by case-insensitive key path."""
    nk_pos = _regf_find_nk(buf, key_path_parts)
    if nk_pos is None:
        return None
    n_val = struct.unpack_from('<I', buf, nk_pos + 36)[0]
    val_off = struct.unpack_from('<I', buf, nk_pos + 40)[0]
    if not n_val or val_off == 0xFFFFFFFF:
        return None
    vpos = 0x1000 + val_off
    for i in range(n_val):
        vk_off = struct.unpack_from('<I', buf, vpos + 4 + i * 4)[0]
        kpos = 0x1000 + vk_off
        if buf[kpos + 4:kpos + 6] != b'vk':
            continue
        vlen = struct.unpack_from('<H', buf, kpos + 4 + 2)[0]
        vname = buf[kpos + 4 + 20:kpos + 4 + 20 + vlen].decode('ascii', errors='replace')
        if vname.lower() == val_name.lower():
            return kpos + 4
    return None


def _regf_update_checksum(buf):
    """Recompute standard Microsoft `regf` 32-bit XOR header checksum at 0x1FC."""
    chk = 0
    for i in range(0, 0x1FC, 4):
        chk ^= struct.unpack_from('<I', buf, i)[0]
    if chk == 0:
        chk = 1
    elif chk == 0xFFFFFFFF:
        chk = 0xFFFFFFFE
    struct.pack_into('<I', buf, 0x1FC, chk)


def _regf_mark_system_bcd_store(buf):
    """Mark a BCD `regf` hive as a valid Windows System Store in `/ROOT/Description`.

    Windows Sysprep (`spbcd.dll` -> `BcdOpenSystemStore` -> `BiIsSystemStore`) rejects
    any BCD hive missing `Description\\System = 1` / `TreatAsSystem = 1` / `KeyName = "BCD00000000"`
    with `File is not system store (0xC0000098)`.
    """
    nk_pos = _regf_find_nk(buf, ['Description'])
    if nk_pos is None:
        return

    # 1. Ensure KeyName = "BCD00000000" (UTF-16LE, 24 bytes) if present
    _regf_replace_value(buf, ['Description'], 'BCD00000000\x00'.encode('utf-16-le'), val_name='KeyName')

    # Read existing value-list cell offsets for /ROOT/Description
    n_val = struct.unpack_from('<I', buf, nk_pos + 36)[0]
    val_off = struct.unpack_from('<I', buf, nk_pos + 40)[0]
    existing_vks = []
    existing_names = set()
    if n_val and val_off != 0xFFFFFFFF:
        vpos = 0x1000 + val_off
        for i in range(n_val):
            vko = struct.unpack_from('<I', buf, vpos + 4 + i * 4)[0]
            kpos = 0x1000 + vko
            if buf[kpos + 4:kpos + 6] == b'vk':
                vlen = struct.unpack_from('<H', buf, kpos + 4 + 2)[0]
                vname = buf[kpos + 4 + 20:kpos + 4 + 20 + vlen].decode('ascii', errors='replace')
                existing_vks.append(vko)
                existing_names.add(vname.lower())

    to_add = []
    for req_name in ('System', 'TreatAsSystem'):
        if req_name.lower() in existing_names:
            _regf_replace_value(buf, ['Description'], struct.pack('<I', 1), val_name=req_name)
        else:
            to_add.append(req_name)
    if not to_add:
        _regf_update_checksum(buf)
        return

    # 2. Append a clean 4 KiB hbin block to hold the new DWORD vk cells + updated val_list
    old_hbins_size = struct.unpack_from('<I', buf, 0x28)[0]
    # Ensure buffer matches 0x1000 + old_hbins_size exactly before appending
    expected_len = 0x1000 + old_hbins_size
    if len(buf) < expected_len:
        buf.extend(b'\x00' * (expected_len - len(buf)))
    elif len(buf) > expected_len:
        del buf[expected_len:]

    hbin = bytearray(0x1000)
    hbin[0:4] = b'hbin'
    struct.pack_into('<II', hbin, 4, old_hbins_size, 0x1000)
    cur = 0x20

    def alloc_in_hbin(payload):
        nonlocal cur
        total = ((4 + len(payload)) + 7) & ~7
        rel = old_hbins_size + cur
        struct.pack_into('<i', hbin, cur, -total)
        hbin[cur + 4:cur + 4 + len(payload)] = payload
        cur += total
        return rel

    new_vks = list(existing_vks)
    for name in to_add:
        nb = name.encode('ascii')
        vk = bytearray(20 + len(nb))
        vk[0:2] = b'vk'
        # REG_DWORD (4), inline 4-byte value = 1 (0x80000004), ASCII name flag = 1
        struct.pack_into('<HIIIHH', vk, 2, len(nb), 0x80000004, 1, 4, 1, 0)
        vk[20:] = nb
        new_vks.append(alloc_in_hbin(vk))

    vl_payload = b''.join(struct.pack('<I', o) for o in new_vks)
    new_vl_rel = alloc_in_hbin(vl_payload)

    # Mark remainder of new 4 KiB hbin as a single unallocated free cell
    rem = 0x1000 - cur
    struct.pack_into('<i', hbin, cur, rem)

    buf.extend(hbin)
    struct.pack_into('<I', buf, 0x28, old_hbins_size + 0x1000)

    # Update /ROOT/Description nk cell
    struct.pack_into('<I', buf, nk_pos + 36, len(new_vks))
    struct.pack_into('<I', buf, nk_pos + 40, new_vl_rel)
    old_max_vname = struct.unpack_from('<I', buf, nk_pos + 52)[0]
    old_max_vdata = struct.unpack_from('<I', buf, nk_pos + 56)[0]
    struct.pack_into('<I', buf, nk_pos + 52, max(old_max_vname, len('TreatAsSystem') * 2))
    struct.pack_into('<I', buf, nk_pos + 56, max(old_max_vdata, 24))
    _regf_update_checksum(buf)


def _regf_replace_value(buf, key_path_parts, new_data, val_name='Element'):
    """Replace an existing `vk` value in-place (new_data must fit in existing cell or inline)."""
    vk_pos = _regf_find_vk(buf, key_path_parts, val_name=val_name)
    if vk_pos is None:
        return False
    raw_dlen = struct.unpack_from('<I', buf, vk_pos + 4)[0]
    doff = struct.unpack_from('<I', buf, vk_pos + 8)[0]
    is_inline = bool(raw_dlen & 0x80000000)
    if is_inline:
        if len(new_data) > 4:
            raise ValueError(f'Inline regf value too small for {len(new_data)} bytes')
        struct.pack_into('<I', buf, vk_pos + 4, 0x80000000 | len(new_data))
        padded = new_data + b'\x00' * (4 - len(new_data))
        buf[vk_pos + 8:vk_pos + 12] = padded
        return True
    dpos = 0x1000 + doff
    cell_cap = abs(struct.unpack_from('<i', buf, dpos)[0]) - 4
    if len(new_data) > cell_cap:
        raise ValueError(f'regf cell capacity {cell_cap} < new data {len(new_data)} for {key_path_parts}')
    struct.pack_into('<I', buf, vk_pos + 4, len(new_data))
    buf[dpos + 4:dpos + 4 + len(new_data)] = new_data
    if len(new_data) < cell_cap:
        buf[dpos + 4 + len(new_data):dpos + 4 + cell_cap] = b'\x00' * (cell_cap - len(new_data))
    return True


def build_direct_boot_bcd(iso_bcd_bytes, disk_guid, win_part_guid, timeout_sec=3):
    """Transform ISO's `efi/microsoft/boot/bcd` into a direct-boot UEFI Windows 11 BCD hive.

    Updates the default OS loader (`{7619dcc9-fafe-11d9-b411-000476eba25f}`):
      - `11000001` (device) & `21000001` (osdevice) -> 88-byte GPT PARTITION_DEVICE (win_part_guid, disk_guid)
      - `12000002` (path)        -> `\\windows\\system32\\winload.efi`
      - `12000004` (description) -> `Windows 11`
      - `26000022` (winpe)       -> `0` (disables WinPE mode!)
      - `26000010` (detecthal)   -> `0`
      - `{bootmgr}` `25000004`   -> timeout_sec (default 3s)
    """
    if len(iso_bcd_bytes) < 0x1000 or iso_bcd_bytes[:4] != b'regf':
        raise ValueError('无效的 Windows BCD 文件（缺少 regf 头）')

    disk_u = uuid.UUID(str(disk_guid))
    part_u = uuid.UUID(str(win_part_guid))

    # 88-byte (0x58) Microsoft BCD GPT PARTITION_DEVICE element
    # +0x00 (16B): AdditionalOptionsGUID = 0
    # +0x10 (16B): DeviceType=6 (PARTITION_DEVICE), Flags=0, Size=0x48 (72), Reserved=0
    # +0x20 (16B): PartitionUniqueGUID (mixed-endian bytes_le)
    # +0x30 ( 8B): PartitionType = 0 (GPT)
    # +0x38 (16B): DiskGUID (mixed-endian bytes_le)
    # +0x48 (16B): Padding = 0
    part_dev_elem = (
        (b'\x00' * 16)
        + struct.pack('<IIII', 6, 0, 0x48, 0)
        + part_u.bytes_le
        + (b'\x00' * 8)
        + disk_u.bytes_le
        + (b'\x00' * 16)
    )
    assert len(part_dev_elem) == 88

    out = bytearray(iso_bcd_bytes)
    loader = '{7619dcc9-fafe-11d9-b411-000476eba25f}'
    bootmgr = '{9dea862c-5cdd-4e70-acc1-f32b344d4795}'

    ok_dev = _regf_replace_value(out, ['Objects', loader, 'Elements', '11000001'], part_dev_elem)
    ok_osdev = _regf_replace_value(out, ['Objects', loader, 'Elements', '21000001'], part_dev_elem)
    ok_path = _regf_replace_value(out, ['Objects', loader, 'Elements', '12000002'], '\\windows\\system32\\winload.efi\x00'.encode('utf-16-le'))
    if not (ok_dev and ok_osdev and ok_path):
        raise ValueError('BCD 转换失败：未在 ISO BCD 中找到标准 OS Loader 项 (11000001 / 21000001 / 12000002)')

    _regf_replace_value(out, ['Objects', loader, 'Elements', '12000004'], 'Windows 11\x00'.encode('utf-16-le'))
    _regf_replace_value(out, ['Objects', loader, 'Elements', '26000022'], b'\x00')  # winpe = No
    _regf_replace_value(out, ['Objects', loader, 'Elements', '26000010'], b'\x00')  # detecthal = No
    _regf_replace_value(out, ['Objects', bootmgr, 'Elements', '25000004'], bytes([max(0, min(255, int(timeout_sec)))]))
    _regf_mark_system_bcd_store(out)
    return bytes(out)


# ---------------------------------------------------------------------------
# First-Boot Automation (`Unattend.xml` specialize + `SetupComplete.cmd`)
# ---------------------------------------------------------------------------

def render_unattend_xml():
    """Minimal ARM64 specialize Unattend.xml that runs C:\\ErhaiWoA\\erhai_setup.cmd BEFORE OOBE reboot."""
    return (
        '<?xml version="1.0" encoding="utf-8"?>\r\n'
        '<unattend xmlns="urn:schemas-microsoft-com:unattend">\r\n'
        '  <settings pass="specialize">\r\n'
        '    <component name="Microsoft-Windows-Deployment" processorArchitecture="arm64" '
        'publicKeyToken="31bf3856ad364e35" language="neutral" versionScope="nonSxS" '
        'xmlns:wcm="http://schemas.microsoft.com/WMIConfig/2002/State">\r\n'
        '      <RunSynchronous>\r\n'
        '        <RunSynchronousCommand wcm:action="add">\r\n'
        '          <Order>1</Order>\r\n'
        '          <Description>Erhai MultiBoot Automated Driver and Certificate Setup</Description>\r\n'
        '          <Path>cmd.exe /c C:\\ErhaiWoA\\erhai_setup.cmd</Path>\r\n'
        '        </RunSynchronousCommand>\r\n'
        '      </RunSynchronous>\r\n'
        '    </component>\r\n'
        '  </settings>\r\n'
        '</unattend>\r\n'
    ).encode('utf-8')


def render_sync_clock_ps1():
    """Adjust Windows RTC if behind driver certificate NotBefore (tablet RTC defaults to 2024)."""
    return (
        '$ErrorActionPreference = "SilentlyContinue"\r\n'
        '$now = [DateTime]::UtcNow\r\n'
        '$target = $now\r\n'
        '$files = @(Get-ChildItem "C:\\ErhaiWoA\\certs\\*.cer") + @(Get-ChildItem "C:\\ErhaiWoA\\certs\\*.crt")\r\n'
        'foreach ($f in $files) {\r\n'
        '  $c = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2 $f.FullName\r\n'
        '  $nb = $c.NotBefore.ToUniversalTime().AddDays(15)\r\n'
        '  $na = $c.NotAfter.ToUniversalTime().AddDays(-1)\r\n'
        '  if ($nb -gt $na) { $nb = $c.NotBefore.ToUniversalTime().AddMinutes(5) }\r\n'
        '  if ($nb -gt $target) { $target = $nb }\r\n'
        '}\r\n'
        'if ($target -gt $now) {\r\n'
        '  Set-Date -Date $target.ToLocalTime() | Out-Null\r\n'
        '  Write-Output ("Adjusted system clock to " + $target.ToString("u"))\r\n'
        '} else {\r\n'
        '  Write-Output ("System clock OK: " + $now.ToString("u"))\r\n'
        '}\r\n'
    ).encode('utf-8')


def render_erhai_setup_cmd(inject_drivers=True, bypass_nro=True, desktop_tools=True):
    """Idempotent SYSTEM script invoked in specialize (Pass 1) and SetupComplete.cmd (Pass 2).

    On Windows 11 with RootDSE (testsigning=No), user-mode drvstore.dll rejects non-WHQL
    Authenticode-signed drivers (0xE0000243) even when Root + TrustedPublisher certs are valid
    (0xE0000241). If Pass 1 (specialize) hits that gate, this script temporarily sets
    `testsigning on` before Windows' automatic specialize reboot, completes `pnputil` in
    Pass 2 (SetupComplete.cmd right before OOBE), and restores `testsigning off` so subsequent
    boots remain watermark-free under RootDSE.
    """
    lines = [
        '@echo off',
        'setlocal EnableDelayedExpansion',
        'if not exist "C:\\ErhaiWoA" mkdir "C:\\ErhaiWoA"',
        'set "LOG=C:\\ErhaiWoA\\erhai_setup.log"',
        'if exist "C:\\ErhaiWoA\\.setup_done" (',
        '  echo [Erhai MultiBoot] Already completed earlier, skipping. >> "%LOG%"',
        '  exit /b 0',
        ')',
        'echo [Erhai MultiBoot] Automated setup started at %DATE% %TIME% >> "%LOG%"',
    ]
    if bypass_nro:
        lines += [
            '',
            'rem 1. Enable OOBE BypassNRO (allow offline local account creation)',
            'reg add "HKLM\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\OOBE" /v BypassNRO /t REG_DWORD /d 1 /f >> "%LOG%" 2>&1',
        ]
    if inject_drivers:
        lines += [
            '',
            'rem 2. Ensure system clock is within driver certificate validity window (tablet RTC may default to 2024)',
            'if exist "C:\\ErhaiWoA\\sync_clock.ps1" (',
            '  echo [CLOCK] Checking system clock against certificate NotBefore... >> "%LOG%"',
            '  powershell -NoProfile -ExecutionPolicy Bypass -File "C:\\ErhaiWoA\\sync_clock.ps1" >> "%LOG%" 2>&1',
            ')',
            '',
            'rem 3. Import WoA Root CA first, then Code Signing certificates',
            'if exist "C:\\ErhaiWoA\\certs" (',
            '  for %%F in ("C:\\ErhaiWoA\\certs\\*root*.cer" "C:\\ErhaiWoA\\certs\\*root*.crt") do (',
            '    if exist "%%~fF" (',
            '      echo [CERT] Installing Root CA: %%~nxF >> "%LOG%"',
            '      certutil -addstore -f Root "%%~fF" >> "%LOG%" 2>&1',
            '    )',
            '  )',
            '  for %%F in ("C:\\ErhaiWoA\\certs\\*.cer" "C:\\ErhaiWoA\\certs\\*.crt") do (',
            '    if exist "%%~fF" (',
            '      echo %%~nxF | findstr /I "root" >nul',
            '      if errorlevel 1 (',
            '        echo [CERT] Installing TrustedPublisher: %%~nxF >> "%LOG%"',
            '        certutil -addstore -f TrustedPublisher "%%~fF" >> "%LOG%" 2>&1',
            '      )',
            '    )',
            '  )',
            ')',
            '',
            'rem 4. Install 01_qcom_smmu prerequisite FIRST, then all remaining WoA drivers',
            'set "DRV_OK=0"',
            'if exist "C:\\ErhaiWoA\\Drivers\\01_qcom_smmu" (',
            '  echo [PNP] Installing 01_qcom_smmu first... >> "%LOG%"',
            '  pnputil /add-driver "C:\\ErhaiWoA\\Drivers\\01_qcom_smmu\\*.inf" /install >> "%LOG%" 2>&1',
            ')',
            'if exist "C:\\ErhaiWoA\\Drivers" (',
            '  echo [PNP] Installing full driver pack... >> "%LOG%"',
            '  pnputil /add-driver "C:\\ErhaiWoA\\Drivers\\*.inf" /subdirs /install >> "%LOG%" 2>&1',
            ') else (',
            '  pnputil /add-driver "C:\\ErhaiWoA\\*.inf" /subdirs /install >> "%LOG%" 2>&1',
            ')',
            'if exist "C:\\ErhaiWoA\\Drivers\\01_qcom_smmu\\qcom_smmu.inf" (',
            '  pnputil /enum-drivers | findstr /I "qcom_smmu.inf" >nul 2>&1',
            '  if not errorlevel 1 set "DRV_OK=1"',
            ') else (',
            '  pnputil /enum-drivers | findstr /I "oem" >nul 2>&1',
            '  if not errorlevel 1 set "DRV_OK=1"',
            ')',
            'if "!DRV_OK!"=="1" goto :drv_installed',
            'if exist "C:\\ErhaiWoA\\.temp_testsigning" goto :drv_done_fallback',
            'echo [BCD] pnputil blocked by Code Integrity; enabling temporary testsigning for SetupComplete pass... >> "%LOG%"',
            'bcdedit /set {current} testsigning on >> "%LOG%" 2>&1',
            'if errorlevel 1 bcdedit /set {default} testsigning on >> "%LOG%" 2>&1',
            'bcdedit /enum {current} | findstr /I "testsigning" >> "%LOG%" 2>&1',
            'echo on > "C:\\ErhaiWoA\\.temp_testsigning"',
            'echo [Erhai MultiBoot] Pass 1 finished; waiting for automatic reboot into SetupComplete... >> "%LOG%"',
            'exit /b 0',
            '',
            ':drv_installed',
            'echo [PNP] Drivers verified in DriverStore; rescanning devices... >> "%LOG%"',
            'pnputil /scan-devices >> "%LOG%" 2>&1',
            'if exist "C:\\ErhaiWoA\\.temp_testsigning" (',
            '  echo [BCD] Restoring testsigning off for watermark-free RootDSE boots... >> "%LOG%"',
            '  bcdedit /set {current} testsigning off >> "%LOG%" 2>&1',
            '  if errorlevel 1 bcdedit /set {default} testsigning off >> "%LOG%" 2>&1',
            '  del /f /q "C:\\ErhaiWoA\\.temp_testsigning" >> "%LOG%" 2>&1',
            ')',
            ':drv_done_fallback',
            '',
            'rem 5. Apply thermal zone names helper if bundled',
            'if exist "C:\\ErhaiWoA\\Tools\\Thermal\\Set-ThermalZoneNames.ps1" (',
            '  echo [THERMAL] Running Set-ThermalZoneNames.ps1 >> "%LOG%"',
            '  powershell -NoProfile -ExecutionPolicy Bypass -File "C:\\ErhaiWoA\\Tools\\Thermal\\Set-ThermalZoneNames.ps1" >> "%LOG%" 2>&1',
            ')',
        ]
    if desktop_tools:
        lines += [
            '',
            'rem 6. Copy ErhaiWoA tools onto Public Desktop',
            'if exist "C:\\ErhaiWoA\\Tools" (',
            '  xcopy /E /I /Y /Q "C:\\ErhaiWoA\\Tools" "C:\\Users\\Public\\Desktop\\ErhaiWoA Tools\\" >> "%LOG%" 2>&1',
            ')',
        ]
    lines += [
        '',
        'echo done > "C:\\ErhaiWoA\\.setup_done"',
        'echo [Erhai MultiBoot] Automated setup finished at %DATE% %TIME% >> "%LOG%"',
        'exit /b 0',
        '',
    ]
    return '\r\n'.join(lines).encode('ascii')


# ---------------------------------------------------------------------------
# Driver Pack Extractor (supports Erhai-WoA-Drivers-Standard-*.zip & generic)
# ---------------------------------------------------------------------------

def extract_driver_zip_to_local(fs, zip_path, local_out_dir):
    out_dir = Path(local_out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='erhai-drvzip-') as td:
        local_zip = Path(td) / 'drivers.zip'
        st = fs.stat(zip_path)
        if not st or st.get('is_dir'):
            raise FileNotFoundError(f'找不到驱动包：{zip_path}')
        fs.extract_to_local(zip_path, 0, st['size'], local_zip)

        with zipfile.ZipFile(local_zip, 'r') as zf:
            names = [n for n in zf.namelist() if n and not n.startswith('__MACOSX/')]
            top_dirs = {n.split('/', 1)[0] for n in names if '/' in n}
            has_root_files = any('/' not in n.rstrip('/') for n in names if not n.endswith('/'))
            strip_prefix = ''
            if len(top_dirs) == 1 and not has_root_files:
                only_top = next(iter(top_dirs))
                if only_top.lower() not in ('drivers', 'certs', 'tools'):
                    strip_prefix = only_top + '/'

            for info in zf.infolist():
                name = info.filename
                if not name or name.startswith('__MACOSX/') or info.is_dir():
                    continue
                rel = name[len(strip_prefix):] if (strip_prefix and name.startswith(strip_prefix)) else name
                rel = rel.replace('\\', '/').lstrip('/')
                if not rel or '..' in Path(rel).parts:
                    continue
                target = out_dir / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, 'r') as src, open(target, 'wb') as dst:
                    shutil.copyfileobj(src, dst, 262144)

    inf_count = sum(1 for _ in out_dir.rglob('*.inf')) + sum(1 for _ in out_dir.rglob('*.INF'))
    cer_count = sum(1 for _ in out_dir.rglob('*.cer')) + sum(1 for _ in out_dir.rglob('*.CER'))
    return {'inf_count': inf_count, 'cer_count': cer_count}


# ---------------------------------------------------------------------------
# Source Scanner & Zero-WinPE Direct Deployment Orchestrator
# ---------------------------------------------------------------------------

def scan_deploy_sources(fs):
    isos = []
    zips = []
    dirs_to_scan = ['/']
    root_entries = fs.list_dir('/')
    for e in root_entries:
        if e['is_dir'] and e['name'].lower() in ('iso', 'isos', 'windows', 'woa', 'drivers'):
            dirs_to_scan.append(f'/{e["name"]}')

    for d in dirs_to_scan:
        entries = root_entries if d == '/' else fs.list_dir(d)
        for e in entries:
            if e['is_dir']:
                continue
            name = e['name']
            low = name.lower()
            full = f'/{name}' if d == '/' else f'{d}/{name}'
            item = {'path': full, 'name': name, 'size': e['size']}
            if low.endswith('.iso'):
                isos.append(item)
            elif low.endswith('.zip'):
                zips.append(item)
    isos.sort(key=lambda x: x['name'].lower())
    zips.sort(key=lambda x: x['name'].lower())
    return {'isos': isos, 'zips': zips}


def _run_wimapply_with_progress(wimlib, wim_uri, edition_index, target_path, progress_cb):
    """Run `wimlib-imagex apply` parsing live percentage updates from stdout."""
    cmd = [wimlib, 'apply', str(wim_uri), str(int(edition_index)), str(target_path)]
    if Path(target_path).is_dir():
        cmd.append('--no-acls')
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    buf = bytearray()
    last_pct = -1
    while True:
        ch = proc.stdout.read(1)
        if not ch:
            break
        if ch in (b'\r', b'\n'):
            line = buf.decode('utf-8', errors='replace').strip()
            buf.clear()
            if not line:
                continue
            m = re.search(r'\((\d+)%\)', line)
            if m:
                pct = int(m[1])
                if 'Creating files' in line:
                    mapped = 8 + int(pct * 0.08)  # 8%..16%
                    msg = f'正在创建 Windows 目录与文件索引 ({pct}%)...'
                else:
                    mapped = 16 + int(pct * 0.64)  # 16%..80%
                    msg = f'正在直写 Windows 系统文件到目标分区 ({pct}%)...'
                if mapped != last_pct:
                    last_pct = mapped
                    progress_cb(mapped, msg)
        else:
            buf.extend(ch)
    err = proc.stderr.read().decode('utf-8', errors='replace').strip()
    rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f'wimlib-imagex apply 失败 (rc={rc}): {err}')


def _extract_boot_files_from_wim(wimlib, wim_uri, edition_index, esp_fs, iso, locale='en-US'):
    """Populate target FAT32 ESP with bootmgfw.efi, bootaa64.efi, fonts, resources & CI policies."""
    with tempfile.TemporaryDirectory(prefix='erhai-efi-boot-') as td:
        td_p = Path(td)
        # Try extracting exact matching boot files directly from install.wim (/Windows/Boot/...)
        r = subprocess.run(
            [
                wimlib, 'extract', str(wim_uri), str(int(edition_index)),
                '/Windows/Boot/EFI', '/Windows/Boot/Fonts', '/Windows/Boot/Resources',
                f'--dest-dir={td_p}', '--no-acls', '--nullglob',
            ],
            capture_output=True,
            text=True,
        )
        efi_dir = td_p / 'EFI'
        bootmgfw = efi_dir / 'bootmgfw.efi'
        if r.returncode == 0 and bootmgfw.is_file():
            boot_bytes = bootmgfw.read_bytes()
            esp_fs.write_bytes('/EFI/Boot/bootaa64.efi', boot_bytes)
            esp_fs.write_bytes('/EFI/Microsoft/Boot/bootmgfw.efi', boot_bytes)
            # Copy policies, stl, fonts, resources, and relevant MUI locales
            keep_locales = {'en-us', (locale or 'en-US').lower(), 'zh-cn', 'zh-tw'}
            for p in efi_dir.rglob('*'):
                if not p.is_file():
                    continue
                rel = p.relative_to(efi_dir).as_posix()
                top = rel.split('/', 1)[0].lower()
                if '/' in rel and top not in ('cipolicies',) and top not in keep_locales:
                    continue
                esp_fs.write_bytes(f'/EFI/Microsoft/Boot/{rel}', p.read_bytes())
            for sub in ('Fonts', 'Resources'):
                sdir = td_p / sub
                if sdir.is_dir():
                    for p in sdir.rglob('*'):
                        if p.is_file():
                            rel = p.relative_to(sdir).as_posix()
                            esp_fs.write_bytes(f'/EFI/Microsoft/Boot/{sub}/{rel}', p.read_bytes())
            return

    # Fallback (for minimal/custom WIMs): copy boot files from ISO
    efi_boot_entry = iso.lookup('efi/boot/bootaa64.efi')
    if not efi_boot_entry:
        raise RuntimeError('无法从 install.wim 或 ISO 提取 bootaa64.efi')
    boot_bytes = iso.read_entry_bytes(efi_boot_entry)
    esp_fs.write_bytes('/EFI/Boot/bootaa64.efi', boot_bytes)
    esp_fs.write_bytes('/EFI/Microsoft/Boot/bootmgfw.efi', boot_bytes)
    for subdir in ('efi/microsoft/boot/fonts', 'efi/microsoft/boot/resources', 'efi/microsoft/boot/cipolicies'):
        for ent in iso.walk_files(subdir):
            rel_tail = ent.path[len('efi/microsoft/boot/'):]
            esp_fs.write_bytes(f'/EFI/Microsoft/Boot/{rel_tail}', iso.read_entry_bytes(ent))
    for opt_file in ('efi/microsoft/boot/winsipolicy.p7b',):
        opt_ent = iso.lookup(opt_file)
        if opt_ent:
            esp_fs.write_bytes('/EFI/Microsoft/Boot/' + opt_file.rsplit('/', 1)[-1], iso.read_entry_bytes(opt_ent))


def deploy_windows_direct(
    *,
    disk_guid,
    esp_fs,
    esp_part,
    win_target,
    win_fs,
    win_part,
    src_fs,
    src_part,
    iso_path,
    edition_index,
    driver_zip_path='',
    format_win_cb=None,
    inject_drivers=True,
    bypass_nro=True,
    desktop_tools=True,
    progress_cb=None,
    wimlib_bin=None,
):
    """Zero-WinPE direct Windows 11 ARM64 deployment onto target ESP + Windows NTFS partitions."""
    def prog(pct, msg):
        if progress_cb:
            progress_cb(int(pct), msg)

    if src_part['number'] == win_part['number']:
        raise ValueError('免 WinPE 直写部署要求「安装包分区」与「目标 Windows 分区」分开（三分区模式）')

    wimlib = wimlib_bin or find_tool('wimlib-imagex', 'WIMLIB_IMAGEX_BIN')

    prog(2, '正在解析 Windows ISO 目录结构...')
    st = src_fs.stat(iso_path)
    if not st or st.get('is_dir'):
        raise FileNotFoundError(f'找不到 ISO 文件：{iso_path}')
    iso = IsoReader(lambda off, ln: src_fs.read_range(iso_path, off, ln), total_size=st['size'])

    install_entry = iso.lookup('sources/install.wim') or iso.lookup('sources/install.esd')
    bcd_entry = iso.lookup('efi/microsoft/boot/bcd')
    if not (install_entry and bcd_entry):
        raise ValueError('ISO 缺少必需的 sources/install.wim (或 install.esd) 或 efi/microsoft/boot/bcd')

    install_filename = Path(install_entry.path).name.lower()
    wim_info = inspect_wim_header(lambda off, ln: iso.read_entry_range(install_entry, off, ln))
    ed_obj = next((e for e in wim_info['editions'] if e['index'] == int(edition_index)), None)
    locale = (ed_obj or {}).get('language') or 'en-US'

    # Step 1: Quick-format target Windows partition (4K NTFS) for a clean single-pass apply
    if format_win_cb is not None:
        prog(5, f'正在将目标 Windows 分区 #{win_part["number"]} 格式化为 4K NTFS...')
        format_win_cb()

    # Step 2: Stream install.wim / install.esd directly from ISO onto target Windows NTFS partition!
    with tempfile.TemporaryDirectory(prefix='erhai-windeploy-') as td:
        td_p = Path(td)
        if len(install_entry.extents) == 1:
            off, ln = install_entry.extents[0]
            wim_uri = src_fs.wim_slice_uri(iso_path, off, ln)
        else:
            # Rare non-contiguous ISO fallback: extract extents to temp file
            prog(6, f'检测到分段 ISO，正在合并提取 {install_filename}...')
            local_wim = td_p / install_filename
            with open(local_wim, 'wb') as fout:
                for off, ln in install_entry.extents:
                    part_p = td_p / 'part.bin'
                    src_fs.extract_to_local(iso_path, off, ln, part_p)
                    with open(part_p, 'rb') as fin:
                        shutil.copyfileobj(fin, fout, CHUNK_BYTES)
                    part_p.unlink(missing_ok=True)
            wim_uri = str(local_wim)

        prog(8, f'正在直写 {install_filename} (版本 #{edition_index}) 到目标 Windows 分区...')
        _run_wimapply_with_progress(wimlib, wim_uri, edition_index, win_target, prog)

        # Step 3: Unpack driver pack zip (if provided) directly into C:\ErhaiWoA\
        drv_stats = {'inf_count': 0, 'cer_count': 0}
        if driver_zip_path and inject_drivers:
            prog(82, '正在解压硬件驱动包与签名证书...')
            local_drv_dir = td_p / 'ErhaiDrivers'
            drv_stats = extract_driver_zip_to_local(src_fs, driver_zip_path, local_drv_dir)
            prog(85, f'正在写入 C:\\ErhaiWoA（{drv_stats["inf_count"]} 个 INF / {drv_stats["cer_count"]} 个证书）...')
            win_fs.import_local_dir(local_drv_dir, '/ErhaiWoA')

        # Step 4: Install specialize Unattend.xml + SetupComplete.cmd + erhai_setup.cmd
        prog(89, '正在写入首启全自动驱动/证书安装脚本 (Unattend + SetupComplete)...')
        setup_cmd = render_erhai_setup_cmd(
            inject_drivers=bool(inject_drivers and driver_zip_path),
            bypass_nro=bypass_nro,
            desktop_tools=desktop_tools,
        )
        win_fs.write_bytes('/ErhaiWoA/sync_clock.ps1', render_sync_clock_ps1())
        win_fs.write_bytes('/ErhaiWoA/erhai_setup.cmd', setup_cmd)
        win_fs.write_bytes('/Windows/Panther/Unattend.xml', render_unattend_xml())
        win_fs.write_bytes('/Windows/Setup/Scripts/SetupComplete.cmd', setup_cmd)

        # Step 5: Populate target ESP with matching bootmgfw.efi, bootaa64.efi, fonts, CI policies & Direct-Boot BCD
        prog(92, '正在向目标 ESP 写入 Windows 11 UEFI 引导文件与直启 BCD...')
        _extract_boot_files_from_wim(wimlib, wim_uri, edition_index, esp_fs, iso, locale=locale)
        raw_bcd = iso.read_entry_bytes(bcd_entry)
        direct_bcd = build_direct_boot_bcd(
            raw_bcd,
            disk_guid=disk_guid,
            win_part_guid=win_part['unique_guid'],
            timeout_sec=3,
        )
        esp_fs.write_bytes('/EFI/Microsoft/Boot/BCD', direct_bcd)

    prog(100, 'Windows 11 ARM64 已直接写入完成，重启即可进入系统初始化！')
    return {
        'install_filename': install_filename,
        'edition_index': int(edition_index),
        'inf_count': drv_stats['inf_count'],
        'cer_count': drv_stats['cer_count'],
    }
