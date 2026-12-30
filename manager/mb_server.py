#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Erhai MultiBoot Manager backend (v0.2.0).

Drives erhai-multiboot-ui over stdin/stdout JSON lines:
  - Home dashboard: view/reorder/remove boot entries, switch default OS & timeout,
    self-install/update MultiBoot Manager into macos_esp, rebuild boot_a after OS updates
  - Advanced Boot Manager (3-tab): manage built-in systems (rename / show-hide Android &
    Installer & Ubuntu), boot.img slots, and .efi apps, plus permanent local file deletion
  - On-demand USB CDC-NCM Web File Manager (attaches ncm.usb0 only while open, omits DHCP
    default gateway so host PC internet/Clash routing is never disturbed)
"""
import argparse
import contextlib
import hashlib
import json
import lzma
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import threading
import tomllib

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TOOLS = ROOT / 'tools'
sys.path.insert(0, str(HERE))
import usb_web  # noqa: E402
import usb_block  # noqa: E402
import part_mgr  # noqa: E402
import win_deploy  # noqa: E402

DISK = '/dev/disk/internal'
ESP_MOUNT = '/run/mb-esp'
SLOTS_DIR = 'EFI/MultiBoot/slots'
EFI_DIR = 'EFI/MultiBoot/efi'
BACKUP_DIR = 'EFI/MultiBoot/backups'
MANAGER_DIR = 'EFI/MultiBoot/manager'
SLOTBOOT_REL = '/EFI/MultiBoot/slotboot.efi'
MANIFEST_REL = 'EFI/MultiBoot/slots.json'
PRIMARY_UEFI_BAK = f'{BACKUP_DIR}/primary-uefi.img'
PICKER_MAX_OS = 4
VERSION = '0.4.4'

# Only macOS stays locked as the anchor OS so the boot menu can never become empty.
LOCKED_IDS = frozenset(('macos',))
# Built-in system IDs shown in the "Built-in Systems" tab
BUILTIN_ORDER = ('macos', 'android', 'installer', 'multiboot', 'linux')


def sha256_file(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def read_attr(path):
    try:
        fd = os.open(path, os.O_RDONLY)
        try:
            return os.read(fd, 4096).decode(errors='replace').strip()
        finally:
            os.close(fd)
    except OSError:
        return ''


def slugify(text):
    slug = re.sub(r'[^a-z0-9_-]+', '-', text.strip().lower()).strip('-_')
    return (slug[:24] or 'custom')


def fmt_mib(nbytes):
    if nbytes >= (1 << 20):
        return f'{nbytes / (1 << 20):.2f} MiB'
    if nbytes >= 1024:
        return f'{nbytes / 1024:.1f} KiB'
    return f'{nbytes} B'


def copy_atomic(src, dst):
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + '.NEW')
    shutil.copyfile(src, tmp)
    with tmp.open('rb') as f:
        os.fsync(f.fileno())
    os.replace(tmp, dst)


class MockEnv:
    """Host-only test environment backed by a local directory."""

    def __init__(self, root_dir):
        self.root = Path(root_dir)
        self.esp_root = self.root / 'esp'
        self.boot_a = self.root / 'boot_a.img'
        self.web_port = 18080
        self.helper_port = 0
        self.nbd_port = 0
        self.iscsi_port = 0
        self.bind_host = '127.0.0.1'
        self.is_device = False
        self.esp_mounted = False
        self._wifi = {'state': 'DISCONNECTED', 'ssid': '', 'ip': ''}

    def wait_storage(self):
        return True

    def mount_esp(self, write=False):
        self.esp_root.mkdir(parents=True, exist_ok=True)
        self.esp_mounted = True
        return self.esp_root

    def umount_esp(self):
        self.esp_mounted = False

    def read_boot_a(self, dst):
        shutil.copyfile(self.boot_a, dst)

    def write_boot_a(self, src):
        expected = sha256_file(src)
        shutil.copyfile(src, self.boot_a)
        if sha256_file(self.boot_a) != expected:
            raise RuntimeError('boot_a read-back SHA-256 mismatch')

    def mark_boot_success(self):
        return True

    def power(self):
        return 85, True

    def reboot(self, mode='normal'):
        pass

    def start_usb_net(self):
        return False, None

    def stop_usb_net(self):
        pass

    def wifi_status(self):
        return dict(self._wifi)

    def wifi_scan(self):
        return [
            {'ssid': 'Home-5G', 'signal': 4, 'secure': True},
            {'ssid': 'Phone-Hotspot', 'signal': 3, 'secure': True},
            {'ssid': 'Guest-Open', 'signal': 2, 'secure': False},
        ]

    def wifi_connect(self, ssid, psk=''):
        if not ssid:
            raise RuntimeError('请选择 Wi-Fi 网络')
        self._wifi = {'state': 'COMPLETED', 'ssid': ssid, 'ip': '192.168.1.88'}
        return self.wifi_status()

    def wifi_disconnect(self):
        self._wifi = {'state': 'DISCONNECTED', 'ssid': '', 'ip': ''}
        return self.wifi_status()


class DeviceEnv:
    """Live tablet RAM environment."""

    def __init__(self):
        self.esp_root = Path(ESP_MOUNT)
        self.web_port = 80
        self.helper_port = 80
        self.nbd_port = usb_block.DEFAULT_NBD_PORT
        self.iscsi_port = usb_block.DEFAULT_ISCSI_PORT
        self.bind_host = '0.0.0.0'
        self.is_device = True
        self._esp_dev = None
        self._esp_checked = False
        self._mounted = False
        self._dhcp = None

    def wait_storage(self, timeout_s=60.0):
        import time
        flag = Path('/run/erhai/storage-ready')
        deadline = time.monotonic() + timeout_s
        while not flag.exists():
            if time.monotonic() >= deadline:
                raise RuntimeError('等待内部存储就绪超时')
            time.sleep(0.15)
        return True

    def esp_device(self):
        if self._esp_dev:
            return self._esp_dev
        by_label = Path('/dev/disk/by-partlabel/macos_esp')
        if by_label.exists():
            self._esp_dev = os.path.realpath(by_label)
            return self._esp_dev
        out = subprocess.check_output(['sgdisk', '--print', DISK], text=True)
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 7 and parts[-1] == 'macos_esp':
                self._esp_dev = DISK + parts[0]
                return self._esp_dev
        raise RuntimeError('macos_esp partition not found')

    def mount_esp(self, write=False):
        if self._mounted:
            return self.esp_root
        dev = self.esp_device()
        self.esp_root.mkdir(parents=True, exist_ok=True)
        if write:
            subprocess.run(['blockdev', '--setrw', DISK], check=True)
            if not self._esp_checked:
                r = subprocess.run(['fsck.fat', '-a', dev], capture_output=True)
                if r.returncode not in (0, 1):
                    raise RuntimeError(f'fsck.fat failed ({r.returncode})')
                self._esp_checked = True
            subprocess.run(['mount', '-t', 'vfat', '-w', dev, str(self.esp_root)], check=True)
        else:
            subprocess.run(['mount', '-t', 'vfat', '-o', 'ro', dev, str(self.esp_root)], check=True)
        self._mounted = True
        return self.esp_root

    def umount_esp(self):
        if not self._mounted:
            return
        subprocess.run(['sync'], check=False)
        subprocess.run(['umount', str(self.esp_root)], check=False)
        self._mounted = False

    def read_boot_a(self, dst):
        dev = os.path.realpath('/dev/disk/by-partlabel/boot_a')
        shutil.copyfile(dev, dst)

    def write_boot_a(self, src):
        dev = os.path.realpath('/dev/disk/by-partlabel/boot_a')
        expected = sha256_file(src)
        size = Path(src).stat().st_size
        parent = re.sub(r'\d+$', '', dev)
        subprocess.run(['blockdev', '--setrw', parent], check=True)
        try:
            with Path(src).open('rb') as s, open(dev, 'r+b', buffering=0) as d:
                while buf := s.read(4 << 20):
                    d.write(buf)
                os.fsync(d.fileno())
            h = hashlib.sha256()
            with open(dev, 'rb', buffering=0) as d:
                rem = size
                while rem > 0:
                    buf = d.read(min(4 << 20, rem))
                    if not buf:
                        break
                    h.update(buf)
                    rem -= len(buf)
            if h.hexdigest() != expected:
                raise RuntimeError('boot_a read-back SHA-256 mismatch!')
        finally:
            subprocess.run(['blockdev', '--setro', parent], check=False)

    def mark_boot_success(self):
        tool = Path('/opt/erhai/src/tools/installer/boot_slot.py')
        if not tool.is_file():
            return False
        was_mounted = self._mounted
        if was_mounted:
            self.umount_esp()
        try:
            r = subprocess.run([sys.executable, str(tool), self.esp_device()], capture_output=True, text=True)
            return r.returncode == 0
        finally:
            if was_mounted:
                self.mount_esp(write=True)

    def power(self):
        bat, chg = None, False
        root = Path('/sys/class/power_supply')
        if root.is_dir():
            for p in sorted(root.iterdir()):
                t = read_attr(p / 'type')
                if t == 'Battery':
                    c = read_attr(p / 'capacity')
                    if c.isdigit():
                        bat = int(c)
                    chg = chg or read_attr(p / 'status') in ('Charging', 'Full')
                elif read_attr(p / 'online') == '1':
                    chg = True
        return bat, chg

    def reboot(self, mode='normal'):
        self.stop_usb_net()
        self.umount_esp()
        subprocess.run(['sync'], check=False)
        subprocess.run(['blockdev', '--setro', DISK], check=False)
        if mode == 'fastboot':
            subprocess.run(['reboot-bootloader'], check=False)
        elif mode == 'poweroff':
            subprocess.run(['poweroff', '-f'], check=False)
        else:
            subprocess.run(['reboot', '-f'], check=False)

    def start_usb_net(self):
        # Dynamically attach ncm.usb0 only while Web Transfer is open
        usb_web.set_usb_ncm_enabled(True)
        ok = usb_web.configure_usb_ncm('usb0', usb_web.SERVER_IP)
        if ok and self._dhcp is None:
            self._dhcp = usb_web.MiniDhcpServer('usb0')
            try:
                self._dhcp.start()
            except OSError:
                self._dhcp = None
        return ok, (f'http://{usb_web.SERVER_IP}' if ok else None)

    def stop_usb_net(self):
        if self._dhcp:
            self._dhcp.stop()
            self._dhcp = None
        subprocess.run(['ip', 'link', 'set', 'usb0', 'down'], check=False)
        usb_web.set_usb_ncm_enabled(False)

    def wifi_status(self):
        if not shutil.which('erhai-net'):
            return {'state': 'DISCONNECTED', 'ssid': '', 'ip': ''}
        r = subprocess.run(['erhai-net', 'status'], capture_output=True, text=True, timeout=8)
        if r.returncode == 0 and r.stdout.strip():
            try:
                d = json.loads(r.stdout.strip().splitlines()[-1])
                return {'state': d.get('state') or 'DISCONNECTED', 'ssid': d.get('ssid') or '', 'ip': d.get('ip') or ''}
            except Exception:
                pass
        return {'state': 'DISCONNECTED', 'ssid': '', 'ip': ''}

    def wifi_scan(self):
        if not shutil.which('erhai-net'):
            return []
        r = subprocess.run(['erhai-net', 'scan'], capture_output=True, text=True, timeout=25)
        nets = []
        for line in (r.stdout or '').splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                nets.append(json.loads(line))
            except Exception:
                pass
        return nets

    def wifi_connect(self, ssid, psk=''):
        if not shutil.which('erhai-net'):
            raise RuntimeError('当前系统未包含 Wi-Fi 工具 (erhai-net)')
        cmd = ['erhai-net', 'connect', ssid]
        if psk:
            cmd.append(psk)
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
        st = self.wifi_status()
        # Allow offline LAN/phone hotspots where DHCP gave an IP even if external DNS check returned 'dns'
        if st.get('ip'):
            return st
        reason = (r.stderr or r.stdout or '').strip()
        msg_map = {
            'auth': 'Wi-Fi 密码错误或认证被拒绝',
            'dhcp': '已连上热点但未获取到 IP 地址 (DHCP 失败)',
            'timeout': '连接 Wi-Fi 超时，请重试',
        }
        raise RuntimeError(msg_map.get(reason, f'连接 Wi-Fi 失败：{reason or "未知错误"}'))

    def wifi_disconnect(self):
        if shutil.which('wpa_cli'):
            subprocess.run(['wpa_cli', 'disconnect'], capture_output=True)
        else:
            subprocess.run(['pkill', '-x', 'wpa_supplicant'], capture_output=True)
        return self.wifi_status()


class MultiBootBackend:
    def __init__(self, env, ui_out=sys.stdout):
        self.env = env
        self.ui_out = ui_out
        self._send_lock = threading.Lock()
        self.menu_ctl = runpy.run_path(str(TOOLS / 'menu-ctl.py'))
        self.boot_pack = runpy.run_path(str(TOOLS / 'boot-pack.py'))
        self.screen = 'home'
        self.notice = ''
        self.error = ''
        self.saved_tag = ''
        self.web = None
        self.web_url = ''
        self.wifi_url = ''
        self.web_volumes = []
        self._web_mounts = []
        self.usb_export = None
        self.usb_helper_web = None
        self._export_unmounted_esp = False
        self.wifi_networks = []
        self.wifi_status = {'state': 'DISCONNECTED', 'ssid': '', 'ip': ''}
        self.wifi_busy = False
        self.wifi_busy_msg = ''
        self.work = Path(tempfile.mkdtemp(prefix='erhai-mb-'))
        self.esp = None
        self.part_mgr = None
        self._busy_thread = None
        self._busy_lock = threading.Lock()
        self.busy_title = ''
        self.busy_pct = 0
        self.busy_msg = ''
        # Automated Windows 11 ARM64 Deployment Wizard state
        self.wd_cands = None
        self.wd_esp_num = 0
        self.wd_win_num = 0
        self.wd_src_num = 0
        self.wd_isos = []
        self.wd_zips = []
        self.wd_iso_path = ''
        self.wd_zip_path = ''
        self.wd_editions = []
        self.wd_edition_index = 1
        self.wd_iso_meta = None
        self.wd_iso_err = ''
        self.wd_uefi_file = ''
        self.wd_format_win = True
        self.wd_inject_drivers = True
        self.wd_bypass_nro = True
        self.wd_desktop_tools = True
        self.wd_auto_cleanup = False
        self.wd_done = None

    def startup(self):
        self.send({'screen': 'splash', 'version': VERSION, 'status': '正在等待内部存储就绪…'})
        self.env.wait_storage()
        self.send({'screen': 'splash', 'version': VERSION, 'status': '正在挂载 macos_esp 并读取启动项…'})
        self.esp = self.env.mount_esp(write=True)
        for rel in (SLOTS_DIR, EFI_DIR, BACKUP_DIR):
            (self.esp / rel).mkdir(parents=True, exist_ok=True)
        self.send({'screen': 'splash', 'version': VERSION, 'status': '正在检查 boot_a 引导与备份…'})
        self._ensure_initial_backups()
        disk_ops = part_mgr.DeviceDiskOps(self.env, DISK) if self.env.is_device else part_mgr.MockDiskOps(self.env.root)
        self.part_mgr = part_mgr.PartitionManager(disk_ops, self.esp, TOOLS)

    def close(self):
        if self.usb_export is not None:
            try:
                self.stop_usb_export(force=True)
            except Exception:
                pass
        self.stop_web()
        self.env.umount_esp()
        shutil.rmtree(self.work, ignore_errors=True)

    def send(self, payload):
        line = json.dumps(payload, ensure_ascii=False) + '\n'
        with self._send_lock:
            self.ui_out.write(line)
            self.ui_out.flush()

    def touch_activity(self):
        if self.env.is_device and shutil.which('installer-mark'):
            subprocess.run(['installer-mark'], check=False)

    def config_path(self):
        return self.esp / 'EFI/UniXNU/unixnu.toml'

    def read_manifest(self):
        p = self.esp / MANIFEST_REL
        if p.is_file():
            try:
                return json.loads(p.read_text(encoding='utf-8'))
            except Exception:
                pass
        return {'slots': {}}

    def save_manifest(self, data):
        p = self.esp / MANIFEST_REL
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix('.tmp')
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        os.replace(tmp, p)
        subprocess.run(['sync'], check=False)

    def _ensure_initial_backups(self):
        try:
            bak_boot = self.esp / BACKUP_DIR / 'boot_a.orig.img'
            bak_uefi = self.esp / PRIMARY_UEFI_BAK
            if bak_boot.is_file() and bak_uefi.is_file():
                return
            live = self.work / 'init-boot_a.img'
            self.env.read_boot_a(live)
            if not bak_boot.is_file():
                copy_atomic(live, bak_boot)
            if not bak_uefi.is_file():
                info = self.boot_pack['parse_boot_image'](live.read_bytes())
                h = info.get('hooked')
                if h and h.get('uefi_shim'):
                    tmp = bak_uefi.with_name(bak_uefi.name + '.NEW')
                    tmp.write_bytes(h['uefi_shim'])
                    os.replace(tmp, bak_uefi)
            subprocess.run(['sync'], check=False)
        except Exception:
            pass

    def find_upstream_installer_dir(self):
        base = self.esp / 'EFI/erhai-installer'
        if not base.is_dir():
            return None
        candidates = []
        for d in sorted(base.iterdir(), reverse=True):
            if d.is_dir() and all((d / f).is_file() for f in ('Image', 'initramfs.img', 'erhai.dtb')):
                candidates.append(d)
        return candidates[0] if candidates else None

    def find_ubuntu_dir(self):
        for rel in ('EFI/erhai-linux', 'EFI/ubuntu', 'EFI/linux'):
            d = self.esp / rel
            if d.is_dir() and (d / 'Image').is_file():
                return d
        return None

    def find_overlay_xz(self):
        for p in (
            Path('/opt/erhai-multiboot/overlay.cpio.xz'),
            ROOT / 'out/overlay.cpio.xz',
        ):
            if p.is_file():
                return p
        return None

    def self_install_status(self):
        mdir = self.esp / MANAGER_DIR
        ver_file = mdir / 'version.txt'
        can_install = (self.find_upstream_installer_dir() is not None and self.find_overlay_xz() is not None)
        if all((mdir / f).is_file() for f in ('Image', 'initramfs.img', 'erhai.dtb', 'cmdline')):
            inst_ver = ver_file.read_text(encoding='utf-8').strip() if ver_file.is_file() else '0.1.0'
            status = 'installed' if inst_ver == VERSION else 'outdated'
            return {'status': status, 'installed_version': inst_ver, 'can_install': can_install}
        return {'status': 'not_installed', 'installed_version': '', 'can_install': can_install}

    def inspect_boot_a(self, manifest):
        dst = self.work / 'live-boot_a.img'
        try:
            self.env.read_boot_a(dst)
            info = self.boot_pack['parse_boot_image'](dst.read_bytes())
            h = info['hooked']
            if not h:
                return {
                    'kind': 'stock', 'android': True, 'slots': [],
                    'needs_repair': True,
                    'repair_reason': '当前 boot_a 为纯原厂安卓（缺少多系统启动菜单），点此可注入菜单并恢复槽位',
                }
            kind_label = 'STAGE0-MULTI-V1' if h['kind'] == 'multi' else 'STAGE0-META-V1'
            slots = [
                {'slot': idx, 'size_mib': round(s['size'] / (1 << 20), 2)}
                for idx, s in sorted(h['extras'].items())
            ]
            live_slot_ids = {s['slot'] for s in slots}
            missing = [
                int(k) for k, v in manifest.get('slots', {}).items()
                if int(k) not in live_slot_ids and (self.esp / v['file'].lstrip('/')).is_file()
            ]
            needs_repair = len(missing) > 0
            reason = f'检测到槽位 {",".join(map(str, sorted(missing)))} 未写入当前 boot_a（可能刚更新过系统）' if missing else ''
            return {
                'kind': kind_label, 'android': h['have_android'], 'slots': slots,
                'needs_repair': needs_repair, 'repair_reason': reason,
            }
        except Exception as exc:
            return {'kind': 'error', 'error': str(exc), 'slots': [], 'needs_repair': False, 'repair_reason': ''}

    def read_menu_state(self, manifest, boot_info):
        cfg = self.config_path()
        if not cfg.is_file():
            return {'default': '', 'timeout': 5, 'entries': [], 'raw_entries': []}
        doc = tomllib.loads(cfg.read_text(encoding='utf-8'))
        boot = doc.get('boot', {})
        slot_sizes = {s['slot']: s['size_mib'] for s in boot_info.get('slots', [])}
        manifest_slots = manifest.get('slots', {})
        entries = []
        raw_entries = doc.get('entry', [])

        for e in raw_entries:
            if self.menu_ctl['is_utility'](e):
                continue
            eid = e.get('id', '')
            etype = e.get('type', 'efi')
            path = e.get('path', '')
            args = e.get('args', '')
            slot_num = None
            if etype == 'efi' and path.lower().endswith('/slotboot.efi'):
                m = re.search(r'slot=(\d+)', args)
                if m:
                    slot_num = int(m[1])
            if slot_num is not None:
                kind = 'slot'
            elif etype == 'xnu':
                kind = 'macos'
            elif etype == 'action' and e.get('action') == 'android':
                kind = 'android'
            else:
                kind = etype

            # Human-readable subtitle (hide slotboot.efi internals!)
            if kind == 'slot':
                ms = manifest_slots.get(str(slot_num))
                fname = Path(ms['file']).name if ms and ms.get('file') else ''
                sz = slot_sizes.get(slot_num)
                sz_str = f' ({sz:.2f} MiB)' if sz is not None else ''
                if fname:
                    detail = f'槽位 {slot_num} · {fname}{sz_str}'
                else:
                    detail = f'槽位 {slot_num} · boot_a 内置镜像{sz_str}'
            elif kind == 'android':
                detail = '原厂 Android 系统（位于 boot_a）'
            elif kind == 'macos':
                detail = path or '/EFI/DARWIN/BOOT.BIN'
            elif path:
                detail = f'{path}  {args}'.strip()
            else:
                detail = f'id: {eid}'

            entries.append({
                'id': eid,
                'title': e.get('title', eid),
                'kind': kind,
                'path': path,
                'args': args,
                'slot': slot_num,
                'detail': detail,
                'is_default': eid == boot.get('default'),
                'removable': eid not in LOCKED_IDS,
            })
        return {
            'default': boot.get('default', ''),
            'timeout': int(boot.get('timeout', 5)),
            'entries': entries,
            'raw_entries': raw_entries,
        }

    def scan_manage_items(self, menu, manifest):
        by_id = {e['id']: e for e in menu['entries']}
        by_slot = {e['slot']: e for e in menu['entries'] if e['kind'] == 'slot' and e['slot'] is not None}
        by_path = {e['path']: e for e in menu['entries'] if e['kind'] == 'efi' and e['path']}
        manifest_slots = manifest.get('slots', {})

        # 1. Built-in / system items
        builtins = []
        # macOS
        me = by_id.get('macos')
        builtins.append({
            'id': 'macos',
            'title': me['title'] if me else 'macOS',
            'default_title': 'macOS',
            'in_menu': me is not None,
            'can_hide': False,
            'detail': '/EFI/DARWIN/BOOT.BIN',
        })
        # Android
        ae = by_id.get('android')
        builtins.append({
            'id': 'android',
            'title': ae['title'] if ae else 'Android',
            'default_title': 'Android',
            'in_menu': ae is not None,
            'can_hide': True,
            'detail': '原厂 Android 系统（隐藏后不影响系统，随时可开启）',
        })
        # Upstream Install and update
        inst_dir = self.find_upstream_installer_dir()
        ie = by_id.get('installer')
        if ie or inst_dir:
            builtins.append({
                'id': 'installer',
                'title': ie['title'] if ie else 'Install and update',
                'default_title': 'Install and update',
                'in_menu': ie is not None,
                'can_hide': True,
                'detail': ('/' + inst_dir.relative_to(self.esp).as_posix()) if inst_dir else (ie['path'] if ie else ''),
            })
        # MultiBoot Manager (if installed)
        mbe = by_id.get('multiboot')
        self_st = self.self_install_status()
        if mbe or self_st['status'] != 'not_installed':
            builtins.append({
                'id': 'multiboot',
                'title': mbe['title'] if mbe else 'MultiBoot Manager',
                'default_title': 'MultiBoot Manager',
                'in_menu': mbe is not None,
                'can_hide': True,
                'deletable': self_st['status'] != 'not_installed',
                'detail': f'/{MANAGER_DIR}/Image',
            })
        # Ubuntu / Linux (if present in menu or ESP)
        ue = by_id.get('linux')
        udir = self.find_ubuntu_dir()
        if ue or udir:
            builtins.append({
                'id': 'linux',
                'title': ue['title'] if ue else 'Ubuntu',
                'default_title': 'Ubuntu',
                'in_menu': ue is not None,
                'can_hide': True,
                'detail': ('/' + udir.relative_to(self.esp).as_posix()) if udir else (ue['path'] if ue else ''),
            })

        # 2. boot.img files in /EFI/MultiBoot/slots/
        slot_files = []
        sroot = self.esp / SLOTS_DIR
        if sroot.is_dir():
            for p in sorted(sroot.iterdir()):
                if not p.is_file() or p.name.endswith('.NEW'):
                    continue
                rel = f'/{SLOTS_DIR}/{p.name}'
                matched_slot = None
                matched_entry = None
                for k, info in manifest_slots.items():
                    if info.get('file') == rel:
                        s_idx = int(k)
                        if s_idx in by_slot:
                            matched_slot = s_idx
                            matched_entry = by_slot[s_idx]
                            break
                slot_files.append({
                    'name': p.name,
                    'path': rel,
                    'size': p.stat().st_size,
                    'size_str': fmt_mib(p.stat().st_size),
                    'in_menu': matched_entry is not None,
                    'entry_id': matched_entry['id'] if matched_entry else '',
                    'title': matched_entry['title'] if matched_entry else '',
                    'slot': matched_slot,
                    'deletable': True,
                })

        # 3. User .efi files in /EFI/**/*.efi
        efi_files = []
        efi_root = self.esp / 'EFI'
        if efi_root.is_dir():
            for p in sorted(efi_root.rglob('*.efi')):
                if p.name.lower() in ('unixnu.efi', 'unixnu.prev.efi', 'ext4dxe.efi', 'slotboot.efi'):
                    continue
                rel = '/' + p.relative_to(self.esp).as_posix()
                me_efi = by_path.get(rel)
                # Protect core DARWIN/UniXNU folders from accidental permanent deletion
                low = rel.lower()
                deletable = not (low.startswith('/efi/darwin/') or low.startswith('/efi/unixnu/'))
                efi_files.append({
                    'name': p.name,
                    'path': rel,
                    'size': p.stat().st_size,
                    'size_str': fmt_mib(p.stat().st_size),
                    'in_menu': me_efi is not None,
                    'entry_id': me_efi['id'] if me_efi else '',
                    'title': me_efi['title'] if me_efi else '',
                    'args': me_efi['args'] if me_efi else '',
                    'deletable': deletable,
                })

        return builtins, slot_files, efi_files

    def emit_state(self):
        bat, chg = self.env.power()
        # While USB block export is active (especially if macos_esp is exported & unmounted),
        # NEVER touch macos_esp from the tablet side! Emit a clean locked usb_export frame.
        if self.usb_export is not None:
            ux = self.usb_export.status()
            if self.usb_helper_web is not None:
                hp = self.usb_helper_web.port
                ip = ux.get('portal_ip') or usb_web.SERVER_IP
                ux['helper_url'] = f'http://{ip}' if hp == 80 else f'http://{ip}:{hp}'
                wip = self.wifi_status.get('ip') or ''
                ux['wifi_helper_url'] = (f'http://{wip}' if hp == 80 else f'http://{wip}:{hp}') if wip else ''
            self.send({
                'screen': 'usb_export',
                'version': VERSION,
                'battery': bat,
                'charging': chg,
                'usb_export': ux,
                'notice': self.notice,
                'error': self.error,
            })
            return

        manifest = self.read_manifest()
        boot_info = self.inspect_boot_a(manifest)
        menu = self.read_menu_state(manifest, boot_info)
        builtins, slot_files, efi_files = self.scan_manage_items(menu, manifest)
        payload = {
            'screen': self.screen,
            'version': VERSION,
            'battery': bat,
            'charging': chg,
            'default': menu['default'],
            'timeout': menu['timeout'],
            'saved_tag': self.saved_tag,
            'picker_max': PICKER_MAX_OS,
            'picker_overflow': len(menu['entries']) > PICKER_MAX_OS,
            'entries': menu['entries'],
            'builtin_items': builtins,
            'slot_files': slot_files,
            'efi_files': efi_files,
            'boot_a': boot_info,
            'self_install': self.self_install_status(),
            'web_active': self.web is not None,
            'web_url': self.web_url,
            'wifi_url': self.wifi_url,
            'web_volumes': [
                {'id': v['id'], 'label': v['label'], 'fs': v['fs'], 'size_str': v.get('size_str', '')}
                for v in self.web_volumes
            ],
            'web_uploads': self.web.uploads if self.web else 0,
            'web_last': self.web.last_file if self.web else '',
            'wifi_status': self.wifi_status,
            'wifi_networks': self.wifi_networks,
            'wifi_busy': self.wifi_busy,
            'wifi_busy_msg': self.wifi_busy_msg,
            'notice': self.notice,
            'error': self.error,
        }
        if self.screen == 'partitions' and self.part_mgr is not None:
            try:
                payload['storage'] = self.part_mgr.inspect()
            except Exception as exc:
                payload['storage'] = {'disk_str': '?', 'bars': [], 'items': [], 'error': str(exc)}
        elif self.screen == 'windeploy':
            payload['windeploy'] = self._build_windeploy_payload(slot_files)
        elif self.screen == 'part_busy':
            payload['busy_title'] = self.busy_title
            payload['busy_pct'] = self.busy_pct
            payload['busy_msg'] = self.busy_msg
        self.send(payload)

    def _run_storage_job(self, title, fn, return_screen='partitions'):
        """Run a long storage/SHNGDATA/deploy job in a background thread while streaming part_busy frames."""
        with self._busy_lock:
            if self._busy_thread and self._busy_thread.is_alive():
                return
            self.screen = 'part_busy'
            self.busy_title = title
            self.busy_pct = 0
            self.busy_msg = '正在准备…'
            self.notice = ''
            self.error = ''
            self.emit_state()

            def progress(pct, msg):
                self.touch_activity()
                self.busy_pct = int(pct)
                self.busy_msg = msg
                self.send({
                    'screen': 'part_busy',
                    'version': VERSION,
                    'busy_title': self.busy_title,
                    'busy_pct': self.busy_pct,
                    'busy_msg': self.busy_msg,
                })

            def worker():
                try:
                    msg = fn(progress)
                    self.notice = msg
                    self.error = ''
                except Exception as exc:
                    self.error = str(exc)
                    self.notice = ''
                finally:
                    self.screen = return_screen
                    self.emit_state()

            self._busy_thread = threading.Thread(target=worker, daemon=True)
            self._busy_thread.start()

    @contextlib.contextmanager
    def _open_part_fs(self, part):
        """Open a tail partition as PosixPartFs or userspace NtfsPartFs, unmounting cleanly on exit."""
        fs_type = (part.get('fs') or '').upper()
        if not self.env.is_device:
            mdir = self.env.root / f'mock_fs_part{part["number"]}'
            mdir.mkdir(parents=True, exist_ok=True)
            yield win_deploy.PosixPartFs(mdir)
            return
        dev = part['dev']
        if fs_type == 'NTFS':
            subprocess.run(['blockdev', '--setrw', DISK], check=False)
            subprocess.run(['blockdev', '--setrw', dev], check=False)
            yield win_deploy.NtfsPartFs(dev, erhai_ntfs_bin=self.find_erhai_ntfs())
            subprocess.run(['sync'], check=False)
            return
        mnt = Path(f'/run/mb-wd-{part["number"]}')
        mnt.mkdir(parents=True, exist_ok=True)
        subprocess.run(['umount', str(mnt)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        subprocess.run(['blockdev', '--setrw', DISK], check=False)
        subprocess.run(['blockdev', '--setrw', dev], check=False)
        if fs_type == 'FAT32':
            cmd = ['mount', '-t', 'vfat', '-o', 'rw,utf8', dev, str(mnt)]
        elif fs_type == 'EXT4':
            cmd = ['mount', '-t', 'ext4', '-o', 'rw', dev, str(mnt)]
        else:
            raise RuntimeError(f'分区 #{part["number"]} ({fs_type}) 不支持读写挂载')
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f'挂载分区 #{part["number"]} 失败：{(r.stderr or r.stdout).strip()}')
        try:
            yield win_deploy.PosixPartFs(mnt)
        finally:
            subprocess.run(['sync'], check=False)
            subprocess.run(['umount', str(mnt)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)

    def _wd_refresh(self, rescan_files=True, reinspect_iso=True):
        cands = self.part_mgr.deploy_tail_candidates()
        self.wd_cands = cands
        esp_parts = cands['esp_parts']
        win_parts = cands['win_parts']
        src_parts = cands['src_parts']

        if not any(p['number'] == self.wd_esp_num for p in esp_parts):
            pref = next((p for p in esp_parts if 'esp' in p['name'].lower()), None)
            self.wd_esp_num = (pref or esp_parts[0])['number'] if esp_parts else 0
        if not any(p['number'] == self.wd_win_num for p in win_parts):
            pref = next((p for p in win_parts if 'win' in p['name'].lower()), None)
            self.wd_win_num = (pref or win_parts[0])['number'] if win_parts else 0
        if not any(p['number'] == self.wd_src_num for p in src_parts) or (
            self.wd_src_num == self.wd_win_num and any(p['number'] != self.wd_win_num for p in src_parts)
        ):
            other = [p for p in src_parts if p['number'] != self.wd_win_num]
            self.wd_src_num = other[0]['number'] if other else (src_parts[0]['number'] if src_parts else 0)

        src_part = next((p for p in src_parts if p['number'] == self.wd_src_num), None)
        if rescan_files:
            self.wd_isos = []
            self.wd_zips = []
            self.wd_iso_err = ''
            if src_part:
                try:
                    with self._open_part_fs(src_part) as sfs:
                        found = win_deploy.scan_deploy_sources(sfs)
                    self.wd_isos = found['isos']
                    self.wd_zips = found['zips']
                except Exception as exc:
                    self.wd_iso_err = f'扫描暂存分区失败：{exc}'
            if not any(x['path'] == self.wd_iso_path for x in self.wd_isos):
                self.wd_iso_path = self.wd_isos[0]['path'] if self.wd_isos else ''
            if self.wd_zip_path and not any(x['path'] == self.wd_zip_path for x in self.wd_zips):
                self.wd_zip_path = ''
            if not self.wd_zip_path and self.wd_zips:
                pref_z = next(
                    (z for z in self.wd_zips if any(k in z['name'].lower() for k in ('erhai', 'woa', 'driver'))),
                    self.wd_zips[0],
                )
                self.wd_zip_path = pref_z['path']

        if reinspect_iso:
            self.wd_editions = []
            self.wd_iso_meta = None
            if src_part and self.wd_iso_path:
                self.wd_iso_err = ''
                try:
                    with self._open_part_fs(src_part) as sfs:
                        meta = win_deploy.inspect_iso_windows(sfs, self.wd_iso_path)
                    self.wd_iso_meta = meta
                    self.wd_editions = meta['editions']
                    if not any(e['index'] == self.wd_edition_index for e in self.wd_editions):
                        self.wd_edition_index = self.wd_editions[0]['index'] if self.wd_editions else 1
                except Exception as exc:
                    self.wd_iso_err = str(exc)

    def _build_windeploy_payload(self, slot_files):
        cands = self.wd_cands or {'disk_guid': '', 'esp_parts': [], 'win_parts': [], 'src_parts': [], 'tail_parts': []}
        same_stage = bool(self.wd_src_num and self.wd_src_num == self.wd_win_num)
        ready = bool(
            self.wd_esp_num and self.wd_win_num and self.wd_src_num
            and not same_stage
            and self.wd_iso_path and self.wd_iso_meta and not self.wd_iso_err
        )
        # Format ISO/ZIP sizes for crisp display
        isos_ui = [{**x, 'size_str': part_mgr.fmt_cap(x['size'])} for x in self.wd_isos]
        zips_ui = [{**x, 'size_str': part_mgr.fmt_cap(x['size'])} for x in self.wd_zips]
        return {
            'disk_guid': cands.get('disk_guid', ''),
            'esp_parts': cands.get('esp_parts', []),
            'win_parts': cands.get('win_parts', []),
            'src_parts': cands.get('src_parts', []),
            'esp_num': self.wd_esp_num,
            'win_num': self.wd_win_num,
            'src_num': self.wd_src_num,
            'same_stage': same_stage,
            'isos': isos_ui,
            'zips': zips_ui,
            'iso_path': self.wd_iso_path,
            'zip_path': self.wd_zip_path,
            'editions': self.wd_editions,
            'edition_index': self.wd_edition_index,
            'iso_err': self.wd_iso_err,
            'iso_install_name': (self.wd_iso_meta or {}).get('install_name', ''),
            'iso_install_str': part_mgr.fmt_cap((self.wd_iso_meta or {}).get('install_size', 0)) if self.wd_iso_meta else '',
            'uefi_files': [{'name': s['name'], 'path': s['path'], 'in_menu': s['in_menu'], 'slot': s['slot']} for s in slot_files],
            'uefi_file': self.wd_uefi_file,
            'format_win': bool(self.wd_format_win and not same_stage),
            'inject_drivers': self.wd_inject_drivers,
            'bypass_nro': self.wd_bypass_nro,
            'desktop_tools': self.wd_desktop_tools,
            'auto_cleanup': self.wd_auto_cleanup,
            'ready': ready,
            'done': self.wd_done,
        }

    def _run_windeploy_job(self):
        cands = self.part_mgr.deploy_tail_candidates()
        disk_guid = cands['disk_guid']
        if not disk_guid:
            raise RuntimeError('未能读取内部存储 GPT Disk GUID')
        esp_part = next((p for p in cands['esp_parts'] if p['number'] == self.wd_esp_num), None)
        win_part = next((p for p in cands['win_parts'] if p['number'] == self.wd_win_num), None)
        src_part = next((p for p in cands['src_parts'] if p['number'] == self.wd_src_num), None)
        if not esp_part or not win_part or not src_part:
            raise ValueError('请先选择有效的目标 ESP (FAT32)、Windows (NTFS) 与安装包所在分区（均须位于 macOS 之后）')
        if src_part['number'] == win_part['number']:
            raise ValueError('免 WinPE 直写模式要求「安装包分区」与「目标 Windows 分区」分开（三分区模式），请先选择独立的第三分区存放 ISO')
        if not win_part.get('unique_guid'):
            raise RuntimeError(f'目标 Windows 分区 #{win_part["number"]} 缺少 GPT Partition Unique GUID')
        if not self.wd_iso_path:
            raise ValueError('请先选择 Windows 11 ARM64 ISO 镜像文件')

        iso_path = self.wd_iso_path
        zip_path = self.wd_zip_path if self.wd_inject_drivers else ''
        edition_index = int(self.wd_edition_index or 1)
        fmt_win = bool(self.wd_format_win)
        inject_drv = bool(self.wd_inject_drivers and zip_path)
        bypass_nro = bool(self.wd_bypass_nro)
        desktop_tools = bool(self.wd_desktop_tools)
        uefi_file = self.wd_uefi_file

        def _job(cb):
            fmt_cb = None
            if fmt_win and self.env.is_device:
                fmt_cb = lambda: self.part_mgr.ops.format_partition(win_part['number'], 'ntfs', label='Windows')

            with self._open_part_fs(esp_part) as esp_fs:
                # Clean any stale WinPE staging files from earlier tests on target ESP
                if isinstance(esp_fs, win_deploy.PosixPartFs):
                    for stale in list(esp_fs.root.glob('_erhai_esp_*.tag')):
                        stale.unlink(missing_ok=True)
                    (esp_fs.root / 'boot/boot.sdi').unlink(missing_ok=True)
                with self._open_part_fs(src_part) as src_fs:
                    with self._open_part_fs(win_part) as win_fs:
                        win_target = win_part['dev'] if self.env.is_device else str(win_fs.root)
                        res = win_deploy.deploy_windows_direct(
                            disk_guid=disk_guid,
                            esp_fs=esp_fs, esp_part=esp_part,
                            win_target=win_target,
                            win_fs=win_fs, win_part=win_part,
                            src_fs=src_fs, src_part=src_part,
                            iso_path=iso_path,
                            edition_index=edition_index,
                            driver_zip_path=zip_path,
                            format_win_cb=fmt_cb,
                            inject_drivers=inject_drv,
                            bypass_nro=bypass_nro,
                            desktop_tools=desktop_tools,
                            progress_cb=cb,
                        )

            uefi_wired = ''
            if uefi_file:
                img_path = self.esp / uefi_file.lstrip('/')
                if img_path.is_file():
                    cb(97, f'正在将 WoA UEFI ({img_path.name}) 写入 boot_a 并添加启动项...')
                    manifest = self.read_manifest()
                    slots_map = manifest.setdefault('slots', {})
                    chosen_slot = None
                    for k, info in slots_map.items():
                        if info.get('file') == uefi_file:
                            chosen_slot = int(k)
                            break
                    if chosen_slot is None:
                        for cand_s in range(4):
                            if str(cand_s) not in slots_map:
                                chosen_slot = cand_s
                                break
                    if chosen_slot is None:
                        chosen_slot = 0
                    self.repack_boot_a({chosen_slot: img_path})
                    self.ensure_slotboot_efi()
                    cfg = self.config_path()
                    text = cfg.read_text(encoding='utf-8')
                    entry = self.menu_ctl['render_entry']([
                        ('id', 'windows'), ('title', 'Windows 11'), ('type', 'efi'),
                        ('path', SLOTBOOT_REL), ('args', f'slot={chosen_slot}'),
                    ])
                    updated = self.menu_ctl['upsert_entry'](text, 'windows', entry)
                    self.menu_ctl['write_atomic'](cfg, updated)
                    slots_map[str(chosen_slot)] = {'id': 'windows', 'title': 'Windows 11', 'file': uefi_file}
                    self.save_manifest(manifest)
                    uefi_wired = f'已自动写入槽位 {chosen_slot} 并添加「Windows 11」启动项'

            cb(100, 'Windows 11 直写部署全部完成！')
            self.wd_done = {
                'esp': f'#{esp_part["number"]} {esp_part["name"]}',
                'win': f'#{win_part["number"]} {win_part["name"]}',
                'src': f'#{src_part["number"]} {src_part["name"]}',
                'iso': Path(iso_path).name,
                'edition_index': edition_index,
                'inf_count': res['inf_count'],
                'cer_count': res['cer_count'],
                'uefi_wired': uefi_wired,
            }
            return 'Windows 11 ARM64 已直接写入目标分区（免 WinPE）！重启并在开机菜单选 Windows 11 即可自动安装驱动并进入 OOBE。'

        self._run_storage_job('正在直写部署 Windows 11 ARM64', _job, return_screen='windeploy')

    def repack_boot_a(self, slot_updates, remove_slots=()):
        """Repack boot_a with updated extra slots, verify SHA-256 read-back, and mark A-slot successful."""
        live = self.work / 'pack-in.img'
        out = self.work / 'pack-out.img'
        self.env.read_boot_a(live)

        live_info = self.boot_pack['parse_boot_image'](live.read_bytes())
        stage0 = ROOT / 'out/stage0-multi.bin'
        if not stage0.is_file():
            stage0 = Path('/opt/erhai-multiboot/stage0-multi.bin')
        board = Path('/opt/erhai/src/boards/erhai/board.toml')
        gop = Path('/opt/erhai/src/boards/erhai/gop.toml')
        avb = Path('/opt/erhai/src/tools/build-support/avbtool.py')
        if not board.is_file():
            repo = Path(os.environ.get('ERHAI_MACOS_REPO', ROOT.parent / 'onepluspad-2pro-macos'))
            board = repo / 'boards/erhai/board.toml'
            gop = repo / 'boards/erhai/gop.toml'
            avb = repo / 'tools/build-support/avbtool.py'

        cmd = [
            sys.executable, str(TOOLS / 'boot-pack.py'), 'pack',
            '--base-boot', str(live),
            '--stage0', str(stage0),
            '--board', str(board),
            '--gop', str(gop),
            '--avbtool', str(avb),
            '-o', str(out),
        ]
        # If current boot_a was overwritten by stock Android, inject our backed-up Primary UEFI!
        if not live_info.get('hooked'):
            uefi_bak = self.esp / PRIMARY_UEFI_BAK
            if not uefi_bak.is_file():
                raise RuntimeError('当前 boot_a 缺少启动菜单且未找到 Primary UEFI 备份，请先用上游安装器恢复一次引导')
            cmd += ['--uefi', str(uefi_bak)]

        for idx, path in slot_updates.items():
            cmd += ['--slot', f'{idx}={path}']
        for idx in remove_slots:
            cmd += ['--remove-slot', str(idx)]

        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError((res.stderr or res.stdout).strip() or 'boot-pack.py failed')

        self.env.write_boot_a(out)
        self.env.mark_boot_success()

    def ensure_slotboot_efi(self):
        src = ROOT / 'out/slotboot.efi'
        if not src.is_file():
            src = Path('/opt/erhai-multiboot/slotboot.efi')
        dst = self.esp / SLOTBOOT_REL.lstrip('/')
        if not dst.is_file() or sha256_file(dst) != sha256_file(src):
            copy_atomic(src, dst)
            subprocess.run(['sync'], check=False)

    def do_install_self(self):
        inst_dir = self.find_upstream_installer_dir()
        if not inst_dir:
            raise RuntimeError('未在 macos_esp 找到上游安装器内核 (/EFI/erhai-installer/)')
        overlay_xz = self.find_overlay_xz()
        if not overlay_xz:
            raise RuntimeError('缺少管理器覆盖包 (overlay.cpio.xz)')

        mdir = self.esp / MANAGER_DIR
        mdir.mkdir(parents=True, exist_ok=True)
        copy_atomic(inst_dir / 'Image', mdir / 'Image')
        copy_atomic(inst_dir / 'erhai.dtb', mdir / 'erhai.dtb')

        # Build concatenated initramfs: base XZ initramfs + 4-byte NUL align + uncompressed overlay cpio
        # Linux init/initramfs.c natively unpacks multi-archive initramfs streams in order (later files win).
        overlay_cpio = lzma.decompress(overlay_xz.read_bytes())
        dst_initrd = mdir / 'initramfs.img'
        tmp_initrd = mdir / 'initramfs.img.NEW'
        h = hashlib.sha256()
        with (inst_dir / 'initramfs.img').open('rb') as src_f, tmp_initrd.open('wb') as out_f:
            total = 0
            while chunk := src_f.read(2 << 20):
                out_f.write(chunk)
                h.update(chunk)
                total += len(chunk)
            pad = (-total) & 3
            if pad:
                z = b'\0' * pad
                out_f.write(z)
                h.update(z)
            out_f.write(overlay_cpio)
            h.update(overlay_cpio)
            out_f.flush()
            os.fsync(out_f.fileno())
        os.replace(tmp_initrd, dst_initrd)

        base_cmd = (inst_dir / 'cmdline').read_text(encoding='utf-8').strip() if (inst_dir / 'cmdline').is_file() else (
            'rdinit=/init erhai.installer=1 console=tty0 panic=10 softlockup_panic=1 cpuidle.off=1 deferred_probe_timeout=-1'
        )
        new_sha = h.hexdigest()
        cmdline = re.sub(r'\berhai\.initrd_sha256=[0-9a-fA-F]+\b', f'erhai.initrd_sha256={new_sha}', base_cmd)
        if 'erhai.initrd_sha256=' not in cmdline:
            cmdline = f'{cmdline} erhai.initrd_sha256={new_sha}'
        (mdir / 'cmdline').write_text(cmdline + '\n', encoding='utf-8')
        (mdir / 'version.txt').write_text(VERSION + '\n', encoding='utf-8')

        cfg = self.config_path()
        entry = self.menu_ctl['render_entry']([
            ('id', 'multiboot'),
            ('title', 'MultiBoot Manager'),
            ('type', 'linux'),
            ('path', f'/{MANAGER_DIR}/Image'),
            ('initrd', f'/{MANAGER_DIR}/initramfs.img'),
            ('dtb', f'/{MANAGER_DIR}/erhai.dtb'),
            ('args_file', f'/{MANAGER_DIR}/cmdline'),
        ])
        updated = self.menu_ctl['upsert_entry'](cfg.read_text(encoding='utf-8'), 'multiboot', entry)
        self.menu_ctl['write_atomic'](cfg, updated)
        subprocess.run(['sync'], check=False)

    def _remove_menu_entry(self, eid, allow_builtin=False):
        if eid in LOCKED_IDS:
            raise ValueError(f'核心系统 {eid} 不可移除')
        manifest = self.read_manifest()
        boot_info = self.inspect_boot_a(manifest)
        menu = self.read_menu_state(manifest, boot_info)
        target_entry = next((e for e in menu['entries'] if e['id'] == eid), None)
        if not target_entry:
            return
        cfg = self.config_path()
        updated = self.menu_ctl['remove_entry'](cfg.read_text(encoding='utf-8'), eid)
        self.menu_ctl['write_atomic'](cfg, updated)
        if target_entry['kind'] == 'slot' and target_entry['slot'] is not None:
            slot = target_entry['slot']
            self.repack_boot_a({}, remove_slots=(slot,))
            manifest.get('slots', {}).pop(str(slot), None)
            self.save_manifest(manifest)

    def find_erhai_ntfs(self):
        for p in (
            Path('/bin/erhai-ntfs'),
            ROOT / 'out/ntfs/host/erhai-ntfs',
            ROOT / 'out/ntfs/erhai-ntfs',
        ):
            if p.is_file() and os.access(p, os.X_OK):
                return str(p)
        return None

    def start_web(self):
        if self.web is not None:
            return
        self.wifi_status = self.env.wifi_status()
        if self.env.is_device:
            ok, url = self.env.start_usb_net()
            self.web_url = url or 'http://172.16.42.1'
        else:
            self.web_url = f'http://{self.env.bind_host}:{self.env.web_port}'
        ntfs_bin = self.find_erhai_ntfs()
        if self.part_mgr is not None:
            vols, mounts = self.part_mgr.mount_web_volumes(self.esp, ntfs_bin=ntfs_bin)
        else:
            vols, mounts = None, []
        self.web_volumes = vols or []
        self._web_mounts = mounts
        self.web = usb_web.EspWebServer(
            self.esp, port=self.env.web_port, bind_host=self.env.bind_host,
            on_change=lambda _msg: self.emit_state(),
            volumes=vols,
        )
        self.web.start()
        if not self.env.is_device:
            self.web_url = f'http://{self.env.bind_host}:{self.web.port}'
        wip = self.wifi_status.get('ip') or ''
        self.wifi_url = (f'http://{wip}' if self.web.port == 80 else f'http://{wip}:{self.web.port}') if wip else ''

    def stop_web(self):
        if self.web:
            self.web.stop()
            self.web = None
        if self._web_mounts and self.part_mgr is not None:
            self.part_mgr.unmount_web_volumes(self._web_mounts)
            self._web_mounts = []
        self.web_volumes = []
        if self.env.is_device:
            self.env.stop_usb_net()
        self.web_url = ''
        self.wifi_url = ''

    def start_usb_export(self, numbers):
        if self.usb_export is not None:
            return
        self.stop_web()
        self.wifi_status = self.env.wifi_status()
        exports, includes_esp = self.part_mgr.resolve_export_partitions(numbers)
        if includes_esp:
            self.env.umount_esp()
            self._export_unmounted_esp = True
        try:
            portal_ip = usb_web.SERVER_IP if self.env.is_device else self.env.bind_host
            srv = usb_block.UsbBlockExport(
                exports,
                bind_host=self.env.bind_host,
                portal_ip=portal_ip,
                nbd_port=self.env.nbd_port,
                iscsi_port=self.env.iscsi_port,
                on_change=self.emit_state,
            )
            srv.start()
            helper = usb_web.UsbExportHelperWebServer(
                srv.status, port=self.env.helper_port, bind_host=self.env.bind_host,
            )
            try:
                helper.start()
            except OSError:
                helper = None
            if self.env.is_device:
                Path('/run/installer-hold').touch(exist_ok=True)
                self.env.start_usb_net()
            self.usb_export = srv
            self.usb_helper_web = helper
            self.screen = 'usb_export'
        except Exception:
            if self._export_unmounted_esp:
                if hasattr(self.env, '_esp_checked'):
                    self.env._esp_checked = False
                self.env.mount_esp(write=True)
                self._export_unmounted_esp = False
            raise

    def stop_usb_export(self, force=False):
        if self.usb_export is None:
            return
        if self.usb_export.active_clients > 0 and not force:
            raise RuntimeError('电脑仍有活跃挂载连接，请先在电脑端安全弹出并断开连接后再结束！')
        if self.usb_helper_web is not None:
            self.usb_helper_web.stop()
            self.usb_helper_web = None
        srv = self.usb_export
        srv.stop(force=force)
        self.usb_export = None
        if self.env.is_device:
            self.env.stop_usb_net()
            Path('/run/installer-hold').unlink(missing_ok=True)
        if self._export_unmounted_esp:
            if hasattr(self.env, '_esp_checked'):
                self.env._esp_checked = False
            self.env.mount_esp(write=True)
            self._export_unmounted_esp = False
        self.screen = 'partitions'

    def _run_wifi_scan(self):
        if self.wifi_busy:
            return
        self.wifi_busy = True
        self.wifi_busy_msg = '正在扫描附近 Wi-Fi 热点…'
        self.emit_state()

        def worker():
            try:
                self.wifi_status = self.env.wifi_status()
                self.wifi_networks = self.env.wifi_scan()
            except Exception as exc:
                self.error = f'扫描 Wi-Fi 失败：{exc}'
            finally:
                self.wifi_busy = False
                self.wifi_busy_msg = ''
                self.emit_state()

        threading.Thread(target=worker, daemon=True).start()

    def _run_wifi_connect(self, ssid, psk):
        if self.wifi_busy:
            return
        self.wifi_busy = True
        self.wifi_busy_msg = f'正在连接 {ssid} …'
        self.emit_state()

        def worker():
            try:
                self.wifi_status = self.env.wifi_connect(ssid, psk)
                self.notice = f'已连接 Wi-Fi：{self.wifi_status.get("ssid")}（{self.wifi_status.get("ip")}）'
                self.error = ''
            except Exception as exc:
                self.error = str(exc)
                self.notice = ''
            finally:
                self.wifi_busy = False
                self.wifi_busy_msg = ''
                self.emit_state()

        threading.Thread(target=worker, daemon=True).start()

    def handle(self, msg):
        self.touch_activity()
        self.notice = ''
        self.error = ''
        self.saved_tag = ''
        action = msg.get('action', '')
        try:
            # Hard exit lock: while ANY partition is exported to PC over USB,
            # refuse ALL navigation, disk edits, and power actions until unmounted & stopped!
            if self.usb_export is not None:
                if action == 'usb_export_stop':
                    force = bool(msg.get('force', False))
                    self.stop_usb_export(force=force)
                    self.notice = '已安全结束 USB 磁盘挂载并释放 USB 网卡' if not force else '已强制断开 USB 磁盘挂载并同步缓存'
                elif action == 'usb_export_refresh':
                    pass
                else:
                    self.error = '当前有分区正在通过 USB 挂载给电脑！请先在电脑端断开连接并点击「结束 USB 挂载」，才可以退出。'
                self.emit_state()
                return True

            if action in ('refresh', 'home'):
                self.screen = 'home'
            elif action in ('usb_export_stop', 'usb_export_refresh'):
                # Idempotent guard if a duplicate stop tap arrives right after export closed
                self.screen = 'partitions'
            elif action in ('open_manage', 'open_add'):
                self.screen = 'manage'
            elif action == 'open_partitions':
                self.screen = 'partitions'
            elif action == 'open_windeploy':
                self.stop_web()
                self.wd_done = None
                self._wd_refresh(rescan_files=True, reinspect_iso=True)
                # Auto-suggest WoA UEFI .img only if none is already in the boot menu
                manifest = self.read_manifest()
                boot_info = self.inspect_boot_a(manifest)
                menu = self.read_menu_state(manifest, boot_info)
                _, slot_files, _ = self.scan_manage_items(menu, manifest)
                if not any(s['in_menu'] for s in slot_files):
                    woa_cand = next((s['path'] for s in slot_files if any(k in s['name'].lower() for k in ('woa', 'uefi', 'erhai'))), '')
                    self.wd_uefi_file = woa_cand
                else:
                    self.wd_uefi_file = ''
                self.screen = 'windeploy'
            elif action == 'windeploy_rescan':
                self.wd_done = None
                self._wd_refresh(rescan_files=True, reinspect_iso=True)
                self.notice = '已重新扫描尾部分区与镜像文件'
            elif action == 'windeploy_select':
                self.wd_done = None
                old_src = self.wd_src_num
                old_iso = self.wd_iso_path
                if 'esp_num' in msg:
                    self.wd_esp_num = int(msg['esp_num'])
                if 'win_num' in msg:
                    self.wd_win_num = int(msg['win_num'])
                if 'src_num' in msg:
                    self.wd_src_num = int(msg['src_num'])
                if 'iso_path' in msg:
                    self.wd_iso_path = (msg.get('iso_path') or '').strip()
                if 'zip_path' in msg:
                    self.wd_zip_path = (msg.get('zip_path') or '').strip()
                if 'edition_index' in msg:
                    self.wd_edition_index = int(msg['edition_index'])
                if 'uefi_file' in msg:
                    self.wd_uefi_file = (msg.get('uefi_file') or '').strip()
                if 'format_win' in msg:
                    self.wd_format_win = bool(msg['format_win'])
                if 'inject_drivers' in msg:
                    self.wd_inject_drivers = bool(msg['inject_drivers'])
                if 'bypass_nro' in msg:
                    self.wd_bypass_nro = bool(msg['bypass_nro'])
                if 'desktop_tools' in msg:
                    self.wd_desktop_tools = bool(msg['desktop_tools'])
                if 'auto_cleanup' in msg:
                    self.wd_auto_cleanup = bool(msg['auto_cleanup'])
                rescan = (self.wd_src_num != old_src)
                reinspect = rescan or (self.wd_iso_path != old_iso)
                if rescan or reinspect:
                    self._wd_refresh(rescan_files=rescan, reinspect_iso=reinspect)
            elif action == 'windeploy_start':
                self._run_windeploy_job()
                return True
            elif action == 'part_rename':
                num = int(msg['number'])
                new_name = (msg.get('name') or '').strip()
                clean = self.part_mgr.rename_tail_partition(num, new_name)
                self.notice = f'已将尾部分区 #{num} 重命名为 {clean}'
            elif action == 'usb_export_start':
                nums = msg.get('numbers') or []
                self.start_usb_export(nums)
                self.notice = f'已通过 USB 暴露 {len(self.usb_export.exports_meta)} 个分区（NBD + iSCSI），请在电脑端连接'
            elif action == 'part_delete':
                num = int(msg['number'])
                name = self.part_mgr.delete_tail_partition(num)
                self.notice = f'已删除尾部分区 #{num} ({name})，空间已释放'
            elif action == 'part_format':
                num = int(msg['number'])
                fs_kind = msg['fs']
                label = (msg.get('label') or '').strip()
                def _job_fmt(cb):
                    cb(25, f'正在格式化分区 #{num} ({fs_kind})…')
                    name = self.part_mgr.format_tail_partition(num, fs_kind, label=label)
                    cb(100, '格式化完成')
                    return f'已格式化尾部分区 #{num} ({name})'
                self._run_storage_job(f'正在格式化分区 #{num}', _job_fmt)
                return True
            elif action == 'part_create':
                first_lba = int(msg['first_lba'])
                size_mib = int(msg.get('size_mib', 0))
                name = (msg.get('name') or '').strip()
                fs_kind = msg.get('fs', 'fat32')
                def _job_new(cb):
                    cb(25, f'正在创建并格式化分区 {name}…')
                    num, cname, sz = self.part_mgr.create_tail_partition(first_lba, size_mib, name, fs_kind)
                    cb(100, '创建完成')
                    return f'已新建分区 #{num} {cname} ({part_mgr.fmt_cap(sz)})'
                self._run_storage_job(f'正在创建分区 {name}', _job_new)
                return True
            elif action == 'shng_shrink':
                new_mib = int(msg['new_size_mib'])
                def _job_shrink(cb):
                    plan = self.part_mgr.shrink_macos(new_mib, progress_cb=cb)
                    return f'SHNGDATA 已无损缩容至 {plan["new_part_bytes"] / part_mgr.GIB:.1f} GiB，尾部空闲空间已释放！'
                self._run_storage_job('正在无损缩容 macOS (SHNGDATA)', _job_shrink)
                return True
            elif action == 'shng_grow':
                target_mib = int(msg.get('target_part_mib', 0))
                def _job_grow(cb):
                    plan = self.part_mgr.grow_macos(target_part_mib=target_mib or None, progress_cb=cb)
                    gib = plan['new_logical'] / part_mgr.GIB
                    return f'SHNGDATA 已扩容至 {gib:.1f} GiB！进入 macOS 后执行 sudo diskutil apfs resizeContainer disk2s2 0 即可吃满！'
                self._run_storage_job('正在无损扩容 macOS (SHNGDATA)', _job_grow)
                return True
            elif action == 'open_web':
                self.start_web()
                self.screen = 'web'
            elif action == 'open_wifi':
                self.stop_web()
                self.screen = 'wifi'
                self.wifi_status = self.env.wifi_status()
                self._run_wifi_scan()
                return True
            elif action == 'wifi_scan':
                self._run_wifi_scan()
                return True
            elif action == 'wifi_connect':
                ssid = (msg.get('ssid') or '').strip()
                psk = msg.get('psk') or ''
                self._run_wifi_connect(ssid, psk)
                return True
            elif action == 'wifi_disconnect':
                self.wifi_status = self.env.wifi_disconnect()
                self.notice = '已断开 Wi-Fi 连接'
            elif action == 'close_web':
                self.stop_web()
                self.screen = 'home'
            elif action in ('close_web_to_manage', 'close_web_to_add'):
                self.stop_web()
                self.screen = 'manage'
            elif action == 'set_default':
                target = msg['id']
                cfg = self.config_path()
                updated = self.menu_ctl['set_boot_key'](
                    cfg.read_text(encoding='utf-8'), 'default',
                    self.menu_ctl['toml_quote'](target, 'default'),
                )
                self.menu_ctl['write_atomic'](cfg, updated)
                self.saved_tag = 'default'
                self.notice = f'默认启动项已设为 {target}'
            elif action == 'set_timeout':
                sec = int(msg['seconds'])
                cfg = self.config_path()
                updated = self.menu_ctl['set_boot_key'](cfg.read_text(encoding='utf-8'), 'timeout', str(sec))
                self.menu_ctl['write_atomic'](cfg, updated)
                self.saved_tag = 'timeout'
                self.notice = f'菜单倒计时已设为 {sec} 秒' if sec >= 0 else '菜单倒计时已设为不自动启动'
            elif action == 'move_entry':
                eid = msg['id']
                direction = int(msg['dir'])
                cfg = self.config_path()
                updated = self.menu_ctl['move_entry'](cfg.read_text(encoding='utf-8'), eid, direction)
                self.menu_ctl['write_atomic'](cfg, updated)
                self.saved_tag = 'order'
                self.notice = '已调整启动菜单顺序'
            elif action in ('remove_entry', 'delete_entry'):
                eid = msg['id']
                self._remove_menu_entry(eid)
                self.notice = f'已从启动菜单移除 {eid}（ESP 原文件已保留）'
            elif action == 'install_self':
                self.do_install_self()
                self.notice = f'已将 MultiBoot Manager v{VERSION} 安装到启动菜单'
            elif action == 'uninstall_self':
                mdir = self.esp / MANAGER_DIR
                cfg = self.config_path()
                text = cfg.read_text(encoding='utf-8')
                doc = tomllib.loads(text)
                if any(e.get('id') == 'multiboot' for e in doc.get('entry', [])):
                    updated = self.menu_ctl['remove_entry'](text, 'multiboot')
                    self.menu_ctl['write_atomic'](cfg, updated)
                if mdir.is_dir():
                    shutil.rmtree(mdir)
                subprocess.run(['sync'], check=False)
                self.notice = '已卸载常驻 MultiBoot Manager（随时可重新安装）'
            elif action == 'resync_boot_a':
                manifest = self.read_manifest()
                updates = {}
                for k, info in manifest.get('slots', {}).items():
                    p = self.esp / info['file'].lstrip('/')
                    if p.is_file():
                        updates[int(k)] = p
                self.repack_boot_a(updates)
                self.ensure_slotboot_efi()
                self.notice = f'已重建开机引导并恢复 {len(updates)} 个槽位'
            elif action == 'save_builtin':
                eid = msg['id']
                title = (msg.get('title') or '').strip()
                want_in = bool(msg.get('in_menu', True))
                if not title:
                    raise ValueError('显示名称不能为空')
                cfg = self.config_path()
                text = cfg.read_text(encoding='utf-8')
                doc = tomllib.loads(text)
                exists = any(e.get('id') == eid for e in doc.get('entry', []))
                if not want_in:
                    if eid in LOCKED_IDS:
                        raise ValueError(f'{eid} 为核心系统，不能隐藏')
                    if exists:
                        updated = self.menu_ctl['remove_entry'](text, eid)
                        self.menu_ctl['write_atomic'](cfg, updated)
                    self.notice = f'已隐藏 {title}（随时可在此处重新开启）'
                else:
                    if exists:
                        updated = self.menu_ctl['rename_entry'](text, eid, title)
                        self.menu_ctl['write_atomic'](cfg, updated)
                    else:
                        if eid == 'android':
                            entry = self.menu_ctl['render_entry']([
                                ('id', 'android'), ('title', title), ('type', 'action'), ('action', 'android'),
                            ])
                        elif eid == 'installer':
                            d = self.find_upstream_installer_dir()
                            if not d:
                                raise RuntimeError('未找到上游安装器文件')
                            rel = '/' + d.relative_to(self.esp).as_posix()
                            entry = self.menu_ctl['render_entry']([
                                ('id', 'installer'), ('title', title), ('type', 'linux'),
                                ('path', f'{rel}/Image'), ('initrd', f'{rel}/initramfs.img'),
                                ('dtb', f'{rel}/erhai.dtb'), ('args_file', f'{rel}/cmdline'),
                            ])
                        elif eid == 'multiboot':
                            mdir = self.esp / MANAGER_DIR
                            if not (mdir / 'Image').is_file():
                                raise RuntimeError('未找到已安装的 MultiBoot Manager 文件，请先在主页安装')
                            entry = self.menu_ctl['render_entry']([
                                ('id', 'multiboot'), ('title', title), ('type', 'linux'),
                                ('path', f'/{MANAGER_DIR}/Image'), ('initrd', f'/{MANAGER_DIR}/initramfs.img'),
                                ('dtb', f'/{MANAGER_DIR}/erhai.dtb'), ('args_file', f'/{MANAGER_DIR}/cmdline'),
                            ])
                        elif eid == 'linux':
                            d = self.find_ubuntu_dir()
                            if not d:
                                raise RuntimeError('未找到 Ubuntu 内核目录')
                            rel = '/' + d.relative_to(self.esp).as_posix()
                            fields = [('id', 'linux'), ('title', title), ('type', 'linux'), ('path', f'{rel}/Image')]
                            if (d / 'initramfs.img').is_file():
                                fields.append(('initrd', f'{rel}/initramfs.img'))
                            if (d / 'erhai.dtb').is_file():
                                fields.append(('dtb', f'{rel}/erhai.dtb'))
                            if (d / 'cmdline').is_file():
                                fields.append(('args_file', f'{rel}/cmdline'))
                            entry = self.menu_ctl['render_entry'](fields)
                        else:
                            raise ValueError(f'无法重建固有项 {eid}')
                        updated = self.menu_ctl['upsert_entry'](text, eid, entry)
                        self.menu_ctl['write_atomic'](cfg, updated)
                    self.notice = f'已保存设置：{title}'
            elif action in ('save_slot_item', 'add_slot'):
                rel = (msg.get('file') or '').strip()
                want_in = bool(msg.get('in_menu', True))
                title = (msg.get('title') or '').strip()
                slot = int(msg.get('slot', 0))
                img_path = self.esp / rel.lstrip('/')
                if not rel or not img_path.is_file():
                    raise ValueError(f'找不到镜像文件：{rel}')
                manifest = self.read_manifest()
                # Find if this file is currently assigned to a slot
                old_slot = None
                old_eid = None
                for k, info in list(manifest.get('slots', {}).items()):
                    if info.get('file') == rel:
                        old_slot = int(k)
                        old_eid = info.get('id')
                        break
                if not want_in:
                    if old_eid:
                        self._remove_menu_entry(old_eid)
                    self.notice = f'已从开机菜单移除 {img_path.name}（原文件已保留）'
                else:
                    if not title or not (0 <= slot <= 3):
                        raise ValueError('请填写英文/ASCII 启动名称并选择槽位 (0–3)')
                    remove_slots = (old_slot,) if (old_slot is not None and old_slot != slot) else ()
                    self.repack_boot_a({slot: img_path}, remove_slots=remove_slots)
                    self.ensure_slotboot_efi()
                    cfg = self.config_path()
                    text = cfg.read_text(encoding='utf-8')
                    # If another entry previously owned this slot, clean it up cleanly
                    prev_owner = manifest.get('slots', {}).get(str(slot))
                    eid = old_eid or (msg.get('id') or slugify(title)).strip()
                    if prev_owner and prev_owner.get('id') and prev_owner['id'] != eid:
                        try:
                            text = self.menu_ctl['remove_entry'](text, prev_owner['id'])
                        except Exception:
                            pass
                    entry = self.menu_ctl['render_entry']([
                        ('id', eid), ('title', title), ('type', 'efi'),
                        ('path', SLOTBOOT_REL), ('args', f'slot={slot}'),
                    ])
                    updated = self.menu_ctl['upsert_entry'](text, eid, entry)
                    self.menu_ctl['write_atomic'](cfg, updated)
                    if old_slot is not None and old_slot != slot:
                        manifest.get('slots', {}).pop(str(old_slot), None)
                    manifest.setdefault('slots', {})[str(slot)] = {'id': eid, 'title': title, 'file': rel}
                    self.save_manifest(manifest)
                    self.notice = f'已保存：{title}（槽位 {slot} · {img_path.name}）'
            elif action in ('save_efi_item', 'add_efi'):
                path = (msg.get('path') or '').strip()
                want_in = bool(msg.get('in_menu', True))
                title = (msg.get('title') or '').strip()
                args = (msg.get('args') or '').strip() or None
                if not path or not (self.esp / path.lstrip('/')).is_file():
                    raise ValueError(f'找不到 EFI 文件：{path}')
                cfg = self.config_path()
                text = cfg.read_text(encoding='utf-8')
                doc = tomllib.loads(text)
                existing = next((e for e in doc.get('entry', []) if e.get('type') == 'efi' and e.get('path') == path), None)
                if not want_in:
                    if existing:
                        updated = self.menu_ctl['remove_entry'](text, existing['id'])
                        self.menu_ctl['write_atomic'](cfg, updated)
                    self.notice = f'已从开机菜单移除 {Path(path).name}（原文件已保留）'
                else:
                    if not title:
                        raise ValueError('请填写英文/ASCII 启动名称')
                    eid = (existing['id'] if existing else (msg.get('id') or slugify(title))).strip()
                    entry = self.menu_ctl['render_entry']([
                        ('id', eid), ('title', title), ('type', 'efi'), ('path', path), ('args', args),
                    ])
                    updated = self.menu_ctl['upsert_entry'](text, eid, entry)
                    self.menu_ctl['write_atomic'](cfg, updated)
                    self.notice = f'已保存 EFI 启动项：{title}'
            elif action == 'delete_file':
                kind = msg.get('kind', '')
                rel = (msg.get('path') or '').strip()
                target = (self.esp / rel.lstrip('/')).resolve()
                esp_resolved = self.esp.resolve()
                if not str(target).startswith(str(esp_resolved) + os.sep):
                    raise ValueError('非法文件路径')
                low = rel.lower()
                if low.startswith('/efi/darwin/') or low.startswith('/efi/unixnu/'):
                    raise ValueError('系统核心目录文件不可删除')
                # First remove from boot menu / boot_a if referenced
                manifest = self.read_manifest()
                if kind == 'slot':
                    for k, info in list(manifest.get('slots', {}).items()):
                        if info.get('file') == rel:
                            if info.get('id'):
                                self._remove_menu_entry(info['id'])
                            break
                elif kind == 'efi':
                    cfg = self.config_path()
                    doc = tomllib.loads(cfg.read_text(encoding='utf-8'))
                    existing = next((e for e in doc.get('entry', []) if e.get('type') == 'efi' and e.get('path') == rel), None)
                    if existing:
                        self._remove_menu_entry(existing['id'])
                if target.is_file():
                    target.unlink()
                    subprocess.run(['sync'], check=False)
                self.notice = f'已彻底删除文件：{target.name}'
            elif action == 'reboot':
                self.env.reboot('normal')
                return False
            elif action == 'reboot_fastboot':
                self.env.reboot('fastboot')
                return False
            elif action == 'poweroff':
                self.env.reboot('poweroff')
                return False
            else:
                self.error = f'未知操作：{action}'
        except Exception as exc:
            self.error = str(exc)
        self.emit_state()
        return True


def run_with_ui(backend, ui_cmd):
    proc = subprocess.Popen(ui_cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
    backend.ui_out = proc.stdin
    try:
        backend.startup()
        backend.emit_state()
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not backend.handle(msg):
                break
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--mock-dir', type=Path, help='run against a local test directory instead of tablet hardware')
    p.add_argument('--ui', help='launch UI binary and speak JSON lines with it')
    p.add_argument('--lang', default='zh')
    p.add_argument('--font', default='/opt/erhai/ui/NotoSansCJKsc-Regular.otf')
    args = p.parse_args()

    env = MockEnv(args.mock_dir) if args.mock_dir else DeviceEnv()
    backend = MultiBootBackend(env)
    try:
        if args.ui:
            cmd = [args.ui, '--lang', args.lang]
            if Path(args.font).is_file():
                cmd += ['--font', args.font]
            run_with_ui(backend, cmd)
        else:
            backend.startup()
            backend.emit_state()
            for line in sys.stdin:
                line = line.strip()
                if not line:
                    continue
                if not backend.handle(json.loads(line)):
                    break
    finally:
        backend.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
