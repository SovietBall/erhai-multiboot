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
import struct
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zlib

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'manager'))
import usb_web  # noqa: E402
import mb_server  # noqa: E402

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
        'version': '0.2.0',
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
        'web_uploads': 0,
        'web_last': '',
        'notice': '',
        'error': '',
    }

    try:
        # 0. Instant startup splash screenshot
        send({'screen': 'splash', 'version': '0.2.1', 'status': '正在挂载 macos_esp 并读取启动项…'})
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

        # 3. Web screen
        web_state = dict(base_state, screen='web', web_active=True, web_uploads=1, web_last='slots/woa.img')
        send(web_state)
        send({'shot': str(shots_dir / 'web.ppm')})
        send({'tap': '上传完成 · 去高级启动项管理'})
        assert recv() == {'action': 'close_web_to_manage'}

        proc.stdin.close()
        rc = proc.wait(timeout=5)
        assert rc == 0, f'UI exited with {rc}: {proc.stderr.read()}'
    finally:
        if proc.poll() is None:
            proc.kill()

    for name in ('splash', 'home', 'home_modal', 'manage_slot', 'manage_del_modal', 'web'):
        ppm = shots_dir / f'{name}.ppm'
        png = shots_dir / f'{name}.png'
        write_png_from_ppm(ppm, png, scale=3)
        ppm.unlink()
    print(f'  [PASS] Headless LVGL UI v0.2.0 walkthrough + 5 screenshots ({shots_dir}/)')


def main():
    print('Running Erhai MultiBoot Manager v0.2.0 tests...')
    test_dhcp_no_default_gateway()
    test_web_server()
    test_backend_v2()
    test_headless_ui_v2()
    print('ALL MANAGER v0.2.0 TESTS PASSED!')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
