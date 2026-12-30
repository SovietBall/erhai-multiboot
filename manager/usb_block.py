#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Virtual multi-partition GPT disk over USB CDC-NCM (NBD + iSCSI).

Exposes ONLY user-selected partitions (tail partitions after `macos`, plus an
explicit exemption for `macos_esp`) as a single virtual 4096-byte-sector GPT
disk over TCP on the on-demand USB 3.0 network interface (`172.16.42.1`):

  - NBD (Fixed Newstyle, TCP 10809, export `erhai`):
      Works natively on Linux (`sudo modprobe nbd max_part=16 && sudo qemu-nbd -c /dev/nbd0 nbd://172.16.42.1:10809/erhai`).
  - iSCSI Target (RFC 3720 + SBC-3, TCP 3260, IQN `iqn.2026-12.io.erhai:multiboot`):
      Works natively on Windows 10/11 via built-in iSCSI Initiator (`iscsicpl.exe`) with zero drivers.

Safety guarantees:
  1. Backing file descriptors are opened ONLY for the explicitly approved partitions.
     Android, super, userdata, macos_nvram, and macos (SHNGDATA) are physically unreachable.
  2. The virtual protective MBR and Primary/Backup GPT live solely in RAM; any host writes
     to GPT metadata blocks are absorbed in RAM and NEVER touch the tablet's real GPT.
  3. Active client connections (NBD transmission sessions + iSCSI normal sessions) are
     tracked accurately so the manager refuses to exit while the PC still has the disk mounted.
"""
import fcntl
import hashlib
import os
import socket
import struct
import threading
import uuid
import zlib

BLOCK_SIZE = 4096
NBD_BLOCK_SIZE = 512
PART_ALIGN_BYTES = 1 << 20  # 1 MiB alignment (exact multiple of both 512 B and 4096 B)
GPT_ENTRIES = 128
GPT_ENTRY_SIZE = 128

DEFAULT_NBD_PORT = 10809
DEFAULT_ISCSI_PORT = 3260
DEFAULT_EXPORT_NAME = 'erhai'
DEFAULT_IQN = 'iqn.2026-12.io.erhai:multiboot'

MS_BASIC_GUID = 'EBD0A0A2-B9E5-4433-87C0-68B6B72699C7'
EFI_TYPE_GUID = 'C12A7328-F81F-11D2-BA4B-00A0C93EC93B'

BLKGETSIZE64 = 0x80081272


def _guid_to_mixed_endian(guid_str):
    u = uuid.UUID(guid_str)
    return u.bytes_le


def _det_guid(tag):
    h = bytearray(hashlib.sha256(tag.encode('utf-8')).digest()[:16])
    h[6] = (h[6] & 0x0F) | 0x40
    h[8] = (h[8] & 0x3F) | 0x80
    return str(uuid.UUID(bytes=bytes(h))).upper()


def _detect_fd_size(fd):
    try:
        buf = bytearray(8)
        fcntl.ioctl(fd, BLKGETSIZE64, buf, True)
        sz = struct.unpack('<Q', buf)[0]
        if sz > 0:
            return sz
    except OSError:
        pass
    return os.lseek(fd, 0, os.SEEK_END)


class VirtualGptDisk:
    """In-memory GPT container forwarding partition LBA slices 1:1 to backing fds.

    Supports configurable `block_size` (512 for Linux qemu-nbd so the kernel scans
    /dev/nbd0p* automatically without losetup; 4096 for Windows iSCSI 4Kn disks).
    Multiple VirtualGptDisk views may share open fds via `shared_fds` (owned by one view).
    """

    def __init__(self, exports, block_size=BLOCK_SIZE, shared_fds=None, own_fds=True):
        if not exports:
            raise ValueError('至少选择一个分区才能开启 USB 挂载')
        if block_size not in (512, 4096):
            raise ValueError(f'Unsupported virtual block size: {block_size}')
        self._lock = threading.Lock()
        self.block_size = block_size
        self.gpt_array_blocks = (GPT_ENTRIES * GPT_ENTRY_SIZE) // block_size
        align_blocks = PART_ALIGN_BYTES // block_size
        self.slices = []
        self._fds = []
        self._own_fds = own_fds
        self._closed = False
        self.bytes_read = 0
        self.bytes_written = 0

        cursor_lba = align_blocks  # 1 MiB offset (LBA 2048 @ 512B, LBA 256 @ 4096B)
        try:
            for idx, item in enumerate(exports):
                dev_path = str(item['dev_path'])
                if shared_fds is not None:
                    fd = shared_fds[idx]
                else:
                    fd = os.open(dev_path, os.O_RDWR)
                    self._fds.append(fd)
                raw_size = int(item.get('size_bytes') or 0) or _detect_fd_size(fd)
                # Round down to 4096-byte multiple so both 512B and 4096B views match byte-for-byte
                aligned_size = (raw_size // BLOCK_SIZE) * BLOCK_SIZE
                sectors = aligned_size // block_size
                if sectors <= 0:
                    raise ValueError(f'分区 {item.get("name", dev_path)} 容量无效')
                first_lba = cursor_lba
                last_lba = first_lba + sectors - 1
                type_guid = (item.get('type_guid') or '').strip()
                if not type_guid:
                    type_guid = EFI_TYPE_GUID if item.get('is_esp') else MS_BASIC_GUID
                unique_guid = (item.get('unique_guid') or '').strip() or _det_guid(
                    f'erhai-vpart:{item.get("number", 0)}:{item.get("name", "")}'
                )
                self.slices.append({
                    'number': int(item.get('number', 0)),
                    'name': str(item.get('name') or f'part{item.get("number", 0)}'),
                    'dev_path': dev_path,
                    'fd': fd,
                    'first_lba': first_lba,
                    'last_lba': last_lba,
                    'sectors': sectors,
                    'byte_start': first_lba * block_size,
                    'byte_end': (last_lba + 1) * block_size,
                    'type_guid': type_guid,
                    'unique_guid': unique_guid,
                    'is_esp': bool(item.get('is_esp')),
                })
                cursor_lba = ((last_lba + 1 + align_blocks - 1) // align_blocks) * align_blocks
        except Exception:
            if self._own_fds:
                for fd in self._fds:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
                self._fds.clear()
            raise

        self.total_sectors = cursor_lba + align_blocks
        self.total_bytes = self.total_sectors * block_size
        self.first_usable = 2 + self.gpt_array_blocks
        self.last_usable = self.total_sectors - 2 - self.gpt_array_blocks
        self.disk_guid = _det_guid(
            'erhai-vdisk:' + ','.join(f'{s["number"]}:{s["name"]}:{s["byte_end"] - s["byte_start"]}' for s in self.slices)
        )
        self._meta_blocks = {}
        self._build_virtual_gpt()

    def _build_virtual_gpt(self):
        bs = self.block_size
        # LBA 0: Protective MBR
        mbr = bytearray(bs)
        size_32 = min(0xFFFFFFFF, self.total_sectors - 1)
        struct.pack_into('<B3sB3sII', mbr, 446, 0x00, b'\x00\x02\x00', 0xEE, b'\xFF\xFF\xFF', 1, size_32)
        mbr[510] = 0x55
        mbr[511] = 0xAA
        self._meta_blocks[0] = bytes(mbr)

        # Partition entry array (128 entries * 128 B = 16 KiB)
        arr = bytearray(GPT_ENTRIES * GPT_ENTRY_SIZE)
        for i, sl in enumerate(self.slices[:GPT_ENTRIES]):
            off = i * GPT_ENTRY_SIZE
            arr[off:off + 16] = _guid_to_mixed_endian(sl['type_guid'])
            arr[off + 16:off + 32] = _guid_to_mixed_endian(sl['unique_guid'])
            struct.pack_into('<QQQ', arr, off + 32, sl['first_lba'], sl['last_lba'], 0)
            name_u16 = sl['name'][:36].encode('utf-16le')
            arr[off + 56:off + 56 + len(name_u16)] = name_u16
        entries_crc = zlib.crc32(arr) & 0xFFFFFFFF

        def make_header(my_lba, alt_lba, entry_lba):
            hdr = bytearray(bs)
            struct.pack_into(
                '<8sIIIIQQQQ16sQIII', hdr, 0,
                b'EFI PART', 0x00010000, 92, 0, 0,
                my_lba, alt_lba, self.first_usable, self.last_usable,
                _guid_to_mixed_endian(self.disk_guid),
                entry_lba, GPT_ENTRIES, GPT_ENTRY_SIZE, entries_crc,
            )
            hcrc = zlib.crc32(hdr[:92]) & 0xFFFFFFFF
            struct.pack_into('<I', hdr, 16, hcrc)
            return bytes(hdr)

        # Primary GPT: header at LBA 1, entries at LBA 2..(2 + gpt_array_blocks - 1)
        self._meta_blocks[1] = make_header(1, self.total_sectors - 1, 2)
        for b in range(self.gpt_array_blocks):
            self._meta_blocks[2 + b] = bytes(arr[b * bs:(b + 1) * bs])

        # Backup GPT: entries right before final header at total_sectors - 1
        backup_entry_lba = self.total_sectors - 1 - self.gpt_array_blocks
        for b in range(self.gpt_array_blocks):
            self._meta_blocks[backup_entry_lba + b] = bytes(arr[b * bs:(b + 1) * bs])
        self._meta_blocks[self.total_sectors - 1] = make_header(
            self.total_sectors - 1, 1, backup_entry_lba
        )

    def _find_slice(self, offset):
        for sl in self.slices:
            if sl['byte_start'] <= offset < sl['byte_end']:
                return sl
        return None

    def read(self, offset, length):
        if offset < 0 or length < 0 or offset + length > self.total_bytes:
            raise ValueError(f'Read out of bounds: off={offset} len={length} total={self.total_bytes}')
        if length == 0:
            return b''
        out = bytearray()
        pos = offset
        end = offset + length
        while pos < end:
            sl = self._find_slice(pos)
            if sl is not None:
                take = min(end, sl['byte_end']) - pos
                rel = pos - sl['byte_start']
                chunk = os.pread(sl['fd'], take, rel)
                if len(chunk) < take:
                    chunk += b'\0' * (take - len(chunk))
                out.extend(chunk)
                pos += take
                continue
            # Metadata or gap block
            bs = self.block_size
            lba = pos // bs
            in_blk = pos % bs
            take = min(end - pos, bs - in_blk)
            blk = self._meta_blocks.get(lba)
            if blk is not None:
                out.extend(blk[in_blk:in_blk + take])
            else:
                out.extend(b'\0' * take)
            pos += take
        with self._lock:
            self.bytes_read += length
        return bytes(out)

    def write(self, offset, data):
        length = len(data)
        if offset < 0 or offset + length > self.total_bytes:
            raise ValueError(f'Write out of bounds: off={offset} len={length} total={self.total_bytes}')
        if length == 0:
            return
        mv = memoryview(data)
        pos = offset
        written = 0
        while written < length:
            sl = self._find_slice(pos)
            if sl is not None:
                take = min(length - written, sl['byte_end'] - pos)
                rel = pos - sl['byte_start']
                chunk = mv[written:written + take]
                done = 0
                while done < take:
                    n = os.pwrite(sl['fd'], chunk[done:], rel + done)
                    if n <= 0:
                        raise OSError('short pwrite on backing partition')
                    done += n
                pos += take
                written += take
                continue
            # Absorb any writes to virtual GPT metadata blocks in RAM ONLY (never touches tablet GPT!)
            bs = self.block_size
            lba = pos // bs
            in_blk = pos % bs
            take = min(length - written, bs - in_blk)
            if lba in self._meta_blocks:
                with self._lock:
                    buf = bytearray(self._meta_blocks[lba])
                    buf[in_blk:in_blk + take] = mv[written:written + take]
                    self._meta_blocks[lba] = bytes(buf)
            pos += take
            written += take
        with self._lock:
            self.bytes_written += length

    def flush(self):
        fds = [s['fd'] for s in self.slices]
        for fd in fds:
            try:
                os.fsync(fd)
            except OSError:
                pass

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            fds = list(self._fds)
            self._fds.clear()
        if not self._own_fds:
            return
        for fd in fds:
            try:
                os.fsync(fd)
            except OSError:
                pass
            try:
                os.close(fd)
            except OSError:
                pass


# ---------------------------------------------------------------------------
# NBD Server (Fixed Newstyle Protocol — Linux qemu-nbd / nbd-client)
# ---------------------------------------------------------------------------

NBD_MAGIC = b'NBDMAGIC'
NBD_IHAVEOPT = b'IHAVEOPT'
NBD_REPLY_MAGIC = 0x3E889045565A9
NBD_REQUEST_MAGIC = 0x25609513
NBD_SIMPLE_REPLY_MAGIC = 0x67446698

NBD_FLAG_FIXED_NEWSTYLE = 1 << 0
NBD_FLAG_NO_ZEROES = 1 << 1
NBD_FLAG_C_NO_ZEROES = 1 << 1

NBD_FLAG_HAS_FLAGS = 1 << 0
NBD_FLAG_SEND_FLUSH = 1 << 2
NBD_FLAG_SEND_FUA = 1 << 3

NBD_OPT_EXPORT_NAME = 1
NBD_OPT_ABORT = 2
NBD_OPT_LIST = 3
NBD_OPT_INFO = 6
NBD_OPT_GO = 7

NBD_REP_ACK = 1
NBD_REP_SERVER = 2
NBD_REP_INFO = 3
NBD_REP_ERR_UNSUP = (1 << 31) | 1
NBD_REP_ERR_UNKNOWN = (1 << 31) | 6

NBD_INFO_EXPORT = 0
NBD_INFO_BLOCK_SIZE = 3

NBD_CMD_READ = 0
NBD_CMD_WRITE = 1
NBD_CMD_DISC = 2
NBD_CMD_FLUSH = 3
NBD_CMD_FLAG_FUA = 1 << 0


def _recv_exact(sock, n):
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise EOFError('socket closed')
        buf.extend(chunk)
    return bytes(buf)


class NbdServer:
    """Minimal multi-client Fixed Newstyle NBD server exposing VirtualGptDisk."""

    def __init__(self, vdisk, export_name=DEFAULT_EXPORT_NAME, bind_host='0.0.0.0',
                 port=DEFAULT_NBD_PORT, on_clients_change=None):
        self.vdisk = vdisk
        self.export_name = export_name
        self.bind_host = bind_host
        self.port = port
        self.on_clients_change = on_clients_change
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._sock = None
        self._thread = None
        self._client_socks = set()
        self._client_threads = []
        self.active_clients = 0

    def start(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((self.bind_host, self.port))
        self.port = sock.getsockname()[1]
        sock.listen(8)
        sock.settimeout(0.5)
        self._sock = sock
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()

    def stop(self, force=False):
        self._stop.set()
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if force:
            with self._lock:
                socks = list(self._client_socks)
            for cs in socks:
                try:
                    cs.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                try:
                    cs.close()
                except OSError:
                    pass
        if self._thread:
            self._thread.join(timeout=2.0)
            self._thread = None
        for t in list(self._client_threads):
            t.join(timeout=1.5)
        self._client_threads.clear()

    def _accept_loop(self):
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass
            t = threading.Thread(target=self._handle_client, args=(conn,), daemon=True)
            self._client_threads.append(t)
            t.start()

    def _set_active(self, delta):
        with self._lock:
            self.active_clients = max(0, self.active_clients + delta)
        if self.on_clients_change:
            self.on_clients_change()

    def _send_opt_reply(self, conn, opt, rep_type, payload=b''):
        conn.sendall(struct.pack('>QIII', NBD_REPLY_MAGIC, opt, rep_type, len(payload)) + payload)

    def _handle_client(self, conn):
        with self._lock:
            self._client_socks.add(conn)
        in_tx = False
        trans_flags = NBD_FLAG_HAS_FLAGS | NBD_FLAG_SEND_FLUSH | NBD_FLAG_SEND_FUA
        try:
            # 1. Fixed Newstyle greeting
            conn.sendall(NBD_MAGIC + NBD_IHAVEOPT + struct.pack('>H', NBD_FLAG_FIXED_NEWSTYLE | NBD_FLAG_NO_ZEROES))
            client_flags = struct.unpack('>I', _recv_exact(conn, 4))[0]
            no_zeroes = bool(client_flags & NBD_FLAG_C_NO_ZEROES)

            # 2. Option haggling
            while not self._stop.is_set():
                magic = _recv_exact(conn, 8)
                if magic != NBD_IHAVEOPT:
                    return
                opt, opt_len = struct.unpack('>II', _recv_exact(conn, 8))
                opt_data = _recv_exact(conn, opt_len) if opt_len else b''

                if opt == NBD_OPT_EXPORT_NAME:
                    name = opt_data.decode('utf-8', errors='replace')
                    if name and name != self.export_name:
                        return
                    hdr = struct.pack('>QH', self.vdisk.total_bytes, trans_flags)
                    if not no_zeroes:
                        hdr += b'\0' * 124
                    conn.sendall(hdr)
                    break
                elif opt == NBD_OPT_ABORT:
                    self._send_opt_reply(conn, opt, NBD_REP_ACK)
                    return
                elif opt == NBD_OPT_LIST:
                    nb = self.export_name.encode('utf-8')
                    self._send_opt_reply(conn, opt, NBD_REP_SERVER, struct.pack('>I', len(nb)) + nb)
                    self._send_opt_reply(conn, opt, NBD_REP_ACK)
                elif opt in (NBD_OPT_INFO, NBD_OPT_GO):
                    if len(opt_data) < 6:
                        self._send_opt_reply(conn, opt, NBD_REP_ERR_UNSUP)
                        continue
                    nlen = struct.unpack_from('>I', opt_data, 0)[0]
                    name = opt_data[4:4 + nlen].decode('utf-8', errors='replace')
                    if name and name != self.export_name:
                        self._send_opt_reply(conn, opt, NBD_REP_ERR_UNKNOWN)
                        continue
                    self._send_opt_reply(
                        conn, opt, NBD_REP_INFO,
                        struct.pack('>HQH', NBD_INFO_EXPORT, self.vdisk.total_bytes, trans_flags),
                    )
                    self._send_opt_reply(
                        conn, opt, NBD_REP_INFO,
                        struct.pack('>HIII', NBD_INFO_BLOCK_SIZE, self.vdisk.block_size, BLOCK_SIZE, 4 * 1024 * 1024),
                    )
                    if opt == NBD_OPT_GO:
                        in_tx = True
                        self._set_active(+1)
                    self._send_opt_reply(conn, opt, NBD_REP_ACK)
                    if opt == NBD_OPT_GO:
                        break
                else:
                    self._send_opt_reply(conn, opt, NBD_REP_ERR_UNSUP)

            # 3. Transmission phase
            if not in_tx:
                in_tx = True
                self._set_active(+1)
            while not self._stop.is_set():
                hdr = _recv_exact(conn, 28)
                magic, flags, cmd, handle, offset, length = struct.unpack('>IHHQQI', hdr)
                if magic != NBD_REQUEST_MAGIC:
                    break
                if cmd == NBD_CMD_READ:
                    try:
                        data = self.vdisk.read(offset, length)
                        conn.sendall(struct.pack('>IIQ', NBD_SIMPLE_REPLY_MAGIC, 0, handle) + data)
                    except Exception:
                        conn.sendall(struct.pack('>IIQ', NBD_SIMPLE_REPLY_MAGIC, 5, handle))
                elif cmd == NBD_CMD_WRITE:
                    data = _recv_exact(conn, length) if length else b''
                    try:
                        self.vdisk.write(offset, data)
                        if flags & NBD_CMD_FLAG_FUA:
                            self.vdisk.flush()
                        conn.sendall(struct.pack('>IIQ', NBD_SIMPLE_REPLY_MAGIC, 0, handle))
                    except Exception:
                        conn.sendall(struct.pack('>IIQ', NBD_SIMPLE_REPLY_MAGIC, 5, handle))
                elif cmd == NBD_CMD_FLUSH:
                    self.vdisk.flush()
                    conn.sendall(struct.pack('>IIQ', NBD_SIMPLE_REPLY_MAGIC, 0, handle))
                elif cmd == NBD_CMD_DISC:
                    self.vdisk.flush()
                    break
                else:
                    conn.sendall(struct.pack('>IIQ', NBD_SIMPLE_REPLY_MAGIC, 22, handle))
        except (EOFError, OSError):
            pass
        finally:
            if in_tx:
                self.vdisk.flush()
                self._set_active(-1)
            with self._lock:
                self._client_socks.discard(conn)
            try:
                conn.close()
            except OSError:
                pass


# ---------------------------------------------------------------------------
# iSCSI Target (RFC 3720 + SBC-3 — Native Windows 10/11 iSCSI Initiator)
# ---------------------------------------------------------------------------

ISCSI_OP_NOP_OUT = 0x00
ISCSI_OP_SCSI_CMD = 0x01
ISCSI_OP_LOGIN_REQ = 0x03
ISCSI_OP_TEXT_REQ = 0x04
ISCSI_OP_DATA_OUT = 0x05
ISCSI_OP_LOGOUT_REQ = 0x06

ISCSI_OP_NOP_IN = 0x20
ISCSI_OP_SCSI_RESP = 0x21
ISCSI_OP_LOGIN_RESP = 0x23
ISCSI_OP_TEXT_RESP = 0x24
ISCSI_OP_DATA_IN = 0x25
ISCSI_OP_LOGOUT_RESP = 0x26
ISCSI_OP_R2T = 0x31


def _parse_kv(data):
    out = {}
    for item in data.split(b'\0'):
        if b'=' in item:
            k, v = item.split(b'=', 1)
            out[k.decode('ascii', errors='replace')] = v.decode('ascii', errors='replace')
    return out


def _encode_kv(pairs):
    return b''.join(f'{k}={v}\0'.encode('ascii') for k, v in pairs)


def _scsi_sense_payload(sense_key, asc, ascq=0):
    sense = bytearray(18)
    sense[0] = 0x70
    sense[2] = sense_key & 0x0F
    sense[7] = 10
    sense[12] = asc
    sense[13] = ascq
    return struct.pack('>H', len(sense)) + bytes(sense)


class IscsiServer:
    """Minimal RFC 3720 iSCSI Target (Discovery + Normal SBC-3 LUN 0)."""

    def __init__(self, vdisk, iqn=DEFAULT_IQN, portal_ip='172.16.42.1',
                 bind_host='0.0.0.0', port=DEFAULT_ISCSI_PORT, on_clients_change=None):
        self.vdisk = vdisk
        self.iqn = iqn
        self.portal_ip = portal_ip
        self.bind_host = bind_host
        self.port = port
        self.on_clients_change = on_clients_change
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._sock = None
        self._thread = None
        self._client_socks = set()
        self._client_threads = []
        self._next_tsih = 1
        self.active_clients = 0

    def start(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((self.bind_host, self.port))
        self.port = sock.getsockname()[1]
        sock.listen(8)
        sock.settimeout(0.5)
        self._sock = sock
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()

    def stop(self, force=False):
        self._stop.set()
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if force:
            with self._lock:
                socks = list(self._client_socks)
            for cs in socks:
                try:
                    cs.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                try:
                    cs.close()
                except OSError:
                    pass
        if self._thread:
            self._thread.join(timeout=2.0)
            self._thread = None
        for t in list(self._client_threads):
            t.join(timeout=1.5)
        self._client_threads.clear()

    def _accept_loop(self):
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass
            t = threading.Thread(target=self._handle_client, args=(conn,), daemon=True)
            self._client_threads.append(t)
            t.start()

    def _set_active(self, delta):
        with self._lock:
            self.active_clients = max(0, self.active_clients + delta)
        if self.on_clients_change:
            self.on_clients_change()

    def _recv_pdu(self, conn):
        bhs = _recv_exact(conn, 48)
        dsl = (bhs[5] << 16) | (bhs[6] << 8) | bhs[7]
        padded = (dsl + 3) & ~3
        data = _recv_exact(conn, padded)[:dsl] if padded else b''
        return bhs, data

    def _send_pdu(self, conn, bhs, data=b''):
        bhs = bytearray(bhs)
        dsl = len(data)
        bhs[5] = (dsl >> 16) & 0xFF
        bhs[6] = (dsl >> 8) & 0xFF
        bhs[7] = dsl & 0xFF
        pad = (-dsl) & 3
        conn.sendall(bytes(bhs) + data + (b'\0' * pad))

    def _handle_client(self, conn):
        with self._lock:
            self._client_socks.add(conn)
            tsih = self._next_tsih
            self._next_tsih = (self._next_tsih % 0xFFFE) + 1

        stat_sn = 0
        exp_cmd_sn = 0
        session_type = 'Normal'
        max_recv_dsl = 262144
        logged_normal = False
        sent_tpgt = False
        sent_mrdsl = False
        pending_writes = {}  # ttt -> dict(itt, lba, total_len, buf, received, data_sn)
        next_ttt = 1

        def next_stat():
            nonlocal stat_sn
            v = stat_sn
            stat_sn = (stat_sn + 1) & 0xFFFFFFFF
            return v

        def send_scsi_resp(itt, status=0, sense=b'', residual=0, underflow=False):
            bhs = bytearray(48)
            bhs[0] = ISCSI_OP_SCSI_RESP
            flags = 0x80
            if underflow and residual > 0:
                flags |= 0x02
            bhs[1] = flags
            bhs[2] = 0x00  # Command Completed at Target
            bhs[3] = status
            struct.pack_into('>IIIIII', bhs, 16, itt, 0, next_stat(), exp_cmd_sn, (exp_cmd_sn + 32) & 0xFFFFFFFF, 0)
            struct.pack_into('>I', bhs, 44, residual)
            self._send_pdu(conn, bhs, sense)

        def send_data_in(itt, payload, expected_len):
            actual = payload[:expected_len] if expected_len < len(payload) else payload
            underflow = len(actual) < expected_len
            residual = (expected_len - len(actual)) if underflow else 0
            if not actual:
                send_scsi_resp(itt, status=0, residual=residual, underflow=underflow)
                return
            off = 0
            dsn = 0
            total = len(actual)
            while off < total:
                chunk = actual[off:off + max_recv_dsl]
                last = (off + len(chunk) >= total)
                bhs = bytearray(48)
                bhs[0] = ISCSI_OP_DATA_IN
                flags = 0
                if last:
                    flags |= 0x81  # F | S (includes SCSI status)
                    if underflow:
                        flags |= 0x02
                bhs[1] = flags
                bhs[3] = 0x00  # GOOD
                struct.pack_into('>II', bhs, 16, itt, 0xFFFFFFFF)
                st = next_stat() if last else stat_sn
                struct.pack_into('>IIIIII', bhs, 24, st, exp_cmd_sn, (exp_cmd_sn + 32) & 0xFFFFFFFF, dsn, off, residual if last else 0)
                self._send_pdu(conn, bhs, chunk)
                off += len(chunk)
                dsn += 1

        try:
            while not self._stop.is_set():
                bhs, data = self._recv_pdu(conn)
                op = bhs[0] & 0x3F
                imm = bool(bhs[0] & 0x40)
                itt = struct.unpack_from('>I', bhs, 16)[0]
                cmd_sn = struct.unpack_from('>I', bhs, 24)[0]
                if op == ISCSI_OP_LOGIN_REQ:
                    # RFC 3720 Section 10.12: Login Request does NOT advance ExpCmdSN
                    exp_cmd_sn = cmd_sn
                elif not imm and op != ISCSI_OP_DATA_OUT:
                    exp_cmd_sn = (cmd_sn + 1) & 0xFFFFFFFF

                if op == ISCSI_OP_LOGIN_REQ:
                    flags = bhs[1]
                    transit = bool(flags & 0x80)
                    csg = (flags >> 2) & 0x03
                    nsg = flags & 0x03
                    kv = _parse_kv(data)
                    if 'SessionType' in kv:
                        session_type = kv['SessionType']
                    if 'MaxRecvDataSegmentLength' in kv:
                        try:
                            max_recv_dsl = max(8192, min(262144, int(kv['MaxRecvDataSegmentLength'])))
                        except ValueError:
                            pass

                    resp_pairs = []
                    out_nsg = nsg if transit else csg
                    if not sent_tpgt:
                        resp_pairs.append(('TargetPortalGroupTag', '1'))
                        sent_tpgt = True

                    if csg == 0:
                        if 'AuthMethod' in kv:
                            resp_pairs.append(('AuthMethod', 'None'))
                    elif csg == 1:
                        # RFC 3720 Section 12.1: ONLY reply to offered keys, and NEVER send
                        # Normal-session-only keys (InitialR2T, FirstBurstLength, etc.) during Discovery!
                        disc_defaults = [
                            ('HeaderDigest', 'None'),
                            ('DataDigest', 'None'),
                            ('DefaultTime2Wait', '2'),
                            ('DefaultTime2Retain', '0'),
                            ('ErrorRecoveryLevel', '0'),
                            ('IFMarker', 'No'),
                            ('OFMarker', 'No'),
                        ]
                        for k, v in disc_defaults:
                            if k in kv:
                                resp_pairs.append((k, v))
                        if not sent_mrdsl:
                            resp_pairs.append(('MaxRecvDataSegmentLength', '262144'))
                            sent_mrdsl = True
                        if session_type != 'Discovery':
                            def _min_int(key, cap):
                                try:
                                    return str(max(4096, min(cap, int(kv[key]))))
                                except (KeyError, ValueError):
                                    return str(cap)
                            norm_keys = [
                                ('InitialR2T', 'Yes'),
                                ('ImmediateData', 'Yes'),
                                ('FirstBurstLength', _min_int('FirstBurstLength', 65536)),
                                ('MaxBurstLength', _min_int('MaxBurstLength', 262144)),
                                ('MaxConnections', '1'),
                                ('MaxOutstandingR2T', '1'),
                                ('DataPDUInOrder', 'Yes'),
                                ('DataSequenceInOrder', 'Yes'),
                            ]
                            for k, v in norm_keys:
                                if k in kv:
                                    resp_pairs.append((k, v))

                    rbhs = bytearray(48)
                    rbhs[0] = ISCSI_OP_LOGIN_RESP
                    rbhs[1] = (0x80 if transit else 0) | ((csg & 3) << 2) | (out_nsg & 3)
                    rbhs[8:14] = bhs[8:14]  # ISID
                    if transit and out_nsg == 3:
                        struct.pack_into('>H', rbhs, 14, tsih)
                    struct.pack_into('>IIII', rbhs, 16, itt, 0, next_stat(), exp_cmd_sn)
                    struct.pack_into('>I', rbhs, 32, (exp_cmd_sn + 32) & 0xFFFFFFFF)
                    self._send_pdu(conn, rbhs, _encode_kv(resp_pairs))

                    if transit and out_nsg == 3 and session_type != 'Discovery' and not logged_normal:
                        logged_normal = True
                        self._set_active(+1)

                elif op == ISCSI_OP_TEXT_REQ:
                    kv = _parse_kv(data)
                    resp_pairs = []
                    if 'SendTargets' in kv:
                        addr = self.portal_ip
                        try:
                            local_ip = conn.getsockname()[0]
                            if local_ip and local_ip != '0.0.0.0':
                                addr = local_ip
                        except OSError:
                            pass
                        resp_pairs.append(('TargetName', self.iqn))
                        resp_pairs.append(('TargetAddress', f'{addr}:{self.port},1'))
                    rbhs = bytearray(48)
                    rbhs[0] = ISCSI_OP_TEXT_RESP
                    rbhs[1] = 0x80  # Final
                    struct.pack_into('>IIIII', rbhs, 16, itt, 0xFFFFFFFF, next_stat(), exp_cmd_sn, (exp_cmd_sn + 32) & 0xFFFFFFFF)
                    self._send_pdu(conn, rbhs, _encode_kv(resp_pairs))

                elif op == ISCSI_OP_NOP_OUT:
                    rbhs = bytearray(48)
                    rbhs[0] = ISCSI_OP_NOP_IN
                    rbhs[1] = 0x80
                    rbhs[8:16] = bhs[8:16]
                    struct.pack_into('>IIIII', rbhs, 16, itt, 0xFFFFFFFF, next_stat(), exp_cmd_sn, (exp_cmd_sn + 32) & 0xFFFFFFFF)
                    self._send_pdu(conn, rbhs, data)

                elif op == ISCSI_OP_LOGOUT_REQ:
                    self.vdisk.flush()
                    rbhs = bytearray(48)
                    rbhs[0] = ISCSI_OP_LOGOUT_RESP
                    rbhs[1] = 0x80
                    rbhs[2] = 0x00  # closed successfully
                    struct.pack_into('>IIIII', rbhs, 16, itt, 0, next_stat(), exp_cmd_sn, (exp_cmd_sn + 32) & 0xFFFFFFFF)
                    self._send_pdu(conn, rbhs)
                    break

                elif op == ISCSI_OP_DATA_OUT:
                    ttt = struct.unpack_from('>I', bhs, 20)[0]
                    buf_off = struct.unpack_from('>I', bhs, 40)[0]
                    pw = pending_writes.get(ttt)
                    if not pw:
                        continue
                    pw['buf'][buf_off:buf_off + len(data)] = data
                    pw['received'] += len(data)
                    if pw['received'] >= pw['total_len']:
                        pending_writes.pop(ttt, None)
                        try:
                            self.vdisk.write(pw['lba'] * BLOCK_SIZE, pw['buf'])
                            send_scsi_resp(pw['itt'], status=0)
                        except Exception:
                            send_scsi_resp(pw['itt'], status=0x02, sense=_scsi_sense_payload(0x03, 0x0C, 0x00))
                    elif bool(bhs[1] & 0x80):
                        # Request next burst via R2T
                        rem = pw['total_len'] - pw['received']
                        want = min(rem, 262144)
                        pw['r2t_sn'] += 1
                        r2t = bytearray(48)
                        r2t[0] = ISCSI_OP_R2T
                        r2t[1] = 0x80
                        struct.pack_into('>IIIIIII', r2t, 16, pw['itt'], ttt, stat_sn, exp_cmd_sn, (exp_cmd_sn + 32) & 0xFFFFFFFF, pw['r2t_sn'], pw['received'])
                        struct.pack_into('>I', r2t, 44, want)
                        self._send_pdu(conn, r2t)

                elif op == ISCSI_OP_SCSI_CMD:
                    lun = struct.unpack_from('>H', bhs, 8)[0]
                    exp_len = struct.unpack_from('>I', bhs, 20)[0]
                    cdb = bhs[32:48]
                    sc_op = cdb[0]

                    if lun != 0 and sc_op not in (0x12, 0xA0, 0x03):
                        send_scsi_resp(itt, status=0x02, sense=_scsi_sense_payload(0x05, 0x25, 0x00))
                        continue

                    if sc_op == 0x00:  # TEST UNIT READY
                        send_scsi_resp(itt, status=0)

                    elif sc_op == 0x03:  # REQUEST SENSE
                        sense = bytearray(18)
                        sense[0] = 0x70
                        sense[7] = 10
                        send_data_in(itt, bytes(sense), exp_len)

                    elif sc_op == 0xA0:  # REPORT LUNS
                        # 1 LUN (LUN 0): list length = 8 bytes + 4 reserved + 8-byte LUN 0
                        payload = struct.pack('>IIQ', 8, 0, 0)
                        send_data_in(itt, payload, exp_len)

                    elif sc_op == 0x12:  # INQUIRY
                        evpd = cdb[1] & 0x01
                        page = cdb[2]
                        if not evpd:
                            inq = bytearray(36)
                            inq[0] = 0x00 if lun == 0 else 0x7F  # Direct-access block device
                            inq[2] = 0x05  # SPC-3
                            inq[3] = 0x02  # Response data format 2
                            inq[4] = 31    # Additional length
                            inq[8:16] = b'ERHAI   '
                            inq[16:32] = b'MultiBoot Disk  '
                            inq[32:36] = b'0001'
                            send_data_in(itt, bytes(inq), exp_len)
                        elif page == 0x00:  # Supported VPD pages
                            pages = bytes([0x00, 0x80, 0x83, 0xB0])
                            send_data_in(itt, struct.pack('>BBH', 0x00, 0x00, len(pages)) + pages, exp_len)
                        elif page == 0x80:  # Unit Serial Number
                            ser = self.vdisk.disk_guid.replace('-', '')[:16].encode('ascii')
                            send_data_in(itt, struct.pack('>BBH', 0x00, 0x80, len(ser)) + ser, exp_len)
                        elif page == 0x83:  # Device Identification
                            t10 = b'ERHAI   ' + self.vdisk.disk_guid.replace('-', '')[:16].encode('ascii')
                            desc1 = struct.pack('>BBBB', 0x02, 0x01, 0x00, len(t10)) + t10
                            iqn_b = self.iqn.encode('ascii')
                            iqn_pad = iqn_b + b'\0' * (((len(iqn_b) + 3) & ~3) - len(iqn_b))
                            desc2 = struct.pack('>BBBB', 0x03, 0x28, 0x00, len(iqn_pad)) + iqn_pad
                            descs = desc1 + desc2
                            send_data_in(itt, struct.pack('>BBH', 0x00, 0x83, len(descs)) + descs, exp_len)
                        elif page == 0xB0:  # Block Limits VPD
                            vpd = bytearray(64)
                            vpd[1] = 0xB0
                            struct.pack_into('>H', vpd, 2, 60)
                            struct.pack_into('>H', vpd, 6, 1)      # Optimal transfer granularity = 1 block (4K)
                            struct.pack_into('>I', vpd, 8, 1024)   # Max transfer length = 4 MiB
                            struct.pack_into('>I', vpd, 12, 64)    # Optimal transfer length = 256 KiB
                            send_data_in(itt, bytes(vpd), exp_len)
                        else:
                            send_scsi_resp(itt, status=0x02, sense=_scsi_sense_payload(0x05, 0x24, 0x00))

                    elif sc_op == 0x25:  # READ CAPACITY (10)
                        last_lba = min(0xFFFFFFFF, self.vdisk.total_sectors - 1)
                        send_data_in(itt, struct.pack('>II', last_lba, BLOCK_SIZE), exp_len)

                    elif sc_op == 0x9E and (cdb[1] & 0x1F) == 0x10:  # READ CAPACITY (16)
                        rc16 = bytearray(32)
                        struct.pack_into('>QI', rc16, 0, self.vdisk.total_sectors - 1, BLOCK_SIZE)
                        send_data_in(itt, bytes(rc16), exp_len)

                    elif sc_op in (0x1A, 0x5A):  # MODE SENSE (6) / (10)
                        pc_page = cdb[2] & 0x3F
                        body = b''
                        if pc_page in (0x08, 0x3F):  # Caching mode page
                            cpage = bytearray(20)
                            cpage[0] = 0x08
                            cpage[1] = 18
                            cpage[2] = 0x04  # WCE=1
                            body += bytes(cpage)
                        if sc_op == 0x1A:
                            hdr = struct.pack('>BBBB', 3 + len(body), 0, 0, 0)
                        else:
                            hdr = struct.pack('>HBBHH', 6 + len(body), 0, 0, 0, 0)
                        send_data_in(itt, hdr + body, exp_len)

                    elif sc_op in (0x28, 0x88):  # READ (10) / READ (16)
                        if sc_op == 0x28:
                            lba, blocks = struct.unpack_from('>IH', cdb, 2)
                            blocks = struct.unpack_from('>H', cdb, 7)[0]
                        else:
                            lba, blocks = struct.unpack_from('>QI', cdb, 2)
                        try:
                            payload = self.vdisk.read(lba * BLOCK_SIZE, blocks * BLOCK_SIZE)
                            send_data_in(itt, payload, exp_len)
                        except Exception:
                            send_scsi_resp(itt, status=0x02, sense=_scsi_sense_payload(0x05, 0x21, 0x00))

                    elif sc_op in (0x2A, 0x8A):  # WRITE (10) / WRITE (16)
                        if sc_op == 0x2A:
                            lba = struct.unpack_from('>I', cdb, 2)[0]
                            blocks = struct.unpack_from('>H', cdb, 7)[0]
                        else:
                            lba, blocks = struct.unpack_from('>QI', cdb, 2)
                        total_len = blocks * BLOCK_SIZE
                        if total_len == 0:
                            send_scsi_resp(itt, status=0)
                        elif len(data) >= total_len:
                            try:
                                self.vdisk.write(lba * BLOCK_SIZE, data[:total_len])
                                send_scsi_resp(itt, status=0)
                            except Exception:
                                send_scsi_resp(itt, status=0x02, sense=_scsi_sense_payload(0x03, 0x0C, 0x00))
                        else:
                            buf = bytearray(total_len)
                            buf[:len(data)] = data
                            ttt = next_ttt
                            next_ttt = (next_ttt % 0x7FFFFFFE) + 1
                            pending_writes[ttt] = {
                                'itt': itt, 'lba': lba, 'total_len': total_len,
                                'buf': buf, 'received': len(data), 'r2t_sn': 0,
                            }
                            want = min(total_len - len(data), 262144)
                            r2t = bytearray(48)
                            r2t[0] = ISCSI_OP_R2T
                            r2t[1] = 0x80
                            struct.pack_into(
                                '>IIIIIII', r2t, 16,
                                itt, ttt, stat_sn, exp_cmd_sn, (exp_cmd_sn + 32) & 0xFFFFFFFF, 0, len(data),
                            )
                            struct.pack_into('>I', r2t, 44, want)
                            self._send_pdu(conn, r2t)

                    elif sc_op in (0x35, 0x91):  # SYNCHRONIZE CACHE (10) / (16)
                        self.vdisk.flush()
                        send_scsi_resp(itt, status=0)

                    elif sc_op in (0x1E, 0x1B, 0x2F):  # PREVENT ALLOW / START STOP / VERIFY
                        send_scsi_resp(itt, status=0)

                    else:
                        send_scsi_resp(itt, status=0x02, sense=_scsi_sense_payload(0x05, 0x20, 0x00))

                else:
                    break
        except (EOFError, OSError):
            pass
        finally:
            if logged_normal:
                self.vdisk.flush()
                self._set_active(-1)
            with self._lock:
                self._client_socks.discard(conn)
            try:
                conn.close()
            except OSError:
                pass


class UsbBlockExport:
    """Combined controller serving VirtualGptDisk simultaneously over NBD and iSCSI."""

    def __init__(self, exports, bind_host='0.0.0.0', portal_ip='172.16.42.1',
                 nbd_port=DEFAULT_NBD_PORT, iscsi_port=DEFAULT_ISCSI_PORT,
                 export_name=DEFAULT_EXPORT_NAME, iqn=DEFAULT_IQN, on_change=None):
        # Primary 4096B-sector view (for Windows iSCSI 4Kn) owns the backing fds;
        # Secondary 512B-sector view (for Linux qemu-nbd) shares those exact fds so
        # `sudo qemu-nbd -f raw -c /dev/nbd0` auto-scans /dev/nbd0p* without losetup!
        self.vdisk = VirtualGptDisk(exports, block_size=BLOCK_SIZE, own_fds=True)
        try:
            self.vdisk_nbd = VirtualGptDisk(
                exports, block_size=NBD_BLOCK_SIZE,
                shared_fds=[s['fd'] for s in self.vdisk.slices], own_fds=False,
            )
        except Exception:
            self.vdisk.close()
            raise
        self.portal_ip = portal_ip
        self.export_name = export_name
        self.iqn = iqn
        self.on_change = on_change
        self.nbd = NbdServer(self.vdisk_nbd, export_name=export_name, bind_host=bind_host,
                             port=nbd_port, on_clients_change=self._notify)
        self.iscsi = IscsiServer(self.vdisk, iqn=iqn, portal_ip=portal_ip,
                                 bind_host=bind_host, port=iscsi_port, on_clients_change=self._notify)
        self.exports_meta = [
            {
                'number': s['number'],
                'name': s['name'],
                'size_bytes': s['byte_end'] - s['byte_start'],
                'is_esp': s['is_esp'],
            }
            for s in self.vdisk.slices
        ]

    def _notify(self):
        if self.on_change:
            try:
                self.on_change()
            except Exception:
                pass

    def start(self):
        try:
            self.nbd.start()
            self.iscsi.start()
        except Exception:
            self.stop(force=True)
            raise

    @property
    def active_clients(self):
        return self.nbd.active_clients + self.iscsi.active_clients

    def status(self):
        return {
            'active': True,
            'portal_ip': self.portal_ip,
            'nbd_port': self.nbd.port,
            'nbd_url': f'nbd://{self.portal_ip}:{self.nbd.port}/{self.export_name}',
            'iscsi_port': self.iscsi.port,
            'iscsi_iqn': self.iqn,
            'active_clients': self.active_clients,
            'nbd_clients': self.nbd.active_clients,
            'iscsi_clients': self.iscsi.active_clients,
            'bytes_read': self.vdisk.bytes_read + self.vdisk_nbd.bytes_read,
            'bytes_written': self.vdisk.bytes_written + self.vdisk_nbd.bytes_written,
            'total_bytes': self.vdisk.total_bytes,
            'partitions': self.exports_meta,
        }

    def stop(self, force=False):
        if self.active_clients > 0 and not force:
            raise RuntimeError('仍有电脑连接挂载中，请先在电脑端安全弹出并断开连接！')
        self.nbd.stop(force=force)
        self.iscsi.stop(force=force)
        self.vdisk.close()
