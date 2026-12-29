#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Host helper to safely edit macos_esp on a tablet via the 1.0.1 RAM installer USB ACM serial."""
import argparse
import hashlib
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MACOS_REPO = Path(os.environ.get('ERHAI_MACOS_REPO', Path(__file__).resolve().parents[2] / 'onepluspad-2pro-macos'))
sys.path.insert(0, str(MACOS_REPO / 'tools/installer'))
import transport  # noqa: E402

ESP_MOUNT = '/run/mb-esp'
DISK = '/dev/disk/internal'


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def ensure_serial(args):
    transport.preflight()
    ports = transport.installer_ports(args.serial)
    if not ports:
        if not args.installer:
            raise SystemExit('No installer USB serial port found; pass --installer /path/to/installer.img')
        fb = transport.Fastboot(args.serial)
        is_us = fb.variable('is-userspace')
        slot = fb.variable('current-slot')
        unlocked = fb.variable('unlocked')
        if is_us != 'no' or slot != 'a' or unlocked != 'yes':
            raise SystemExit(f'Refusing to boot: is-userspace={is_us} current-slot={slot} unlocked={unlocked}')
        fb.run('boot', str(args.installer))
    return transport.Serial(timeout=120, serial=args.serial)


def esp_part(ser):
    # Find macos_esp partition device on /dev/disk/internal (fallback to /dev/disk/by-partlabel/macos_esp).
    out = ser.run(
        'if [ -e /dev/disk/by-partlabel/macos_esp ]; then readlink -f /dev/disk/by-partlabel/macos_esp; '
        f'else n=$(sgdisk --print {DISK} | awk \'$NF=="macos_esp"{{print $1}}\'); echo {DISK}$n; fi'
    )
    dev = out.splitlines()[-1].strip()
    if not dev or not dev.startswith('/dev/'):
        raise RuntimeError(f'Could not locate macos_esp device (got {out!r})')
    return dev


def mount_esp(ser, write=False):
    dev = esp_part(ser)
    ser.run(f'mkdir -p {ESP_MOUNT}; umount {ESP_MOUNT} 2>/dev/null || true')
    if write:
        ser.run(f'blockdev --setrw {DISK}')
        ser.run(f'fsck.fat -a {shlex.quote(dev)} || [ $? -eq 1 ]')
        ser.run(f'mount -t vfat -w {shlex.quote(dev)} {ESP_MOUNT}')
    else:
        ser.run(f'mount -t vfat -o ro {shlex.quote(dev)} {ESP_MOUNT}')
    return dev


def umount_esp(ser, was_write=False):
    ser.run(f'sync; umount {ESP_MOUNT} 2>/dev/null || true')
    if was_write:
        ser.run(f'blockdev --setro {DISK} 2>/dev/null || true')


def upload_verified(ser, local_path, remote_path):
    expected = sha256_file(local_path)
    tmp_remote = remote_path + '.NEW'
    ser.run(f'mkdir -p {shlex.quote(str(Path(remote_path).parent))}')
    ser.upload(local_path, tmp_remote)
    ser.run('sync')
    got = ser.run(f'sha256sum {shlex.quote(tmp_remote)} | awk \'{{print $1}}\'').splitlines()[-1].strip()
    if got != expected:
        ser.run(f'rm -f {shlex.quote(tmp_remote)}')
        raise RuntimeError(f'SHA-256 mismatch uploading {local_path}: got {got}, expected {expected}')
    ser.run(f'mv -f {shlex.quote(tmp_remote)} {shlex.quote(remote_path)} && sync')
    print(f'Verified & committed {remote_path} (sha256={expected[:16]}...)', flush=True)


def cmd_install_slot(args):
    ser = ensure_serial(args)
    mounted = False
    try:
        mount_esp(ser, write=True)
        mounted = True
        with tempfile.TemporaryDirectory(prefix='erhai-esp-') as d:
            tmp = Path(d)
            remote_toml = f'{ESP_MOUNT}/EFI/UniXNU/unixnu.toml'
            local_toml = tmp / 'unixnu.toml'
            ser.download(remote_toml, local_toml)

            # Save local backup in out/backup-unixnu.toml (never overwrite first backup)
            backup_dir = ROOT / 'out'
            backup_dir.mkdir(parents=True, exist_ok=True)
            first_bak = backup_dir / 'unixnu.toml.orig.bak'
            if not first_bak.is_file():
                first_bak.write_bytes(local_toml.read_bytes())
                print(f'Saved original unixnu.toml backup to {first_bak}', flush=True)
            print('--- Current unixnu.toml ---\n' + local_toml.read_text(encoding='utf-8'), flush=True)

            # Update unixnu.toml locally with menu-ctl.py
            subprocess.run([
                sys.executable, str(ROOT / 'tools/menu-ctl.py'),
                '--config', str(local_toml),
                'add-slot', '--id', args.id, '--title', args.title,
                '--slot', str(args.slot), '--efi-path', args.efi_path,
                '--no-install-efi',
            ], check=True)
            print('--- Updated unixnu.toml ---\n' + local_toml.read_text(encoding='utf-8'), flush=True)

            # Upload slotboot.efi and updated unixnu.toml with SHA-256 verification
            remote_efi = ESP_MOUNT + '/' + args.efi_path.lstrip('/')
            upload_verified(ser, args.slotboot, remote_efi)
            upload_verified(ser, local_toml, remote_toml)

            # Read back final directory listing
            print(ser.run(f'ls -la {ESP_MOUNT}/EFI/UniXNU {ESP_MOUNT}/EFI/MultiBoot'), flush=True)
        umount_esp(ser, was_write=True)
        mounted = False
        if args.reboot_bootloader:
            print('Rebooting tablet back to bootloader fastboot...', flush=True)
            ser.reboot_bootloader()
    finally:
        if mounted:
            try:
                umount_esp(ser, was_write=True)
            except Exception:
                pass
        ser.close()
    return 0


def cmd_show_menu(args):
    ser = ensure_serial(args)
    mounted = False
    try:
        mount_esp(ser, write=False)
        mounted = True
        print(ser.run(f'cat {ESP_MOUNT}/EFI/UniXNU/unixnu.toml'), flush=True)
        print(ser.run(f'ls -la {ESP_MOUNT}/EFI/UniXNU {ESP_MOUNT}/EFI/MultiBoot 2>/dev/null || true'), flush=True)
        umount_esp(ser, was_write=False)
        mounted = False
        if args.reboot_bootloader:
            ser.reboot_bootloader()
    finally:
        if mounted:
            try:
                umount_esp(ser, was_write=False)
            except Exception:
                pass
        ser.close()
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--serial', required=True, help='fastboot / tablet serial number')
    p.add_argument('--installer', type=Path, help='path to 1.0.1 installer.img')
    p.add_argument('--reboot-bootloader', action='store_true', help='reboot back to fastboot when done')
    sub = p.add_subparsers(dest='cmd', required=True)

    sub.add_parser('show-menu', help='print current unixnu.toml on macos_esp')

    ins = sub.add_parser('install-slot', help='install slotboot.efi and add/update a Stage 0 slot entry on macos_esp')
    ins.add_argument('--id', required=True)
    ins.add_argument('--title', required=True)
    ins.add_argument('--slot', type=int, required=True)
    ins.add_argument('--efi-path', default='/EFI/MultiBoot/slotboot.efi')
    ins.add_argument('--slotboot', type=Path, default=ROOT / 'out/slotboot.efi')

    args = p.parse_args()
    return cmd_show_menu(args) if args.cmd == 'show-menu' else cmd_install_slot(args)


if __name__ == '__main__':
    raise SystemExit(main())
