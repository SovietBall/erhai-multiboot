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
VERSION = '0.2.1'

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
        self.bind_host = '127.0.0.1'
        self.is_device = False

    def wait_storage(self):
        return True

    def mount_esp(self, write=False):
        self.esp_root.mkdir(parents=True, exist_ok=True)
        return self.esp_root

    def umount_esp(self):
        pass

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


class DeviceEnv:
    """Live tablet RAM environment."""

    def __init__(self):
        self.esp_root = Path(ESP_MOUNT)
        self.web_port = 80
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

    def wait_storage(self):
        return True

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
        self.work = Path(tempfile.mkdtemp(prefix='erhai-mb-'))
        self.esp = None

    def startup(self):
        self.send({'screen': 'splash', 'version': VERSION, 'status': '正在等待内部存储就绪…'})
        self.env.wait_storage()
        self.send({'screen': 'splash', 'version': VERSION, 'status': '正在挂载 macos_esp 并读取启动项…'})
        self.esp = self.env.mount_esp(write=True)
        for rel in (SLOTS_DIR, EFI_DIR, BACKUP_DIR):
            (self.esp / rel).mkdir(parents=True, exist_ok=True)
        self.send({'screen': 'splash', 'version': VERSION, 'status': '正在检查 boot_a 引导与备份…'})
        self._ensure_initial_backups()

    def close(self):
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
        manifest = self.read_manifest()
        boot_info = self.inspect_boot_a(manifest)
        menu = self.read_menu_state(manifest, boot_info)
        builtins, slot_files, efi_files = self.scan_manage_items(menu, manifest)
        bat, chg = self.env.power()
        self.send({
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
            'web_uploads': self.web.uploads if self.web else 0,
            'web_last': self.web.last_file if self.web else '',
            'notice': self.notice,
            'error': self.error,
        })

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

    def start_web(self):
        if self.web is not None:
            return
        if self.env.is_device:
            ok, url = self.env.start_usb_net()
            self.web_url = url or 'http://172.16.42.1'
        else:
            self.web_url = f'http://{self.env.bind_host}:{self.env.web_port}'
        self.web = usb_web.EspWebServer(
            self.esp, port=self.env.web_port, bind_host=self.env.bind_host,
            on_change=lambda _msg: self.emit_state(),
        )
        self.web.start()

    def stop_web(self):
        if self.web:
            self.web.stop()
            self.web = None
        if self.env.is_device:
            self.env.stop_usb_net()
        self.web_url = ''

    def handle(self, msg):
        self.touch_activity()
        self.notice = ''
        self.error = ''
        self.saved_tag = ''
        action = msg.get('action', '')
        try:
            if action in ('refresh', 'home'):
                self.screen = 'home'
            elif action in ('open_manage', 'open_add'):
                self.screen = 'manage'
            elif action == 'open_web':
                self.start_web()
                self.screen = 'web'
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
