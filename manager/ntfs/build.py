#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Build erhai-ntfs and mkntfs (static ARM64 device binaries or native --host erhai-ntfs) powered by libntfs-3g."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tarfile

NTFS_DIR = Path(__file__).resolve().parent
ROOT = NTFS_DIR.parent.parent
sys.path.insert(0, str(ROOT / 'manager/ui'))
import build as ui_build  # noqa: E402

NTFS_DEV_PIN = {
    'url': 'https://ports.ubuntu.com/ubuntu-ports/pool/main/n/ntfs-3g/ntfs-3g-dev_2022.10.3-1.2ubuntu3.2_arm64.deb',
    'filename': 'ntfs-3g-dev_2022.10.3-1.2ubuntu3.2_arm64.deb',
    'sha256': 'cd008fba1ea6ef1e84f07c1839f9d4a605017909bb1825c8d42463977b6c788b',
}

NTFS_SRC_PIN = {
    'url': 'https://github.com/tuxera/ntfs-3g/archive/refs/tags/2022.10.3.tar.gz',
    'filename': 'ntfs-3g-2022.10.3.tar.gz',
    'sha256': '8bd7749ea9d8534c9f0664d48b576e90b96d45ec8803c9427f6ffaa2f0dde299',
}

MKNTFS_CONFIG_H = '''#define VERSION "2022.10.3"
#define PACKAGE "ntfs-3g"
#define HAVE_CONFIG_H 1
#define HAVE_CTYPE_H 1
#define HAVE_ERRNO_H 1
#define HAVE_FCNTL_H 1
#define HAVE_GETOPT_H 1
#define HAVE_INTTYPES_H 1
#define HAVE_LIMITS_H 1
#define HAVE_LOCALE_H 1
#define HAVE_MNTENT_H 1
#define HAVE_STDARG_H 1
#define HAVE_STDDEF_H 1
#define HAVE_STDINT_H 1
#define HAVE_STDIO_H 1
#define HAVE_STDLIB_H 1
#define HAVE_STRING_H 1
#define HAVE_STRINGS_H 1
#define HAVE_SYS_IOCTL_H 1
#define HAVE_SYS_MOUNT_H 1
#define HAVE_SYS_PARAM_H 1
#define HAVE_SYS_STAT_H 1
#define HAVE_SYS_TYPES_H 1
#define HAVE_TIME_H 1
#define HAVE_UNISTD_H 1
#define HAVE_ENDIAN_H 1
#define HAVE_BYTESWAP_H 1
#define HAVE_LINUX_FS_H 1
#define HAVE_LINUX_HDREG_H 1
#define HAVE_LINUX_MAJOR_H 1
#define HAVE_GETTIMEOFDAY 1
#define HAVE_SETLOCALE 1
#define HAVE_STRNLEN 1
#define HAVE_SYSCONF 1
#define HAVE_RANDOM 1
#define HAVE_SRANDOM 1
#define HAVE_REALPATH 1
#define _GNU_SOURCE 1
#include <stddef.h>
'''


def ensure_ntfs_sysroot(ui_out, inputs, need_src=False):
    ui_build.prepare(ui_out, inputs, need_sysroot=True)
    deb = ui_build.fetch_pin(NTFS_DEV_PIN, inputs)
    sysroot = ui_out / 'src/sysroot'
    stamp = ui_out / 'src/.ntfs-stamp'
    if not stamp.is_file() or stamp.read_text() != NTFS_DEV_PIN['sha256']:
        ui_build.extract_deb(deb, sysroot)
        stamp.write_text(NTFS_DEV_PIN['sha256'])
    if need_src:
        tarball = ui_build.fetch_pin(NTFS_SRC_PIN, inputs)
        src_dir = ui_out / 'src/ntfs-3g-2022.10.3'
        src_stamp = ui_out / 'src/.ntfs-src-stamp'
        if not src_stamp.is_file() or src_stamp.read_text() != NTFS_SRC_PIN['sha256'] or not src_dir.is_dir():
            with tarfile.open(tarball, 'r:gz') as tf:
                tf.extractall(ui_out / 'src', filter='data')
            src_stamp.write_text(NTFS_SRC_PIN['sha256'])
        (src_dir / 'config.h').write_text(MKNTFS_CONFIG_H, encoding='utf-8')
    return sysroot


def build_device(outdir, ui_out, inputs, docker_image):
    ensure_ntfs_sysroot(ui_out, inputs, need_src=True)
    outdir.mkdir(parents=True, exist_ok=True)
    common = [
        'docker', 'run', '--rm', '--network=none', '--platform=linux/amd64',
        '--user', f'{os.getuid()}:{os.getgid()}',
        '-v', f'{NTFS_DIR}:/ntfs:ro',
        '-v', f'{ui_out}:/work:ro',
        '-v', f'{outdir}:/out',
        '-e', 'PATH=/usr/lib/llvm-21/bin:/usr/bin:/bin',
        docker_image,
        'clang', '--target=aarch64-linux-gnu', '--sysroot=/work/src/sysroot',
        '-std=gnu11', '-O2', '-g0',
    ]
    # 1. Build static ARM64 erhai-ntfs
    subprocess.run(common + [
        '-Wall', '-Wextra',
        '-I/work/src/sysroot/usr/include',
        '/ntfs/erhai-ntfs.c',
        '/work/src/sysroot/usr/lib/aarch64-linux-gnu/libntfs-3g.a',
        '-static', '-fuse-ld=lld', '-Wl,--gc-sections', '-Wl,-s', '-Wl,--build-id=none',
        '-lpthread',
        '-o', '/out/erhai-ntfs',
    ], check=True)
    print(outdir / 'erhai-ntfs')

    # 2. Build static ARM64 mkntfs
    subprocess.run(common + [
        '-DHAVE_CONFIG_H',
        '-I/work/src/ntfs-3g-2022.10.3',
        '-I/work/src/ntfs-3g-2022.10.3/include/ntfs-3g',
        '-I/work/src/ntfs-3g-2022.10.3/ntfsprogs',
        '-I/work/src/sysroot/usr/include',
        '/work/src/ntfs-3g-2022.10.3/ntfsprogs/mkntfs.c',
        '/work/src/ntfs-3g-2022.10.3/ntfsprogs/attrdef.c',
        '/work/src/ntfs-3g-2022.10.3/ntfsprogs/boot.c',
        '/work/src/ntfs-3g-2022.10.3/ntfsprogs/sd.c',
        '/work/src/ntfs-3g-2022.10.3/ntfsprogs/utils.c',
        '/work/src/sysroot/usr/lib/aarch64-linux-gnu/libntfs-3g.a',
        '-static', '-fuse-ld=lld', '-Wl,--gc-sections', '-Wl,-s', '-Wl,--build-id=none',
        '-lpthread',
        '-o', '/out/mkntfs',
    ], check=True)
    print(outdir / 'mkntfs')


def build_host(outdir, ui_out, inputs):
    sysroot = ensure_ntfs_sysroot(ui_out, inputs, need_src=False)
    host_dir = outdir / 'host'
    host_dir.mkdir(parents=True, exist_ok=True)
    libs = sorted(Path('/usr/lib/x86_64-linux-gnu').glob('libntfs-3g.so*'))
    if not libs:
        raise RuntimeError('Host libntfs-3g.so not found in /usr/lib/x86_64-linux-gnu')
    lib_path = str(libs[-1])
    dst = host_dir / 'erhai-ntfs'
    subprocess.run([
        os.environ.get('CC', 'cc'),
        '-std=gnu11', '-O2', '-Wall', '-Wextra',
        f'-I{sysroot}/usr/include',
        str(NTFS_DIR / 'erhai-ntfs.c'),
        lib_path,
        '-o', str(dst),
    ], check=True)
    print(dst)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--host', action='store_true')
    p.add_argument('--ui-out', type=Path, default=ROOT / 'out/ui')
    p.add_argument('--inputs', type=Path)
    p.add_argument('--docker-image', default=ui_build.DEFAULT_DOCKER_IMAGE)
    p.add_argument('outdir', type=Path, nargs='?', default=ROOT / 'out/ntfs')
    args = p.parse_args()
    ui_out = args.ui_out.resolve()
    inputs = (args.inputs or ui_out / 'inputs').resolve()
    outdir = args.outdir.resolve()
    if args.host:
        build_host(outdir, ui_out, inputs)
    else:
        build_device(outdir, ui_out, inputs, args.docker_image)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
