#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Unit, integration, and headless LVGL UI tests for Erhai MultiBoot Manager v0.2.0."""
import io
import json
import lzma
import os
from pathlib import Path
import runpy
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zlib

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'manager'))
import usb_web  # noqa: E402
import usb_block  # noqa: E402
import mb_server  # noqa: E402
import part_mgr  # noqa: E402
import win_deploy  # noqa: E402

SAMPLE_TOML = """# SPDX-License-Identifier: BSD-2-Clause-Patent
version = 1

[boot]
default = "macos"
timeout = 3
fallback_timeout = 15
connect_all = true

[ui]
title = "OnePlus Pad 2 Pro"
console = "graphics"
layout = "auto"

[[entry]]
id = "macos"
title = "macOS"
type = "xnu"
path = "/EFI/DARWIN/BOOT.BIN"

[[entry]]
id = "android"
title = "Android"
type = "action"
action = "android"

[[entry]]
id = "reset"
title = "Restart"
type = "action"
action = "reset"

[[entry]]
id = "shutdown"
title = "Power off"
type = "action"
action = "shutdown"

[[entry]]
id = "fastboot"
title = "Fastboot"
type = "action"
action = "fastboot"

[[entry]]
id = "installer"
title = "Install and update"
type = "linux"
path = "/EFI/erhai-installer/1.0.1/Image"
initrd = "/EFI/erhai-installer/1.0.1/initramfs.img"
dtb = "/EFI/erhai-installer/1.0.1/erhai.dtb"
args_file = "/EFI/erhai-installer/1.0.1/cmdline"
"""


def write_png_from_ppm(ppm_path, png_path, scale=3):
    data = Path(ppm_path).read_bytes()
    assert data.startswith(b'P6\n')
    idx = 3
    nl1 = data.index(b'\n', idx)
    w, h = map(int, data[idx:nl1].split())
    nl2 = data.index(b'\n', nl1 + 1)
    rgb = data[nl2 + 1:]
    nw, nh = w // scale, h // scale
    rows = bytearray()
    for y in range(nh):
        rows.append(0)
        sy = y * scale * w * 3
        for x in range(nw):
            off = sy + x * scale * 3
            rows.extend(rgb[off:off + 3])

    def chunk(tag, payload):
        return struct.pack('>I', len(payload)) + tag + payload + struct.pack('>I', zlib.crc32(tag + payload) & 0xFFFFFFFF)

    ihdr = struct.pack('>IIBBBBB', nw, nh, 8, 2, 0, 0, 0)
    png = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', ihdr) + chunk(b'IDAT', zlib.compress(bytes(rows), 6)) + chunk(b'IEND', b'')
    Path(png_path).write_bytes(png)


def ensure_font():
    cached = ROOT / 'out/ui/NotoSansCJKsc-Regular.otf'
    if cached.is_file():
        return cached
    initrd = ROOT / 'out/esp-manager/initramfs.img'
    if not initrd.is_file():
        return None
    raw = lzma.decompress(initrd.read_bytes())
    pos = 0
    while pos + 110 <= len(raw) and raw[pos:pos + 6] == b'070701':
        namesize = int(raw[pos + 94:pos + 102], 16)
        filesize = int(raw[pos + 54:pos + 62], 16)
        name = raw[pos + 110:pos + 110 + namesize - 1].decode(errors='replace')
        data_off = (pos + 110 + namesize + 3) & ~3
        if name == 'opt/erhai/ui/NotoSansCJKsc-Regular.otf':
            cached.parent.mkdir(parents=True, exist_ok=True)
            cached.write_bytes(raw[data_off:data_off + filesize])
            return cached
        if name == 'TRAILER!!!':
            break
        pos = (data_off + filesize + 3) & ~3
    return None


def parse_dhcp_options(opts):
    parsed = {}
    i = 0
    while i < len(opts):
        code = opts[i]
        if code == 255:
            break
        if code == 0:
            i += 1
            continue
        ln = opts[i + 1]
        parsed[code] = opts[i + 2:i + 2 + ln]
        i += 2 + ln
    return parsed


def test_dhcp_no_default_gateway():
    srv = usb_web.MiniDhcpServer('usb0')
    pkt = bytearray(244)
    pkt[0] = 1
    pkt[1] = 1
    pkt[2] = 6
    pkt[4:8] = b'\x11\x22\x33\x44'
    pkt[28:34] = b'\x02\x45\x72\x68\x61\x02'
    pkt[236:240] = usb_web.DHCP_MAGIC
    pkt[240:244] = bytes([53, 1, 1, 255])  # DISCOVER
    offer = srv._handle(bytes(pkt))
    assert offer and offer[0] == 2 and offer[16:20] == b'\xac\x10\x2a\x02'
    opts = parse_dhcp_options(offer[240:])
    assert opts[53] == b'\x02'
    assert 3 not in opts, 'DHCP must NOT send Option 3 (Default Gateway)!'
    assert 6 not in opts, 'DHCP must NOT send Option 6 (DNS)!'

    pkt[242] = 3  # REQUEST
    ack = srv._handle(bytes(pkt))
    opts_ack = parse_dhcp_options(ack[240:])
    assert opts_ack[53] == b'\x05' and 3 not in opts_ack
    print('  [PASS] MiniDhcpServer DISCOVER/REQUEST with NO Option 3 gateway (no host routing hijack)')


def test_web_server():
    with tempfile.TemporaryDirectory() as td:
        events = []
        srv = usb_web.EspWebServer(td, port=0, bind_host='127.0.0.1', on_change=events.append)
        srv.start()
        port = srv.server.server_address[1]
        base = f'http://127.0.0.1:{port}'
        try:
            with urllib.request.urlopen(base + '/') as r:
                body = r.read().decode('utf-8')
                assert r.status == 200 and 'Erhai MultiBoot Manager' in body

            payload = b'TEST-BOOT-IMG-PAYLOAD' * 100
            req = urllib.request.Request(base + '/upload/slots/woa-uefi.img', data=payload, method='PUT')
            req.add_header('Content-Length', str(len(payload)))
            with urllib.request.urlopen(req) as r:
                assert r.status == 200
            assert srv.uploads == 1 and srv.last_file == 'slots/woa-uefi.img'

            with urllib.request.urlopen(base + '/download/slots/woa-uefi.img') as r:
                assert r.read() == payload

            bad = urllib.request.Request(base + '/upload/efi/..%2Fevil.efi', data=b'x', method='PUT')
            bad.add_header('Content-Length', '1')
            try:
                urllib.request.urlopen(bad)
                assert False, 'Expected HTTP 400'
            except urllib.error.HTTPError as exc:
                assert exc.code == 400

            dreq = urllib.request.Request(base + '/delete/slots/woa-uefi.img', data=b'', method='POST')
            with urllib.request.urlopen(dreq) as r:
                assert r.status == 200
            assert not (Path(td) / 'EFI/MultiBoot/slots/woa-uefi.img').exists()
        finally:
            srv.stop()
    print('  [PASS] EspWebServer GET/PUT/download/delete/sanitization')


def test_web_multi_volume_ntfs_and_helper():
    ntfs_bin = ROOT / 'out/ntfs/host/erhai-ntfs'
    assert ntfs_bin.is_file(), f'Missing host erhai-ntfs: {ntfs_bin}'
    assert shutil.which('mkntfs'), 'Missing mkntfs on host'

    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        esp = td / 'esp'
        (esp / 'EFI/DARWIN').mkdir(parents=True)
        (esp / 'EFI/DARWIN/BOOT.BIN').write_bytes(b'PROTECTED')

        ntfs_img = td / 'win4k.img'
        ntfs_img.write_bytes(b'\0' * (32 * (1 << 20)))
        subprocess.run(['mkntfs', '-F', '-Q', '-s', '4096', '-c', '4096', '-L', 'WIN11', str(ntfs_img)],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        vols = [
            {'id': 'esp', 'label': 'macos_esp', 'fs': 'FAT32', 'size_str': '1.0 GiB', 'kind': 'dir', 'root': str(esp), 'protect_efi_core': True, 'note': ''},
            {'id': 'part20', 'label': '#20 win', 'fs': 'NTFS', 'size_str': '32 MiB', 'kind': 'ntfs', 'dev': str(ntfs_img), 'ntfs_bin': str(ntfs_bin), 'protect_efi_core': False, 'note': ''},
        ]
        srv = usb_web.EspWebServer(esp, port=0, bind_host='127.0.0.1', volumes=vols)
        srv.start()
        base = f'http://127.0.0.1:{srv.port}'
        try:
            with urllib.request.urlopen(base + '/api/volumes') as r:
                vlist = json.loads(r.read().decode('utf-8'))
                assert [v['id'] for v in vlist] == ['esp', 'part20']

            # Protected EFI/DARWIN must return HTTP 403
            try:
                urllib.request.urlopen(urllib.request.Request(base + '/api/vol/esp/rm?path=/EFI/DARWIN/BOOT.BIN', data=b'', method='POST'))
                assert False, 'Expected HTTP 403'
            except urllib.error.HTTPError as exc:
                assert exc.code == 403

            # NTFS mkdir + 4 MiB stream upload + ls + stream download + rm!
            with urllib.request.urlopen(urllib.request.Request(base + '/api/vol/part20/mkdir?path=/ISO', data=b'', method='POST')) as r:
                assert r.status == 200
            iso_data = b'WIN11-NTFS-STREAM-' * (1024 * 220)
            up = urllib.request.Request(base + '/api/vol/part20/put?path=/ISO/win11.iso', data=iso_data, method='PUT')
            up.add_header('Content-Length', str(len(iso_data)))
            with urllib.request.urlopen(up) as r:
                assert r.status == 200
            with urllib.request.urlopen(base + '/api/vol/part20/ls?path=/ISO') as r:
                items = json.loads(r.read().decode('utf-8'))
                assert len(items) == 1 and items[0]['name'] == 'win11.iso' and items[0]['size'] == len(iso_data)
            with urllib.request.urlopen(base + '/api/vol/part20/get?path=/ISO/win11.iso') as r:
                assert r.read() == iso_data
            with urllib.request.urlopen(urllib.request.Request(base + '/api/vol/part20/rm?path=/ISO/win11.iso', data=b'', method='POST')) as r:
                assert r.status == 200
        finally:
            srv.stop()

    # Pure-RAM USB Export Helper Web Server test
    helper = usb_web.UsbExportHelperWebServer(
        lambda: {
            'portal_ip': '172.16.42.1', 'nbd_port': 10809, 'iscsi_iqn': 'iqn.2026-12.io.erhai:multiboot',
            'active_clients': 1, 'nbd_clients': 1, 'iscsi_clients': 0, 'bytes_read': 4096, 'bytes_written': 0,
            'partitions': [{'number': 20, 'name': 'win', 'size_bytes': 100 << 30}],
        },
        port=0, bind_host='127.0.0.1',
    )
    helper.start()
    try:
        hb = f'http://127.0.0.1:{helper.port}'
        with urllib.request.urlopen(hb + '/') as r:
            body = r.read().decode('utf-8')
            assert '一键复制连接命令' in body and 'qemu-nbd -f raw' in body
        with urllib.request.urlopen(hb + '/api/status') as r:
            st = json.loads(r.read().decode('utf-8'))
            assert st['active_clients'] == 1
        with urllib.request.urlopen(hb + '/script/connect-iscsi.ps1') as r:
            ps = r.read().decode('utf-8')
            assert 'Connect-IscsiTarget' in ps
    finally:
        helper.stop()
    print('  [PASS] Multi-volume Web File Manager (4K NTFS mkdir/put/ls/get/rm) + USB Helper Web page')


def test_backend_v2():
    base_boot = Path(os.environ['ERHAI_TEST_BOOT_A']) if os.environ.get('ERHAI_TEST_BOOT_A') else None
    woa_img = Path(os.environ['ERHAI_TEST_WOA_IMG']) if os.environ.get('ERHAI_TEST_WOA_IMG') else None
    if not (base_boot and base_boot.is_file() and woa_img and woa_img.is_file()):
        print('  [SKIP] Real boot_a slot pack test (set ERHAI_TEST_BOOT_A and ERHAI_TEST_WOA_IMG to run)')
        return

    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        (td / 'esp/EFI/UniXNU').mkdir(parents=True)
        (td / 'esp/EFI/UniXNU/unixnu.toml').write_text(SAMPLE_TOML, encoding='utf-8')
        (td / 'esp/EFI/MultiBoot/efi').mkdir(parents=True)
        (td / 'esp/EFI/MultiBoot/efi/Shell.efi').write_bytes(b'MZ' + b'\0' * 126)
        (td / 'esp/EFI/MultiBoot/slots').mkdir(parents=True)
        # Mock upstream installer files on ESP to test self-install!
        inst = td / 'esp/EFI/erhai-installer/1.0.1'
        inst.mkdir(parents=True)
        (inst / 'Image').write_bytes(b'FAKE-KERNEL-IMAGE')
        (inst / 'erhai.dtb').write_bytes(b'FAKE-DTB')
        (inst / 'initramfs.img').write_bytes(lzma.compress(b'070701' + b'0' * 104 + b'TRAILER!!!\0\0', format=lzma.FORMAT_XZ, check=lzma.CHECK_CRC32))
        (inst / 'cmdline').write_text('rdinit=/init erhai.installer=1 erhai.initrd_sha256=' + '0' * 64 + '\n')

        if base_boot.is_file():
            shutil.copyfile(base_boot, td / 'boot_a.img')
        else:
            return

        if woa_img.is_file():
            shutil.copyfile(woa_img, td / 'esp/EFI/MultiBoot/slots/woa-uefi.img')
        else:
            return

        out = io.StringIO()
        env = mb_server.MockEnv(td)
        be = mb_server.MultiBootBackend(env, ui_out=out)

        def last_state():
            return json.loads([l for l in out.getvalue().splitlines() if l.strip()][-1])

        try:
            be.startup()
            be.emit_state()
            st = last_state()
            assert [e['id'] for e in st['entries']] == ['macos', 'android', 'installer']
            assert (td / 'esp/EFI/MultiBoot/backups/primary-uefi.img').is_file()
            assert st['self_install']['status'] == 'not_installed' and st['self_install']['can_install']

            # 1. Reorder entries: move android up above macos, then back down
            be.handle({'action': 'move_entry', 'id': 'android', 'dir': -1})
            st = last_state()
            assert [e['id'] for e in st['entries']] == ['android', 'macos', 'installer']
            assert st['saved_tag'] == 'order'
            be.handle({'action': 'move_entry', 'id': 'android', 'dir': 1})
            st = last_state()
            assert [e['id'] for e in st['entries']] == ['macos', 'android', 'installer']

            # 2. Hide & restore Android + Installer via save_builtin; rename macOS; refuse hiding macOS
            be.handle({'action': 'save_builtin', 'id': 'android', 'title': 'Android', 'in_menu': False})
            st = last_state()
            assert 'android' not in [e['id'] for e in st['entries']]
            be.handle({'action': 'save_builtin', 'id': 'android', 'title': 'Android 16', 'in_menu': True})
            st = last_state()
            assert any(e['id'] == 'android' and e['title'] == 'Android 16' for e in st['entries'])

            be.handle({'action': 'save_builtin', 'id': 'macos', 'title': 'macOS', 'in_menu': False})
            assert '不能隐藏' in last_state()['error']
            be.handle({'action': 'save_builtin', 'id': 'macos', 'title': 'macOS Sequoia', 'in_menu': True})
            assert any(e['id'] == 'macos' and e['title'] == 'macOS Sequoia' for e in last_state()['entries'])

            # 3. Self-install MultiBoot Manager into ESP (now hideable & removable too!)
            be.handle({'action': 'install_self'})
            st = last_state()
            assert not st['error'], st['error']
            assert st['self_install']['status'] == 'installed'
            assert any(e['id'] == 'multiboot' and e['removable'] for e in st['entries'])
            initrd_bytes = (td / 'esp/EFI/MultiBoot/manager/initramfs.img').read_bytes()
            assert initrd_bytes.startswith(b'\xfd7zXZ') and b'070701' in initrd_bytes and b'erhai-multiboot-ui' in initrd_bytes

            # Hide & restore multiboot via save_builtin
            be.handle({'action': 'save_builtin', 'id': 'multiboot', 'title': 'MultiBoot Manager', 'in_menu': False})
            assert 'multiboot' not in [e['id'] for e in last_state()['entries']]
            be.handle({'action': 'save_builtin', 'id': 'multiboot', 'title': 'MultiBoot Manager', 'in_menu': True})
            assert 'multiboot' in [e['id'] for e in last_state()['entries']]

            # 4. Save boot.img slot -> human-friendly detail hides slotboot.efi!
            be.handle({'action': 'save_slot_item', 'file': '/EFI/MultiBoot/slots/woa-uefi.img', 'in_menu': True, 'title': 'Windows 11', 'slot': 0})
            st = last_state()
            assert not st['error'], st['error']
            win = next(e for e in st['entries'] if e['kind'] == 'slot')
            assert 'woa-uefi.img' in win['detail'] and 'slotboot.efi' not in win['detail']
            # Now 5 entries -> picker_overflow must be True!
            assert len(st['entries']) == 5 and st['picker_overflow'] is True

            # 5. Hide installer -> back to 4 entries -> picker_overflow False!
            be.handle({'action': 'save_builtin', 'id': 'installer', 'title': 'Install and update', 'in_menu': False})
            st = last_state()
            assert len(st['entries']) == 4 and st['picker_overflow'] is False

            # 6. Simulate stock Android overwriting boot_a -> needs_repair True -> resync_boot_a restores menu + slot 0!
            # Restore pure Android kernel by unhooking base_boot
            bp = runpy.run_path(str(ROOT / 'tools/boot-pack.py'))
            info = bp['parse_boot_image'](base_boot.read_bytes())
            # Also test upstream OTA overwrite (back to single-slot base_boot)
            shutil.copyfile(base_boot, td / 'boot_a.img')
            be.emit_state()
            st = last_state()
            assert st['boot_a']['needs_repair'] is True
            be.handle({'action': 'resync_boot_a'})
            st = last_state()
            assert not st['error'], st['error']
            assert st['boot_a']['needs_repair'] is False and len(st['boot_a']['slots']) == 1

            # 7. Permanent file delete removes file AND boot menu entry + slot!
            be.handle({'action': 'delete_file', 'kind': 'slot', 'path': '/EFI/MultiBoot/slots/woa-uefi.img'})
            st = last_state()
            assert not st['error'], st['error']
            assert not (td / 'esp/EFI/MultiBoot/slots/woa-uefi.img').exists()
            assert not any(e['kind'] == 'slot' for e in st['entries'])
            assert len(st['boot_a']['slots']) == 0

            # 8. Uninstall self removes /EFI/MultiBoot/manager/ and multiboot entry
            be.handle({'action': 'uninstall_self'})
            st = last_state()
            assert not st['error'], st['error']
            assert st['self_install']['status'] == 'not_installed'
            assert 'multiboot' not in [e['id'] for e in st['entries']]
        finally:
            be.close()
    print('  [PASS] MultiBootBackend v0.2.0 (reorder, hide/restore, self-install, overflow, repair, delete_file)')


def test_partition_manager():
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        ops = part_mgr.MockDiskOps(td)
        pm = part_mgr.PartitionManager(ops, td / 'esp', ROOT / 'tools')
        st = pm.inspect()
        assert st['macos_number'] == 18
        mac = next(i for i in st['items'] if i['kind'] == 'macos')
        # Reclaimable < 1 GiB -> shrink MUST be refused; tail has Windows -> grow MUST be refused
        assert mac['shng']['can_shrink'] is False
        assert mac['shng']['can_grow'] is False

        # Hard safety guards: NEVER allow deleting, formatting, or renaming any protected partition (<= macos)
        for bad_num in (14, 15, 16, 17, 18):
            try:
                pm.delete_tail_partition(bad_num)
                assert False, f'Should have refused deleting #{bad_num}'
            except ValueError as exc:
                assert '安全拦截' in str(exc)
            try:
                pm.format_tail_partition(bad_num, 'fat32')
                assert False, f'Should have refused formatting #{bad_num}'
            except ValueError as exc:
                assert '安全拦截' in str(exc)
            try:
                pm.rename_tail_partition(bad_num, 'hacked')
                assert False, f'Should have refused renaming #{bad_num}'
            except ValueError as exc:
                assert '安全拦截' in str(exc)

        # USB export policy: macos_esp (#16) is explicitly exempted + tail (#19, #20) allowed;
        # super (#14), userdata (#15), macos_nvram (#17), macos (#18) MUST be refused!
        for bad_exp in (14, 15, 17, 18):
            try:
                pm.resolve_export_partitions([bad_exp])
                assert False, f'Should have refused USB exporting #{bad_exp}'
            except ValueError as exc:
                assert '安全拦截' in str(exc)
        exps, inc_esp = pm.resolve_export_partitions([16, 19, 20])
        assert inc_esp is True and [e['number'] for e in exps] == [16, 19, 20]

        # Rename tail partition #20 -> win11
        clean = pm.rename_tail_partition(20, 'win11')
        assert clean == 'win11'
        st = pm.inspect()
        assert any(i.get('number') == 20 and i.get('name') == 'win11' for i in st['items'])

        # Delete Windows tail partitions (#19 esp, #20 win11) -> frees contiguous space behind macos!
        pm.delete_tail_partition(19)
        pm.delete_tail_partition(20)
        st = pm.inspect()
        mac = next(i for i in st['items'] if i['kind'] == 'macos')
        assert mac['shng']['can_grow'] is True
        assert mac['shng']['grow_free_mib'] > 150 * 1024

        # Create a new 32 GiB NTFS partition in the free space, format it FAT32, then delete it
        free_it = next(i for i in st['items'] if i['kind'] == 'free')
        num, cname, sz = pm.create_tail_partition(free_it['first_lba'], 32 * 1024, 'win', 'raw_ntfs')
        assert num == 19 and cname == 'win' and sz >= 32 * (1 << 30)
        st = pm.inspect()
        assert any(i.get('number') == 19 and i.get('fs') == 'NTFS' for i in st['items'])
        pm.format_tail_partition(19, 'fat32', label='DATA')
        st = pm.inspect()
        assert any(i.get('number') == 19 and i.get('fs') == 'FAT32' for i in st['items'])
        pm.delete_tail_partition(19)

        # Now let macos (SHNGDATA) eat ALL trailing free space!
        pm.grow_macos()
        st = pm.inspect()
        mac = next(i for i in st['items'] if i['kind'] == 'macos')
        assert mac['size_mib'] > 250 * 1024
        assert mac['shng']['can_grow'] is False
    print('  [PASS] PartitionManager safety guards + rename + USB policy + tail CRUD + SHNGDATA grow bounds')


def _nbd_connect_go(port, export_name='erhai'):
    s = socket.create_connection(('127.0.0.1', port), timeout=5)
    greet = usb_block._recv_exact(s, 18)
    assert greet[:16] == b'NBDMAGICIHAVEOPT'
    s.sendall(struct.pack('>I', usb_block.NBD_FLAG_C_NO_ZEROES))
    nb = export_name.encode('utf-8')
    opt_data = struct.pack('>I', len(nb)) + nb + struct.pack('>H', 0)
    s.sendall(b'IHAVEOPT' + struct.pack('>II', usb_block.NBD_OPT_GO, len(opt_data)) + opt_data)
    disk_size = 0
    block_size = 0
    while True:
        magic, opt, rep_type, rlen = struct.unpack('>QIII', usb_block._recv_exact(s, 20))
        assert magic == usb_block.NBD_REPLY_MAGIC
        payload = usb_block._recv_exact(s, rlen) if rlen else b''
        if rep_type == usb_block.NBD_REP_INFO:
            itype = struct.unpack_from('>H', payload, 0)[0]
            if itype == usb_block.NBD_INFO_EXPORT:
                disk_size = struct.unpack_from('>Q', payload, 2)[0]
            elif itype == usb_block.NBD_INFO_BLOCK_SIZE:
                block_size = struct.unpack_from('>I', payload, 2)[0]
        elif rep_type == usb_block.NBD_REP_ACK:
            break
        else:
            raise AssertionError(f'Unexpected NBD reply {rep_type:#x}')
    return s, disk_size, block_size


def _iscsi_send(sock, bhs, data=b''):
    bhs = bytearray(bhs)
    dsl = len(data)
    bhs[5] = (dsl >> 16) & 0xFF
    bhs[6] = (dsl >> 8) & 0xFF
    bhs[7] = dsl & 0xFF
    pad = (-dsl) & 3
    sock.sendall(bytes(bhs) + data + b'\0' * pad)


def _iscsi_recv(sock):
    bhs = usb_block._recv_exact(sock, 48)
    dsl = (bhs[5] << 16) | (bhs[6] << 8) | bhs[7]
    padded = (dsl + 3) & ~3
    data = usb_block._recv_exact(sock, padded)[:dsl] if padded else b''
    return bhs, data


def test_usb_block_protocols():
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        p1 = td / 'part16.img'
        p2 = td / 'part20.img'
        b1 = bytearray(2 * (1 << 20))
        b1[0:16] = b'ESP-SENTINEL-001'
        p1.write_bytes(b1)
        b2 = bytearray(4 * (1 << 20))
        b2[0:16] = b'WIN-SENTINEL-002'
        p2.write_bytes(b2)

        exports = [
            {'number': 16, 'name': 'macos_esp', 'dev_path': str(p1), 'is_esp': True},
            {'number': 20, 'name': 'win', 'dev_path': str(p2), 'is_esp': False},
        ]
        srv = usb_block.UsbBlockExport(exports, bind_host='127.0.0.1', portal_ip='127.0.0.1', nbd_port=0, iscsi_port=0)
        srv.start()
        try:
            # Verify Primary & Backup GPT headers & CRCs in VirtualGptDisk
            mbr = srv.vdisk.read(0, 4096)
            assert mbr[450] == 0xEE and mbr[510:512] == b'\x55\xAA'
            hdr = bytearray(srv.vdisk.read(4096, 4096))
            assert hdr[:8] == b'EFI PART'
            saved_crc = struct.unpack_from('<I', hdr, 16)[0]
            struct.pack_into('<I', hdr, 16, 0)
            assert (zlib.crc32(hdr[:92]) & 0xFFFFFFFF) == saved_crc

            # Verify writes to virtual GPT metadata stay in RAM and never corrupt backing files
            srv.vdisk.write(0, b'SCRATCH-MBR')
            assert p1.read_bytes()[:16] == b'ESP-SENTINEL-001'
            # Restore protective MBR
            srv.vdisk._build_virtual_gpt()

            # --- 1. Live NBD TCP test (512B-sector GPT so Linux qemu-nbd auto-scans /dev/nbd0p*) ---
            s, dsz, bsz = _nbd_connect_go(srv.nbd.port)
            assert dsz == srv.vdisk_nbd.total_bytes and bsz == 512
            assert srv.active_clients == 1 and srv.nbd.active_clients == 1

            # Verify NBD Primary GPT header sits at byte offset 512 (LBA 1 @ 512B)
            s.sendall(struct.pack('>IHHQQI', usb_block.NBD_REQUEST_MAGIC, 0, usb_block.NBD_CMD_READ, 99, 512, 512))
            rmag, rerr, rhand = struct.unpack('>IIQ', usb_block._recv_exact(s, 16))
            ghdr = usb_block._recv_exact(s, 512)
            assert rmag == usb_block.NBD_SIMPLE_REPLY_MAGIC and rerr == 0 and ghdr[:8] == b'EFI PART'

            # Read Partition 2 sentinel via NBD
            p2_off = srv.vdisk_nbd.slices[1]['byte_start']
            s.sendall(struct.pack('>IHHQQI', usb_block.NBD_REQUEST_MAGIC, 0, usb_block.NBD_CMD_READ, 1, p2_off, 4096))
            rmag, rerr, rhand = struct.unpack('>IIQ', usb_block._recv_exact(s, 16))
            rdata = usb_block._recv_exact(s, 4096)
            assert rmag == usb_block.NBD_SIMPLE_REPLY_MAGIC and rerr == 0 and rhand == 1
            assert rdata[:16] == b'WIN-SENTINEL-002'

            # Write to Partition 2 via NBD + Flush + verify backing file on disk
            wblock = b'NBD-WROTE-OK-999' + b'\0' * (4096 - 16)
            s.sendall(struct.pack('>IHHQQI', usb_block.NBD_REQUEST_MAGIC, 0, usb_block.NBD_CMD_WRITE, 2, p2_off + 4096, 4096) + wblock)
            rmag, rerr, rhand = struct.unpack('>IIQ', usb_block._recv_exact(s, 16))
            assert rerr == 0 and rhand == 2
            s.sendall(struct.pack('>IHHQQI', usb_block.NBD_REQUEST_MAGIC, 0, usb_block.NBD_CMD_FLUSH, 3, 0, 0))
            rmag, rerr, rhand = struct.unpack('>IIQ', usb_block._recv_exact(s, 16))
            assert rerr == 0
            assert p2.read_bytes()[4096:4096 + 16] == b'NBD-WROTE-OK-999'

            # Disconnect NBD -> active_clients returns to 0
            s.sendall(struct.pack('>IHHQQI', usb_block.NBD_REQUEST_MAGIC, 0, usb_block.NBD_CMD_DISC, 4, 0, 0))
            s.close()
            for _ in range(50):
                if srv.active_clients == 0:
                    break
                time.sleep(0.02)
            assert srv.active_clients == 0

            # --- 2. Live iSCSI Discovery + Normal SBC-3 TCP test ---
            # 2a. Microsoft-style 2-stage Discovery session (CSG 0->1, then CSG 1->3;
            # MUST NOT send Normal-only keys like InitialR2T or duplicate TargetPortalGroupTag!)
            ds = socket.create_connection(('127.0.0.1', srv.iscsi.port), timeout=5)
            bhs = bytearray(48)
            bhs[0] = 0x40 | usb_block.ISCSI_OP_LOGIN_REQ
            bhs[1] = 0x80 | (0 << 2) | 1  # T=1, CSG=0, NSG=1
            bhs[8:14] = b'\x00\x02\x3d\x00\x00\x01'
            struct.pack_into('>I', bhs, 16, 1)
            _iscsi_send(ds, bhs, b'InitiatorName=iqn.test:win\0SessionType=Discovery\0AuthMethod=None\0')
            rbhs, rdata = _iscsi_recv(ds)
            assert (rbhs[0] & 0x3F) == usb_block.ISCSI_OP_LOGIN_RESP and rbhs[36] == 0
            kv0 = usb_block._parse_kv(rdata)
            assert kv0.get('AuthMethod') == 'None' and kv0.get('TargetPortalGroupTag') == '1'

            bhs = bytearray(48)
            bhs[0] = 0x40 | usb_block.ISCSI_OP_LOGIN_REQ
            bhs[1] = 0x80 | (1 << 2) | 3  # T=1, CSG=1, NSG=3
            bhs[8:14] = b'\x00\x02\x3d\x00\x00\x01'
            struct.pack_into('>I', bhs, 16, 2)
            _iscsi_send(ds, bhs, b'HeaderDigest=None\0DataDigest=None\0MaxRecvDataSegmentLength=65536\0DefaultTime2Wait=2\0DefaultTime2Retain=0\0')
            rbhs, rdata = _iscsi_recv(ds)
            assert (rbhs[0] & 0x3F) == usb_block.ISCSI_OP_LOGIN_RESP and rbhs[36] == 0
            kv1 = usb_block._parse_kv(rdata)
            assert 'TargetPortalGroupTag' not in kv1, 'Duplicate TargetPortalGroupTag breaks Windows iSCSI!'
            assert 'InitialR2T' not in kv1 and 'FirstBurstLength' not in kv1, 'Normal-only keys forbidden in Discovery!'
            assert srv.active_clients == 0

            tbhs = bytearray(48)
            tbhs[0] = 0x40 | usb_block.ISCSI_OP_TEXT_REQ
            tbhs[1] = 0x80
            struct.pack_into('>II', tbhs, 16, 3, 0xFFFFFFFF)
            _iscsi_send(ds, tbhs, b'SendTargets=All\0')
            rbhs, rdata = _iscsi_recv(ds)
            kv = usb_block._parse_kv(rdata)
            assert kv['TargetName'] == usb_block.DEFAULT_IQN and f':{srv.iscsi.port},1' in kv['TargetAddress']
            ds.close()

            # 2b. Normal session: Login (CSG 0->1, 1->3) -> INQUIRY -> READ CAP(16) -> READ(10) -> WRITE(10)+R2T -> LOGOUT
            ns = socket.create_connection(('127.0.0.1', srv.iscsi.port), timeout=5)
            bhs = bytearray(48)
            bhs[0] = 0x40 | usb_block.ISCSI_OP_LOGIN_REQ
            bhs[1] = 0x80 | (0 << 2) | 1
            bhs[8:14] = b'\x00\x02\x3d\x00\x00\x02'
            struct.pack_into('>I', bhs, 16, 10)
            _iscsi_send(ns, bhs, f'InitiatorName=iqn.test:win\0TargetName={usb_block.DEFAULT_IQN}\0SessionType=Normal\0AuthMethod=None\0'.encode())
            rbhs, _ = _iscsi_recv(ns)
            assert (rbhs[0] & 0x3F) == usb_block.ISCSI_OP_LOGIN_RESP and rbhs[36] == 0

            bhs = bytearray(48)
            bhs[0] = 0x40 | usb_block.ISCSI_OP_LOGIN_REQ
            bhs[1] = 0x80 | (1 << 2) | 3
            bhs[8:14] = b'\x00\x02\x3d\x00\x00\x02'
            struct.pack_into('>I', bhs, 16, 11)
            _iscsi_send(ns, bhs, b'HeaderDigest=None\0DataDigest=None\0MaxRecvDataSegmentLength=65536\0')
            rbhs, _ = _iscsi_recv(ns)
            assert (rbhs[0] & 0x3F) == usb_block.ISCSI_OP_LOGIN_RESP and rbhs[36] == 0
            assert srv.active_clients == 1 and srv.iscsi.active_clients == 1

            def scsi_cmd(itt, cdb, exp_len=0, out_data=b''):
                cb = bytearray(48)
                cb[0] = usb_block.ISCSI_OP_SCSI_CMD
                cb[1] = 0x80 | (0x40 if exp_len and not out_data else 0) | (0x20 if out_data else 0)
                struct.pack_into('>II', cb, 16, itt, exp_len)
                cb[32:32 + len(cdb)] = cdb
                _iscsi_send(ns, cb, out_data)
                return _iscsi_recv(ns)

            # READ CAPACITY (16) -> verify 4096-byte logical block size
            rbhs, rdata = scsi_cmd(12, bytes([0x9E, 0x10]) + b'\0' * 8 + struct.pack('>I', 32), exp_len=32)
            assert (rbhs[0] & 0x3F) == usb_block.ISCSI_OP_DATA_IN
            last_lba, blk_sz = struct.unpack_from('>QI', rdata, 0)
            assert last_lba == srv.vdisk.total_sectors - 1 and blk_sz == 4096

            # READ (10) of Partition 1 LBA -> verify ESP sentinel
            p1_lba = srv.vdisk.slices[0]['first_lba']
            rbhs, rdata = scsi_cmd(13, struct.pack('>BBIBHB', 0x28, 0, p1_lba, 0, 1, 0), exp_len=4096)
            assert (rbhs[0] & 0x3F) == usb_block.ISCSI_OP_DATA_IN and rdata[:16] == b'ESP-SENTINEL-001'

            # WRITE (10) via R2T + Data-Out -> verify backing file updated
            wb = bytearray(48)
            wb[0] = usb_block.ISCSI_OP_SCSI_CMD
            wb[1] = 0x80 | 0x20
            struct.pack_into('>II', wb, 16, 14, 4096)
            wb[32:42] = struct.pack('>BBIBHB', 0x2A, 0, p1_lba + 1, 0, 1, 0)
            _iscsi_send(ns, wb, b'')  # empty immediate -> triggers R2T!
            r2t_bhs, _ = _iscsi_recv(ns)
            assert (r2t_bhs[0] & 0x3F) == usb_block.ISCSI_OP_R2T
            ttt = struct.unpack_from('>I', r2t_bhs, 20)[0]
            dob = bytearray(48)
            dob[0] = usb_block.ISCSI_OP_DATA_OUT
            dob[1] = 0x80
            struct.pack_into('>II', dob, 16, 14, ttt)
            _iscsi_send(ns, dob, b'ISCSI-WROTE-7777' + b'\0' * (4096 - 16))
            sbhs, _ = _iscsi_recv(ns)
            assert (sbhs[0] & 0x3F) == usb_block.ISCSI_OP_SCSI_RESP and sbhs[3] == 0
            assert p1.read_bytes()[4096:4096 + 16] == b'ISCSI-WROTE-7777'

            # LOGOUT -> active_clients drops to 0
            lb = bytearray(48)
            lb[0] = 0x40 | usb_block.ISCSI_OP_LOGOUT_REQ
            lb[1] = 0x80
            struct.pack_into('>I', lb, 16, 15)
            _iscsi_send(ns, lb)
            rbhs, _ = _iscsi_recv(ns)
            assert (rbhs[0] & 0x3F) == usb_block.ISCSI_OP_LOGOUT_RESP
            ns.close()
            for _ in range(50):
                if srv.active_clients == 0:
                    break
                time.sleep(0.02)
            assert srv.active_clients == 0
        finally:
            srv.stop(force=True)
    print('  [PASS] VirtualGptDisk + live NBD + live iSCSI (Discovery + Normal SBC-3 + R2T write)')


def test_backend_usb_export_exit_lock():
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        (td / 'esp/EFI/UniXNU').mkdir(parents=True)
        (td / 'esp/EFI/UniXNU/unixnu.toml').write_text(SAMPLE_TOML, encoding='utf-8')
        (td / 'boot_a.img').write_bytes(b'\0' * 4096)
        out = io.StringIO()
        env = mb_server.MockEnv(td)
        be = mb_server.MultiBootBackend(env, ui_out=out)

        def last_state():
            return json.loads([l for l in out.getvalue().splitlines() if l.strip()][-1])

        try:
            be.startup()
            assert env.esp_mounted is True
            # Start USB export with exempted macos_esp (#16) + tail win (#20)
            be.handle({'action': 'usb_export_start', 'numbers': [16, 20]})
            st = last_state()
            assert st['screen'] == 'usb_export' and not st['error']
            assert env.esp_mounted is False, 'macos_esp MUST be unmounted while exported!'

            # Connect a live NBD client -> active_clients becomes 1
            s, _, _ = _nbd_connect_go(be.usb_export.nbd.port)
            assert be.usb_export.active_clients == 1

            # Hard exit guard: home, open_partitions, part_delete, reboot, and normal stop MUST ALL be refused!
            for blocked in (
                {'action': 'home'},
                {'action': 'open_partitions'},
                {'action': 'part_delete', 'number': 20},
                {'action': 'reboot'},
                {'action': 'usb_export_stop', 'force': False},
            ):
                be.handle(blocked)
                st = last_state()
                assert st['screen'] == 'usb_export' and st['error'], f'Action {blocked} should be blocked!'

            # Disconnect NBD client -> active_clients becomes 0
            s.sendall(struct.pack('>IHHQQI', usb_block.NBD_REQUEST_MAGIC, 0, usb_block.NBD_CMD_DISC, 1, 0, 0))
            s.close()
            for _ in range(50):
                if be.usb_export.active_clients == 0:
                    break
                time.sleep(0.02)
            assert be.usb_export.active_clients == 0

            # Still cannot jump straight to home without stopping USB export!
            be.handle({'action': 'home'})
            assert last_state()['screen'] == 'usb_export' and last_state()['error']

            # Safe stop now succeeds and remounts macos_esp!
            be.handle({'action': 'usb_export_stop', 'force': False})
            st = last_state()
            assert st['screen'] == 'partitions' and not st['error']
            assert env.esp_mounted is True, 'macos_esp MUST be remounted after stopping USB export!'

            # Duplicate stop tap must be idempotent (NO '未知操作：usb_export_stop'!)
            be.handle({'action': 'usb_export_stop', 'force': False})
            st = last_state()
            assert st['screen'] == 'partitions' and not st['error'], f'Duplicate stop errored: {st["error"]}'
        finally:
            be.close()
    print('  [PASS] MultiBootBackend USB export exit-lock + macos_esp unmount/remount lifecycle')


def test_headless_ui_v2():
    ui_bin = ROOT / 'out/ui/host/erhai-multiboot-ui'
    assert ui_bin.is_file(), f'Missing host UI binary: {ui_bin}'
    font = ensure_font()
    assert font and font.is_file(), 'Missing NotoSansCJKsc-Regular.otf'

    shots_dir = ROOT / 'out/ui/shots'
    shots_dir.mkdir(parents=True, exist_ok=True)

    proc = subprocess.Popen(
        [str(ui_bin), '--headless', '--lang', 'zh', '--font', str(font)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, bufsize=1,
    )

    def send(obj):
        proc.stdin.write(json.dumps(obj, ensure_ascii=False) + '\n')
        proc.stdin.flush()

    def recv():
        line = proc.stdout.readline().strip()
        assert line, 'UI exited unexpectedly: ' + proc.stderr.read()
        return json.loads(line)

    base_state = {
        'screen': 'home',
        'version': '0.4.4',
        'battery': 91,
        'charging': True,
        'default': 'macos',
        'timeout': 5,
        'saved_tag': 'timeout',
        'picker_max': 4,
        'picker_overflow': True,
        'entries': [
            {'id': 'macos', 'title': 'macOS', 'kind': 'macos', 'path': '/EFI/DARWIN/BOOT.BIN', 'args': '', 'slot': None, 'detail': '/EFI/DARWIN/BOOT.BIN', 'is_default': True, 'removable': False},
            {'id': 'android', 'title': 'Android', 'kind': 'android', 'path': '', 'args': '', 'slot': None, 'detail': '原厂 Android 系统（位于 boot_a）', 'is_default': False, 'removable': True},
            {'id': 'windows', 'title': 'Windows 11', 'kind': 'slot', 'path': '/EFI/MultiBoot/slotboot.efi', 'args': 'slot=0', 'slot': 0, 'detail': '槽位 0 · erhai-uefi-20261223-rootdse-universal.img (3.00 MiB)', 'is_default': False, 'removable': True},
            {'id': 'installer', 'title': 'Install and update', 'kind': 'linux', 'path': '/EFI/erhai-installer/1.0.1/Image', 'args': '', 'slot': None, 'detail': '/EFI/erhai-installer/1.0.1/Image', 'is_default': False, 'removable': True},
            {'id': 'multiboot', 'title': 'MultiBoot Manager', 'kind': 'linux', 'path': '/EFI/MultiBoot/manager/Image', 'args': '', 'slot': None, 'detail': '/EFI/MultiBoot/manager/Image', 'is_default': False, 'removable': False},
        ],
        'builtin_items': [
            {'id': 'macos', 'title': 'macOS', 'default_title': 'macOS', 'in_menu': True, 'can_hide': False, 'detail': '/EFI/DARWIN/BOOT.BIN'},
            {'id': 'android', 'title': 'Android', 'default_title': 'Android', 'in_menu': True, 'can_hide': True, 'detail': '原厂 Android 系统（隐藏后不影响系统，随时可开启）'},
            {'id': 'installer', 'title': 'Install and update', 'default_title': 'Install and update', 'in_menu': True, 'can_hide': True, 'detail': '/EFI/erhai-installer/1.0.1'},
        ],
        'slot_files': [
            {'name': 'erhai-uefi-20261223-rootdse-universal.img', 'path': '/EFI/MultiBoot/slots/erhai-uefi-20261223-rootdse-universal.img', 'size': 3145856, 'size_str': '3.00 MiB', 'in_menu': True, 'entry_id': 'windows', 'title': 'Windows 11', 'slot': 0, 'deletable': True},
            {'name': 'custom-kernel.img', 'path': '/EFI/MultiBoot/slots/custom-kernel.img', 'size': 12582912, 'size_str': '12.00 MiB', 'in_menu': False, 'entry_id': '', 'title': '', 'slot': None, 'deletable': True},
        ],
        'efi_files': [
            {'name': 'Shell.efi', 'path': '/EFI/MultiBoot/efi/Shell.efi', 'size': 921600, 'size_str': '900.0 KiB', 'in_menu': False, 'entry_id': '', 'title': '', 'args': '', 'deletable': True},
        ],
        'boot_a': {'kind': 'STAGE0-MULTI-V1', 'android': True, 'slots': [{'slot': 0, 'size_mib': 3.0}], 'needs_repair': False, 'repair_reason': ''},
        'self_install': {'status': 'not_installed', 'installed_version': '', 'can_install': True},
        'web_active': False,
        'web_url': 'http://172.16.42.1',
        'wifi_url': 'http://192.168.1.88',
        'web_volumes': [
            {'id': 'esp', 'label': 'macos_esp', 'fs': 'FAT32', 'size_str': '1.0 GiB'},
            {'id': 'part20', 'label': '#20 win', 'fs': 'NTFS', 'size_str': '157.0 GiB'},
        ],
        'web_uploads': 0,
        'web_last': '',
        'wifi_status': {'state': 'COMPLETED', 'ssid': 'Home-5G', 'ip': '192.168.1.88'},
        'wifi_networks': [
            {'ssid': 'Home-5G', 'signal': 4, 'secure': True},
            {'ssid': 'Phone-Hotspot', 'signal': 3, 'secure': True},
            {'ssid': 'Guest-Open', 'signal': 2, 'secure': False},
        ],
        'wifi_busy': False,
        'wifi_busy_msg': '',
        'notice': '',
        'error': '',
    }

    try:
        # 0. Instant startup splash screenshot
        send({'screen': 'splash', 'version': '0.4.4', 'status': '正在挂载 macos_esp 并读取启动项…'})
        send({'shot': str(shots_dir / 'splash.ppm')})

        # 1. Home screen + screenshot
        send(base_state)
        send({'shot': str(shots_dir / 'home.ppm')})

        # Tap Remove -> modal opens -> screenshot -> confirm remove!
        send({'tap': '移除'})
        send({'wait': 50})
        send({'shot': str(shots_dir / 'home_modal.ppm')})
        send({'tap': '确认移除'})
        act = recv()
        assert act['action'] == 'remove_entry' and act['id'] == 'android', f'Unexpected: {act}'

        # Tap Advanced Boot Manager
        send(base_state)
        send({'tap': '高级启动项管理'})
        assert recv() == {'action': 'open_manage'}

        # 2. Manage screen: switch to boot.img tab -> screenshot -> tap Delete File -> 3s hold modal!
        mgr_state = dict(base_state, screen='manage')
        send(mgr_state)
        send({'tap': 'boot.img 镜像'})
        send({'wait': 50})
        send({'shot': str(shots_dir / 'manage_slot.ppm')})

        # Tap Delete File -> modal opens -> screenshot -> press & hold 3100ms!
        send({'tap': '删除文件'})
        send({'wait': 50})
        send({'shot': str(shots_dir / 'manage_del_modal.ppm')})
        send({'press': '按住 3 秒彻底删除'})
        send({'wait': 3100})
        send({'release': 1})
        act = recv()
        assert act['action'] == 'delete_file' and act['kind'] == 'slot', f'Unexpected: {act}'

        # 3. Web screen (with Wi-Fi QR code + NTFS volume badge!) & Wi-Fi screen
        web_state = dict(base_state, screen='web', version='0.3.3', web_active=True, web_uploads=1, web_last='#20 win:/ISO/win11.iso')
        send(web_state)
        send({'shot': str(shots_dir / 'web.ppm')})
        send({'tap': '去高级启动项管理'})
        assert recv() == {'action': 'close_web_to_manage'}

        wifi_state = dict(base_state, screen='wifi', version='0.3.3')
        send(wifi_state)
        send({'tap': 'Phone-Hotspot'})
        send({'wait': 50})
        send({'shot': str(shots_dir / 'wifi.ppm')})

        # 4. Partition Manager screens (macos SHNGDATA grow, tail partition delete 3s hold, free space create, busy progress)
        storage_mock = {
            'disk_bytes': 474 * (1 << 30),
            'disk_str': '474.0 GiB',
            'sector_size': 4096,
            'macos_number': 18,
            'bars': [
                {'label': '系统', 'pct': 4.0, 'kind': 'sys'},
                {'label': 'Android', 'pct': 40.5, 'kind': 'android'},
                {'label': 'macOS', 'pct': 21.1, 'kind': 'macos'},
                {'label': 'win', 'pct': 18.0, 'kind': 'tail'},
                {'label': '空闲', 'pct': 16.4, 'kind': 'free'},
            ],
            'items': [
                {'key': 'sys:1-14', 'kind': 'protected_group', 'title': '系统底层分区 (#1–#14)', 'size_mib': 18432, 'size_str': '18.0 GiB', 'detail': '只读保护 · Android 底层与系统分区（不可修改）', 'fs': 'system'},
                {'key': 'part:15', 'kind': 'protected', 'number': 15, 'name': 'userdata', 'title': '#15 userdata', 'size_mib': 196608, 'size_str': '192.0 GiB', 'detail': 'Android 用户数据分区（只读保护）', 'fs': 'Android'},
                {'key': 'part:16', 'kind': 'protected', 'number': 16, 'name': 'macos_esp', 'title': '#16 macos_esp', 'size_mib': 1024, 'size_str': '1.0 GiB', 'detail': 'EFI 启动分区（分区表只读 · 豁免支持 USB 挂载）', 'fs': 'FAT32', 'exportable': True, 'is_esp': True},
                {'key': 'part:18', 'kind': 'macos', 'number': 18, 'name': 'macos', 'title': '#18 macos (SHNGDATA)', 'size_mib': 102400, 'size_str': '100.0 GiB', 'detail': 'APFS 98.7 GiB · 后方可扩容 +162.8 GiB', 'fs': 'APFS/SHNGDATA', 'shng': {
                    'ok': True, 'logical_mib': 102396, 'apfs_mib': 101068, 'min_logical_mib': 102144, 'reclaimable_mib': 252,
                    'can_shrink': False, 'shrink_reason': '内部 APFS 可回收空间不足 1 GiB，请先进入 macOS 终端运行 diskutil apfs resizeContainer 收缩后再来缩容',
                    'grow_free_mib': 166707, 'max_grow_part_mib': 269107, 'can_grow': True, 'grow_reason': '',
                }},
                {'key': 'part:20', 'kind': 'tail', 'number': 20, 'name': 'win', 'title': '#20 win', 'size_mib': 87040, 'size_str': '85.0 GiB', 'fs': 'NTFS', 'detail': 'NTFS · 尾部分区（可改名、格式化、USB 挂载或删除）', 'exportable': True, 'is_esp': False},
                {'key': 'free:90000000', 'kind': 'free', 'first_lba': 90000000, 'last_lba': 110000000, 'size_mib': 79872, 'size_str': '78.0 GiB', 'adjacent_to_macos': False, 'title': '尾部空闲空间', 'detail': '未分配空间 · 可新建分区'},
            ],
        }
        pm_state = dict(base_state, screen='partitions', storage=storage_mock, notice='', error='')
        send(pm_state)
        send({'shot': str(shots_dir / 'partitions_macos.ppm')})

        send({'tap': '#20 win'})
        send({'wait': 50})
        send({'shot': str(shots_dir / 'partitions_tail.ppm')})
        send({'tap': '保存名称'})
        act = recv()
        assert act == {'action': 'part_rename', 'number': 20, 'name': 'win'}, f'Unexpected: {act}'

        send(pm_state)
        send({'tap': '#20 win'})
        send({'wait': 50})
        send({'tap': '删除尾部分区'})
        send({'wait': 50})
        send({'press': '按住 3 秒确认执行'})
        send({'wait': 3100})
        send({'release': 1})
        act = recv()
        assert act == {'action': 'part_delete', 'number': 20}, f'Unexpected: {act}'

        send(pm_state)
        send({'tap': '尾部空闲空间'})
        send({'wait': 50})
        send({'shot': str(shots_dir / 'partitions_free.ppm')})

        # Open USB Block Export selection modal -> screenshot -> hold 3s to start!
        send({'tap': 'USB 挂载分区给电脑'})
        send({'wait': 50})
        send({'shot': str(shots_dir / 'usb_export_select.ppm')})
        send({'press': '按住 3 秒开启 USB 挂载'})
        send({'wait': 3100})
        send({'release': 1})
        act = recv()
        assert act == {'action': 'usb_export_start', 'numbers': [20]}, f'Unexpected: {act}'

        # Locked USB Export screens: active client=1 (exit locked) & active client=0 (safe stop unlocked)
        ux_locked = {
            'screen': 'usb_export', 'version': '0.4.4', 'battery': 91, 'charging': True,
            'usb_export': {
                'active': True, 'portal_ip': '172.16.42.1', 'nbd_port': 10809,
                'nbd_url': 'nbd://172.16.42.1:10809/erhai', 'iscsi_port': 3260,
                'iscsi_iqn': 'iqn.2026-12.io.erhai:multiboot',
                'helper_url': 'http://172.16.42.1', 'wifi_helper_url': 'http://192.168.1.88',
                'active_clients': 1, 'nbd_clients': 1, 'iscsi_clients': 0,
                'bytes_read': 512 * (1 << 20), 'bytes_written': 8 * (1 << 20),
                'partitions': [
                    {'number': 16, 'name': 'macos_esp', 'size_bytes': 1 << 30, 'is_esp': True},
                    {'number': 20, 'name': 'win', 'size_bytes': 157 * (1 << 30), 'is_esp': False},
                ],
            },
            'notice': '', 'error': '',
        }
        send(ux_locked)
        send({'shot': str(shots_dir / 'usb_export_locked.ppm')})

        ux_idle = json.loads(json.dumps(ux_locked))
        ux_idle['usb_export']['active_clients'] = 0
        ux_idle['usb_export']['nbd_clients'] = 0
        send(ux_idle)
        send({'shot': str(shots_dir / 'usb_export_idle.ppm')})
        send({'tap': '结束 USB 挂载并返回分区管理'})
        act = recv()
        assert act == {'action': 'usb_export_stop', 'force': False}, f'Unexpected: {act}'

        busy_state = {'screen': 'part_busy', 'version': '0.4.4', 'busy_title': '正在直写部署 Windows 11 ARM64', 'busy_pct': 64, 'busy_msg': '正在直写 Windows 系统文件到目标分区 (64%)...'}
        send(busy_state)
        send({'shot': str(shots_dir / 'part_busy.ppm')})

        # 5. Automated Windows 11 ARM64 Direct-Deploy Wizard screens (ready + done)
        wd_mock = {
            'disk_guid': 'A1B2C3D4-E5F6-4789-ABCD-0123456789AB',
            'esp_parts': [
                {'number': 19, 'name': 'esp', 'size_str': '512 MiB', 'fs': 'FAT32'},
            ],
            'win_parts': [
                {'number': 20, 'name': 'win', 'size_str': '120.0 GiB', 'fs': 'NTFS'},
            ],
            'src_parts': [
                {'number': 20, 'name': 'win', 'size_str': '120.0 GiB', 'fs': 'NTFS'},
                {'number': 21, 'name': 'iso_repo', 'size_str': '36.5 GiB', 'fs': 'NTFS'},
            ],
            'esp_num': 19,
            'win_num': 20,
            'src_num': 21,
            'same_stage': False,
            'isos': [
                {'path': '/Win11_26H1_ARM64.ISO', 'name': 'Win11_26H1_ARM64.ISO', 'size_str': '10.5 GiB'},
            ],
            'zips': [
                {'path': '/Erhai-WoA-Drivers-Standard-1226-1942.zip', 'name': 'Erhai-WoA-Drivers-Standard-1226-1942.zip', 'size_str': '462 MiB'},
            ],
            'iso_path': '/Win11_26H1_ARM64.ISO',
            'zip_path': '/Erhai-WoA-Drivers-Standard-1226-1942.zip',
            'editions': [
                {'index': 1, 'name': 'Windows 11 Pro', 'arch': 'ARM64', 'build': '10.0.28000.3784', 'size_gib': 33.2},
            ],
            'edition_index': 1,
            'iso_err': '',
            'uefi_files': [
                {'name': 'erhai-uefi-20261223-rootdse-universal.img', 'path': '/EFI/MultiBoot/slots/erhai-uefi-20261223-rootdse-universal.img', 'in_menu': True, 'slot': 0},
            ],
            'uefi_file': '',
            'format_win': True,
            'inject_drivers': True,
            'bypass_nro': True,
            'desktop_tools': True,
            'auto_cleanup': False,
            'ready': True,
            'done': None,
        }
        wd_state = dict(base_state, screen='windeploy', version='0.4.1', windeploy=wd_mock, notice='', error='')
        send(wd_state)
        send({'shot': str(shots_dir / 'windeploy.ppm')})

        # Tap launch button -> 3-second hold confirm -> sends windeploy_start!
        send({'tap': '开始免 WinPE 直写部署'})
        send({'wait': 50})
        send({'press': '按住 3 秒确认执行'})
        send({'wait': 3100})
        send({'release': 1})
        act = recv()
        assert act == {'action': 'windeploy_start'}, f'Unexpected: {act}'

        # Completed deployment screen with 1-tap reboot button
        wd_done_mock = dict(wd_mock, done={
            'esp': '#19 esp', 'win': '#20 win', 'src': '#21 iso_repo',
            'iso': 'Win11_26H1_ARM64.ISO', 'edition_index': 1,
            'inf_count': 21, 'cer_count': 2,
            'uefi_wired': '已自动写入槽位 0 并添加「Windows 11」启动项',
        })
        send(dict(base_state, screen='windeploy', version='0.4.1', windeploy=wd_done_mock, notice='', error=''))
        send({'shot': str(shots_dir / 'windeploy_done.ppm')})

        proc.stdin.close()
        rc = proc.wait(timeout=5)
        assert rc == 0, f'UI exited with {rc}: {proc.stderr.read()}'
    finally:
        if proc.poll() is None:
            proc.kill()

    for name in ('splash', 'home', 'home_modal', 'manage_slot', 'manage_del_modal', 'web', 'wifi', 'partitions_macos', 'partitions_tail', 'partitions_free', 'usb_export_select', 'usb_export_locked', 'usb_export_idle', 'part_busy', 'windeploy', 'windeploy_done'):
        ppm = shots_dir / f'{name}.ppm'
        png = shots_dir / f'{name}.png'
        write_png_from_ppm(ppm, png, scale=3)
        ppm.unlink()
    print(f'  [PASS] Headless LVGL UI v0.4.0 walkthrough + 16 screenshots ({shots_dir}/)')


def _build_synthetic_bcd():
    """Construct a valid minimal regf BCD hive matching standard Windows ISO EFI/Microsoft/Boot/BCD."""
    buf = bytearray(0x4000)
    buf[0:4] = b'regf'
    struct.pack_into('<I', buf, 0x24, 0x20)  # root cell offset in hbin
    struct.pack_into('<I', buf, 0x28, 0x3000)  # hbins_size = 12 KiB
    # hbin header at 0x1000
    buf[0x1000:0x1004] = b'hbin'
    struct.pack_into('<I', buf, 0x1008, 0x3000)
    cur = 0x20

    def alloc_cell(payload):
        nonlocal cur
        total = ((4 + len(payload)) + 7) & ~7
        off = cur
        struct.pack_into('<i', buf, 0x1000 + off, -total)
        buf[0x1000 + off + 4:0x1000 + off + 4 + len(payload)] = payload
        cur += total
        return off

    def make_vk(name, dtype, data, inline=False):
        nb = name.encode('ascii')
        if inline:
            dlen = 0x80000000 | len(data)
            doff = struct.unpack('<I', data + b'\x00' * (4 - len(data)))[0]
        else:
            dlen = len(data)
            doff = alloc_cell(data)
        vk = bytearray(20 + len(nb))
        vk[0:2] = b'vk'
        struct.pack_into('<HIIIHH', vk, 2, len(nb), dlen, doff, dtype, 1, 0)
        vk[20:] = nb
        return alloc_cell(vk)

    def make_nk(name, subkeys=(), values=()):
        nb = name.encode('ascii')
        sub_off = 0xFFFFFFFF
        if subkeys:
            li = bytearray(4 + 4 * len(subkeys))
            li[0:2] = b'li'
            struct.pack_into('<H', li, 2, len(subkeys))
            for i, c in enumerate(subkeys):
                struct.pack_into('<I', li, 4 + i * 4, c)
            sub_off = alloc_cell(li)
        val_off = 0xFFFFFFFF
        if values:
            vl = bytearray(4 * len(values))
            for i, v in enumerate(values):
                struct.pack_into('<I', vl, i * 4, v)
            val_off = alloc_cell(vl)
        nk = bytearray(76 + len(nb))
        nk[0:2] = b'nk'
        struct.pack_into('<I', nk, 20, len(subkeys))
        struct.pack_into('<I', nk, 28, sub_off)
        struct.pack_into('<I', nk, 36, len(values))
        struct.pack_into('<I', nk, 40, val_off)
        struct.pack_into('<H', nk, 72, len(nb))
        nk[76:] = nb
        return alloc_cell(nk)

    # Reserve root nk at 0x20 by building children first? Put root nk last & update 0x24!
    loader_elems = make_nk('Elements', subkeys=[
        make_nk('11000001', values=[make_vk('Element', 3, b'\x00' * 176)]),
        make_nk('12000002', values=[make_vk('Element', 1, '\\windows\\system32\\boot\\winload.efi\x00'.encode('utf-16-le'))]),
        make_nk('12000004', values=[make_vk('Element', 1, 'Windows Setup\x00'.encode('utf-16-le'))]),
        make_nk('21000001', values=[make_vk('Element', 3, b'\x00' * 176)]),
        make_nk('22000002', values=[make_vk('Element', 1, '\\windows\x00'.encode('utf-16-le'))]),
        make_nk('26000010', values=[make_vk('Element', 3, b'\x01', inline=True)]),
        make_nk('26000022', values=[make_vk('Element', 3, b'\x01', inline=True)]),
    ])
    bootmgr_elems = make_nk('Elements', subkeys=[
        make_nk('25000004', values=[make_vk('Element', 3, b'\x1e', inline=True)]),
    ])
    desc = make_nk('Description', values=[
        make_vk('KeyName', 1, b'\x00' * 24),
    ])
    objs = make_nk('Objects', subkeys=[
        make_nk('{7619dcc9-fafe-11d9-b411-000476eba25f}', subkeys=[loader_elems]),
        make_nk('{9dea862c-5cdd-4e70-acc1-f32b344d4795}', subkeys=[bootmgr_elems]),
    ])
    root_off = make_nk('ROOT', subkeys=[desc, objs])
    struct.pack_into('<I', buf, 0x24, root_off)
    struct.pack_into('<i', buf, 0x1000 + cur, 0x3000 - cur)
    chk = 0
    for i in range(0, 0x1FC, 4):
        chk ^= struct.unpack_from('<I', buf, i)[0]
    struct.pack_into('<I', buf, 0x1FC, chk)
    return bytes(buf)


def _build_synthetic_iso9660(files_map):
    """Build a minimal ISO9660 image with nested directories for IsoReader + e2e deploy testing."""
    SECTOR = 2048
    tree = {'': {'dirs': {}, 'files': {}}}

    def ensure_dir(dpath):
        if dpath in tree:
            return
        parent = dpath.rsplit('/', 1)[0] if '/' in dpath else ''
        name = dpath.rsplit('/', 1)[-1]
        ensure_dir(parent)
        tree[dpath] = {'dirs': {}, 'files': {}}
        tree[parent]['dirs'][name] = dpath

    for rel, data in files_map.items():
        rel = rel.strip('/')
        if '/' in rel:
            dpath, fname = rel.rsplit('/', 1)
            ensure_dir(dpath)
        else:
            dpath, fname = '', rel
        tree[dpath]['files'][fname] = data

    dir_order = sorted(tree.keys())
    cur_lba = 18
    dir_lba = {}
    for d in dir_order:
        dir_lba[d] = cur_lba
        cur_lba += 1
    file_lba = {}
    for rel, data in files_map.items():
        rel = rel.strip('/')
        file_lba[rel] = cur_lba
        cur_lba += max(1, (len(data) + SECTOR - 1) // SECTOR)

    img = bytearray(cur_lba * SECTOR)

    def make_dirent(name_bytes, lba, size, is_dir):
        nlen = len(name_bytes)
        rec_len = 33 + nlen + (1 if (nlen % 2 == 0) else 0)
        rec = bytearray(rec_len)
        rec[0] = rec_len
        struct.pack_into('<I', rec, 2, lba)
        struct.pack_into('>I', rec, 6, lba)
        struct.pack_into('<I', rec, 10, size)
        struct.pack_into('>I', rec, 14, size)
        rec[25] = 0x02 if is_dir else 0x00
        struct.pack_into('<H', rec, 28, 1)
        struct.pack_into('>H', rec, 30, 1)
        rec[32] = nlen
        rec[33:33 + nlen] = name_bytes
        return bytes(rec)

    for d in dir_order:
        parent = d.rsplit('/', 1)[0] if '/' in d else ''
        sec = bytearray()
        sec.extend(make_dirent(b'\x00', dir_lba[d], SECTOR, True))
        sec.extend(make_dirent(b'\x01', dir_lba[parent], SECTOR, True))
        for sub_name, sub_path in sorted(tree[d]['dirs'].items()):
            sec.extend(make_dirent(sub_name.upper().encode('ascii'), dir_lba[sub_path], SECTOR, True))
        for fname, data in sorted(tree[d]['files'].items()):
            full = f'{d}/{fname}' if d else fname
            sec.extend(make_dirent((fname.upper() + ';1').encode('ascii'), file_lba[full], len(data), False))
        assert len(sec) <= SECTOR
        img[dir_lba[d] * SECTOR:dir_lba[d] * SECTOR + len(sec)] = sec

    pvd = bytearray(SECTOR)
    pvd[0] = 1
    pvd[1:6] = b'CD001'
    pvd[6] = 1
    struct.pack_into('<I', pvd, 80, cur_lba)
    struct.pack_into('>I', pvd, 84, cur_lba)
    struct.pack_into('<H', pvd, 128, SECTOR)
    struct.pack_into('>H', pvd, 130, SECTOR)
    root_de = make_dirent(b'\x00', dir_lba[''], SECTOR, True)
    pvd[156:156 + len(root_de)] = root_de
    img[16 * SECTOR:17 * SECTOR] = pvd

    term = bytearray(SECTOR)
    term[0] = 255
    term[1:6] = b'CD001'
    term[6] = 1
    img[17 * SECTOR:18 * SECTOR] = term

    for rel, data in files_map.items():
        rel = rel.strip('/')
        off = file_lba[rel] * SECTOR
        img[off:off + len(data)] = data
    return bytes(img)


def test_ntfs_copy_range_and_import_dir():
    ntfs_bin = ROOT / 'out/ntfs/host/erhai-ntfs'
    mkntfs = shutil.which('mkntfs') or shutil.which('mkfs.ntfs')
    if not ntfs_bin.is_file() or not mkntfs:
        print('  [SKIP] host erhai-ntfs or mkntfs not present')
        return
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        img = td / 'disk.ntfs'
        with img.open('wb') as f:
            f.truncate(32 * (1 << 20))
        subprocess.run([mkntfs, '-F', '-Q', '-s', '4096', '-c', '4096', str(img)], check=True, capture_output=True)

        fs = win_deploy.NtfsPartFs(img, erhai_ntfs_bin=str(ntfs_bin))
        payload = bytes(os.urandom(5 * (1 << 20)))
        fs.write_bytes('/big.iso', payload)

        prog_seen = []
        fs.copy_extents_internal('/big.iso', [(12345, 2 * (1 << 20))], '/_erhai/install.wim', progress_cb=lambda d, t: prog_seen.append((d, t)))
        assert prog_seen and prog_seen[-1][0] == 2 * (1 << 20), f'Bad progress: {prog_seen}'
        extracted = fs.read_range('/_erhai/install.wim', 0, 2 * (1 << 20))
        assert extracted == payload[12345:12345 + 2 * (1 << 20)], 'copy-range byte mismatch!'

        tree_src = td / 'drv_src'
        (tree_src / 'Drivers/01_qcom_smmu').mkdir(parents=True)
        (tree_src / 'certs').mkdir(parents=True)
        (tree_src / 'Drivers/01_qcom_smmu/smmu.inf').write_bytes(b'[Version]\r\nSignature="$Windows NT$"\r\n')
        (tree_src / 'certs/ErhaiWoA-RootCA.cer').write_bytes(b'CERTDATA123')
        fs.import_local_dir(tree_src, '/_erhai/ErhaiDrivers')
        assert fs.read_range('/_erhai/ErhaiDrivers/certs/ErhaiWoA-RootCA.cer', 0, 11) == b'CERTDATA123'
        assert b'Windows NT' in fs.read_range('/_erhai/ErhaiDrivers/Drivers/01_qcom_smmu/smmu.inf', 0, 64)
    print('  [PASS] erhai-ntfs single-mount copy-range + recursive import-dir on real 4K NTFS image')


def test_windeploy_bcd_scripts_wim_and_e2e():
    import uuid
    import zipfile
    wimlib = ROOT / 'out/windeploy/host/wimlib-imagex'
    ntfs_bin = ROOT / 'out/ntfs/host/erhai-ntfs'
    mkntfs = shutil.which('mkntfs') or shutil.which('mkfs.ntfs')
    assert wimlib.is_file(), f'Missing host wimlib-imagex: {wimlib}'

    # 1. Direct-Boot BCD hive transformation + System Store marker verification
    raw_bcd = _build_synthetic_bcd()
    disk_g = 'A1B2C3D4-E5F6-4789-ABCD-0123456789AB'
    win_g = '33333333-4444-5555-6666-777777777777'
    direct_bcd = win_deploy.build_direct_boot_bcd(raw_bcd, disk_g, win_g, timeout_sec=3)
    assert len(direct_bcd) == len(raw_bcd) + 0x1000
    assert struct.unpack_from('<I', direct_bcd, 0x28)[0] == len(direct_bcd) - 0x1000
    assert '\\windows\\system32\\winload.efi\x00'.encode('utf-16-le') in direct_bcd
    assert uuid.UUID(win_g).bytes_le in direct_bcd
    assert uuid.UUID(disk_g).bytes_le in direct_bcd
    vk_winpe = win_deploy._regf_find_vk(direct_bcd, ['Objects', '{7619dcc9-fafe-11d9-b411-000476eba25f}', 'Elements', '26000022'])
    assert direct_bcd[vk_winpe + 8] == 0x00, 'winpe flag MUST be 0 for direct boot!'
    for req_flag in ('System', 'TreatAsSystem'):
        vk_f = win_deploy._regf_find_vk(direct_bcd, ['Description'], val_name=req_flag)
        assert vk_f is not None, f'Missing Description\\{req_flag}'
        assert struct.unpack_from('<II', direct_bcd, vk_f + 4) == (0x80000004, 1)
    assert 'BCD00000000\x00'.encode('utf-16-le') in direct_bcd

    # 2. First-boot Unattend.xml + erhai_setup.cmd verification
    unattend = win_deploy.render_unattend_xml().decode('utf-8')
    assert 'processorArchitecture="arm64"' in unattend and 'pass="specialize"' in unattend
    assert 'C:\\ErhaiWoA\\erhai_setup.cmd' in unattend
    sc = win_deploy.render_erhai_setup_cmd(inject_drivers=True, bypass_nro=True, desktop_tools=True).decode('ascii')
    ps_clk = win_deploy.render_sync_clock_ps1().decode('utf-8')
    assert 'Set-Date' in ps_clk and 'NotBefore' in ps_clk
    assert 'BypassNRO' in sc and 'sync_clock.ps1' in sc and 'certutil -addstore -f Root' in sc and '01_qcom_smmu' in sc and 'pnputil' in sc
    assert 'testsigning on' in sc and 'testsigning off' in sc and '.temp_testsigning' in sc
    assert sc.index('certutil -addstore -f Root') < sc.index('certutil -addstore -f TrustedPublisher')

    # 3. Direct ntfs-slice -> 4K NTFS wimlib-imagex apply + full 3-partition MultiBootBackend e2e!
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        inst_root = td / 'inst_tree'
        (inst_root / 'Windows/System32').mkdir(parents=True)
        (inst_root / 'Windows/Boot/EFI').mkdir(parents=True)
        (inst_root / 'Windows/System32/winload.efi').write_bytes(b'MZ' + b'WINLOAD' * 32)
        (inst_root / 'Windows/Boot/EFI/bootmgfw.efi').write_bytes(b'MZ' + b'BOOTMGFW' * 32)
        (inst_root / 'Windows/Boot/EFI/winsipolicy.p7b').write_bytes(b'POLICY_WIM')
        install_wim = td / 'install.wim'
        subprocess.run([str(wimlib), 'capture', str(inst_root), str(install_wim), 'Windows 11 Pro', '--compress=LZX', '--no-acls'], check=True, capture_output=True)

        iso_bytes = _build_synthetic_iso9660({
            'sources/install.wim': install_wim.read_bytes(),
            'efi/boot/bootaa64.efi': b'MZ' + b'\xAA' * 256,
            'efi/microsoft/boot/bcd': raw_bcd,
        })

        # Verify real ntfs-slice -> 4K NTFS direct apply if mkntfs + host erhai-ntfs available
        if ntfs_bin.is_file() and mkntfs:
            src_ntfs = td / 'src.ntfs'
            win_ntfs = td / 'win.ntfs'
            for img in (src_ntfs, win_ntfs):
                with img.open('wb') as f:
                    f.truncate(32 * (1 << 20))
                subprocess.run([mkntfs, '-F', '-Q', '-s', '4096', '-c', '4096', str(img)], check=True, capture_output=True)
            sfs = win_deploy.NtfsPartFs(src_ntfs, erhai_ntfs_bin=str(ntfs_bin))
            sfs.write_bytes('/Win11.ISO', iso_bytes)
            iso_r = win_deploy.IsoReader(lambda o, l: sfs.read_range('/Win11.ISO', o, l), total_size=len(iso_bytes))
            ie = iso_r.lookup('sources/install.wim')
            uri = sfs.wim_slice_uri('/Win11.ISO', ie.extents[0][0], ie.extents[0][1])
            subprocess.run([str(wimlib), 'apply', uri, '1', str(win_ntfs)], check=True, capture_output=True)
            wfs = win_deploy.NtfsPartFs(win_ntfs, erhai_ntfs_bin=str(ntfs_bin))
            assert wfs.read_range('/Windows/System32/winload.efi', 0, 256) == b'MZ' + b'WINLOAD' * 32

        # Full 3-partition MultiBootBackend e2e flow (#19 esp, #20 win, #21 iso_repo)
        (td / 'esp/EFI/UniXNU').mkdir(parents=True)
        (td / 'esp/EFI/UniXNU/unixnu.toml').write_text(SAMPLE_TOML, encoding='utf-8')
        (td / 'boot_a.img').write_bytes(b'\0' * 4096)

        out = io.StringIO()
        env = mb_server.MockEnv(td)
        be = mb_server.MultiBootBackend(env, ui_out=out)

        def last_state():
            return json.loads([l for l in out.getvalue().splitlines() if l.strip()][-1])

        try:
            be.startup()
            # Add 3rd partition #21 (iso_repo, NTFS) to MockDiskOps
            gb_sec = part_mgr.GIB // 4096
            be.part_mgr.ops.parts.append({
                'number': 21, 'first_lba': 468 * gb_sec, 'last_lba': 473 * gb_sec - 1,
                'code': '0700', 'name': 'iso_repo', 'type_guid': part_mgr.MS_BASIC_GUID,
                'unique_guid': '44444444-5555-6666-7777-888888888888', 'fs': 'NTFS',
            })
            be.part_mgr.ops._recalc()

            part21_dir = td / 'mock_fs_part21'
            part21_dir.mkdir(parents=True)
            (part21_dir / 'Win11_ARM64.ISO').write_bytes(iso_bytes)
            with zipfile.ZipFile(part21_dir / 'Erhai-WoA-Drivers-Test.zip', 'w') as zf:
                zf.writestr('Erhai-WoA-Drivers/Drivers/01_qcom_smmu/smmu.inf', '[Version]\r\n')
                zf.writestr('Erhai-WoA-Drivers/certs/ErhaiWoA-RootCA.cer', 'ROOTCA')
                zf.writestr('Erhai-WoA-Drivers/certs/ErhaiWoA-CodeSign-Prod.cer', 'CODESIGN')
                zf.writestr('Erhai-WoA-Drivers/Tools/Thermal/Set-ThermalZoneNames.ps1', 'Write-Host OK')

            be.handle({'action': 'open_windeploy'})
            st = last_state()
            assert st['screen'] == 'windeploy' and not st['error'], st
            wd = st['windeploy']
            assert wd['esp_num'] == 19 and wd['win_num'] == 20 and wd['src_num'] == 21 and wd['same_stage'] is False
            assert wd['ready'] is True and wd['iso_path'] == '/Win11_ARM64.ISO'
            assert wd['zip_path'] == '/Erhai-WoA-Drivers-Test.zip'

            be.handle({'action': 'windeploy_start'})
            be._busy_thread.join(timeout=30)
            st = last_state()
            assert st['screen'] == 'windeploy' and not st['error'], st
            done = st['windeploy']['done']
            assert done and done['inf_count'] == 1 and done['cer_count'] == 2, done

            # Verify target ESP outputs (direct bootmgfw + Direct-Boot BCD, zero boot.sdi!)
            esp_dir = td / 'mock_fs_part19'
            assert (esp_dir / 'EFI/Boot/bootaa64.efi').read_bytes() == b'MZ' + b'BOOTMGFW' * 32
            assert (esp_dir / 'EFI/Microsoft/Boot/bootmgfw.efi').read_bytes() == b'MZ' + b'BOOTMGFW' * 32
            assert (esp_dir / 'EFI/Microsoft/Boot/winsipolicy.p7b').read_bytes() == b'POLICY_WIM'
            esp_bcd = (esp_dir / 'EFI/Microsoft/Boot/BCD').read_bytes()
            assert '\\windows\\system32\\winload.efi\x00'.encode('utf-16-le') in esp_bcd
            assert uuid.UUID(win_g).bytes_le in esp_bcd

            # Verify target Windows partition directly received Windows + Unattend + SetupComplete + ErhaiWoA!
            win_dir = td / 'mock_fs_part20'
            assert (win_dir / 'Windows/System32/winload.efi').read_bytes() == b'MZ' + b'WINLOAD' * 32
            assert b'processorArchitecture="arm64"' in (win_dir / 'Windows/Panther/Unattend.xml').read_bytes()
            assert b'01_qcom_smmu' in (win_dir / 'Windows/Setup/Scripts/SetupComplete.cmd').read_bytes()
            assert (win_dir / 'ErhaiWoA/erhai_setup.cmd').is_file()
            assert (win_dir / 'ErhaiWoA/Drivers/01_qcom_smmu/smmu.inf').is_file()
            assert (win_dir / 'ErhaiWoA/certs/ErhaiWoA-RootCA.cer').is_file()
        finally:
            be.close()
    print('  [PASS] Zero-WinPE Direct-Boot BCD, ntfs-slice wimlib apply & 3-part e2e deploy backend')


def main():
    print('Running Erhai MultiBoot Manager v0.4.0 tests...')
    test_dhcp_no_default_gateway()
    test_web_server()
    test_web_multi_volume_ntfs_and_helper()
    test_ntfs_copy_range_and_import_dir()
    test_windeploy_bcd_scripts_wim_and_e2e()
    test_partition_manager()
    test_usb_block_protocols()
    test_backend_usb_export_exit_lock()
    test_backend_v2()
    test_headless_ui_v2()
    print('ALL MANAGER v0.4.0 TESTS PASSED!')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
