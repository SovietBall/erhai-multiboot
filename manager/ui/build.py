#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
# Copyright (c) 2026 yzddmr6
# Copyright (c) 2026 Erhai MultiBoot contributors
# Origin: https://github.com/yzddmr6/onepluspad-2pro-macos (boot/installer/ui/build, adapted)
"""Build erhai-multiboot-ui (static ARM64 device binary or native --host headless binary).

Usage:
  build.py [--inputs DIR] [--docker-image IMG] OUTDIR
  build.py --host [--inputs DIR] OUTDIR
"""
import argparse
import hashlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import urllib.request
import zipfile

UI_DIR = Path(__file__).resolve().parent
DEFAULT_DOCKER_IMAGE = 'gunyahvm-macos-kit-build:1a685a24600754c0'

PINS = {
    'lvgl': {
        'version': '9.6.1',
        'url': 'https://github.com/lvgl/lvgl/releases/download/v9.6.1/lvgl-v9.6.1-lite.zip',
        'filename': 'lvgl-v9.6.1-lite.zip',
        'sha256': 'c71a380f5cd5f693193de28a97f88d0bd9355253c222f4f51c55e405a60db2ac',
    },
    'cjson': [
        {
            'url': 'https://raw.githubusercontent.com/DaveGamble/cJSON/c859b25da02955fef659d658b8f324b5cde87be3/cJSON.c',
            'filename': 'cJSON.c',
            'sha256': '298581a04a36c0165da4b0aade235c23088cb2faa58651d720ea2f3706ed0b0d',
        },
        {
            'url': 'https://raw.githubusercontent.com/DaveGamble/cJSON/c859b25da02955fef659d658b8f324b5cde87be3/cJSON.h',
            'filename': 'cJSON.h',
            'sha256': '25b0145150d500498e4d209cec69c18c42cf818bffcc54690be3b895a2a16dee',
        },
        {
            'url': 'https://raw.githubusercontent.com/DaveGamble/cJSON/c859b25da02955fef659d658b8f324b5cde87be3/LICENSE',
            'filename': 'cJSON-LICENSE',
            'sha256': 'a36dda207c36db5818729c54e7ad4e8b0c6fba847491ba64f372c1a2037b6d5c',
        },
    ],
    'deb': [
        {
            'url': 'https://ports.ubuntu.com/ubuntu-ports/pool/main/g/glibc/libc6-dev_2.39-0ubuntu8_arm64.deb',
            'filename': 'libc6-dev_2.39-0ubuntu8_arm64.deb',
            'sha256': 'cf8d2af040044ea5f9205a7a7a3eceabe9bc182fd780a1dac8e849f8eccee1f1',
        },
        {
            'url': 'https://ports.ubuntu.com/ubuntu-ports/pool/main/g/gcc-14/libgcc-14-dev_14-20240412-0ubuntu1_arm64.deb',
            'filename': 'libgcc-14-dev_14-20240412-0ubuntu1_arm64.deb',
            'sha256': '20631887bad1010d69a2d00edc209bbeadd977e980ede27d334fccce116d30ea',
        },
        {
            'url': 'https://ports.ubuntu.com/ubuntu-ports/pool/main/l/linux/linux-libc-dev_6.8.0-31.31_arm64.deb',
            'filename': 'linux-libc-dev_6.8.0-31.31_arm64.deb',
            'sha256': '7fd438efa44a794b438e7dde7ac280166fb8d4b1cf7846393ce019714d8bb3e3',
        },
    ],
}

LVGL_DIR = f'lvgl-v{PINS["lvgl"]["version"]}-lite'


def sha256_file(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def fetch_pin(pin, inputs):
    dst = inputs / pin['filename']
    if dst.is_file() and sha256_file(dst) == pin['sha256']:
        return dst
    print(f'Downloading {pin["filename"]} ...', flush=True)
    tmp = dst.with_suffix(dst.suffix + '.part')
    req = urllib.request.Request(pin['url'], headers={'User-Agent': 'erhai-multiboot-builder/0.1'})
    with urllib.request.urlopen(req, timeout=120) as resp, tmp.open('wb') as f:
        shutil.copyfileobj(resp, f)
    got = sha256_file(tmp)
    if got != pin['sha256']:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f'SHA-256 mismatch for {pin["filename"]}: got {got}, expected {pin["sha256"]}')
    os.replace(tmp, dst)
    return dst


def extract_deb(deb_path, dst):
    dst = Path(dst)
    dst.mkdir(parents=True, exist_ok=True)
    dpkg_deb = shutil.which('dpkg-deb')
    if dpkg_deb:
        subprocess.run([dpkg_deb, '-x', str(deb_path), str(dst)], check=True)
        return
    with Path(deb_path).open('rb') as s:
        if s.read(8) != b'!<arch>\n':
            raise ValueError(f'{deb_path}: not a .deb archive')
        while True:
            hdr = s.read(60)
            if not hdr:
                break
            name = hdr[:16].decode('ascii', errors='replace').strip().rstrip('/')
            size = int(hdr[48:58].decode('ascii').strip())
            off = s.tell()
            if name.startswith('data.tar'):
                payload = s.read(size)
                if name == 'data.tar.zst':
                    subprocess.run(['tar', '--zstd', '-xf', '-', '-C', str(dst)], input=payload, check=True)
                else:
                    with tarfile.open(fileobj=io.BytesIO(payload), mode='r:*') as tf:
                        tf.extractall(dst, filter='data')
                return
            s.seek(off + size + (size & 1))
    raise ValueError(f'{deb_path}: missing data.tar.*')


def prepare(out, inputs, need_sysroot):
    inputs.mkdir(parents=True, exist_ok=True)
    pins = [PINS['lvgl'], *PINS['cjson']]
    if need_sysroot:
        pins += PINS['deb']
    for pin in pins:
        fetch_pin(pin, inputs)

    src = out / 'src'
    src.mkdir(parents=True, exist_ok=True)
    lvgl_stamp = src / '.lvgl-stamp'
    lvgl_key = '\n'.join(p['sha256'] for p in [PINS['lvgl'], *PINS['cjson']])
    if not lvgl_stamp.is_file() or lvgl_stamp.read_text() != lvgl_key:
        shutil.rmtree(src / LVGL_DIR, ignore_errors=True)
        shutil.rmtree(src / 'cjson', ignore_errors=True)
        with zipfile.ZipFile(inputs / PINS['lvgl']['filename']) as z:
            z.extractall(src)
        (src / 'cjson').mkdir()
        for name in ('cJSON.c', 'cJSON.h'):
            shutil.copyfile(inputs / name, src / 'cjson' / name)
        lvgl_stamp.write_text(lvgl_key)
    if need_sysroot:
        sys_stamp = src / '.sysroot-stamp'
        sys_key = '\n'.join(p['sha256'] for p in PINS['deb'])
        if not sys_stamp.is_file() or sys_stamp.read_text() != sys_key:
            shutil.rmtree(src / 'sysroot', ignore_errors=True)
            for deb in PINS['deb']:
                extract_deb(inputs / deb['filename'], src / 'sysroot')
            sys_stamp.write_text(sys_key)


def write_ninja(obj, src, ui, cc, cflags, ldflags):
    lvgl = f'{src}/{LVGL_DIR}'
    local = Path(obj).parent / 'src' / LVGL_DIR
    sources = sorted(f'{lvgl}/{p.relative_to(local).as_posix()}' for p in (local / 'src').rglob('*.c'))
    sources += [f'{src}/cjson/cJSON.c', f'{ui}/main.c', f'{ui}/ui.c']
    flags = (f'-std=gnu11 -O2 -g0 -ffunction-sections -fdata-sections -DLV_CONF_INCLUDE_SIMPLE '
             f'-I{ui} -I{lvgl} -I{src}/cjson {cflags}')
    lines = [
        f'rule cc\n  command = {cc} {flags} -MD -MF $out.d -c $in -o $out\n  depfile = $out.d\n',
        f'rule link\n  command = {cc} -o $out $in {ldflags}\n',
    ]
    objs = []
    for i, s in enumerate(sources):
        o = f'o/{i:04d}-{Path(s).stem}.o'
        objs.append(o)
        lines.append(f'build {o}: cc {s}\n')
    lines.append(f'build erhai-multiboot-ui: link {" ".join(objs)}\n')
    Path(obj).mkdir(parents=True, exist_ok=True)
    (Path(obj) / 'build.ninja').write_text(''.join(lines))


def build_device(out, inputs, docker_image):
    prepare(out, inputs, need_sysroot=True)
    obj = out / 'obj-arm64'
    write_ninja(
        obj, '/work/src', '/ui',
        'clang --target=aarch64-linux-gnu --sysroot=/work/src/sysroot',
        '-DERHAI_UI_DEVICE -ffile-prefix-map=/work/= -ffile-prefix-map=/ui/=',
        '-static -fuse-ld=lld -Wl,--gc-sections -Wl,-s -Wl,--build-id=none -lm -lpthread',
    )
    jobs = str(max(1, min(int(os.environ.get('ERHAI_BUILD_JOBS') or 8), os.cpu_count() or 1)))
    subprocess.run([
        'docker', 'run', '--rm', '--network=none', '--platform=linux/amd64', '--cpus', jobs,
        '--user', f'{os.getuid()}:{os.getgid()}',
        '-v', f'{UI_DIR}:/ui:ro', '-v', f'{out}:/work',
        '-e', 'PATH=/usr/lib/llvm-21/bin:/usr/bin:/bin',
        docker_image, 'ninja', '-C', '/work/obj-arm64', '-j', jobs,
    ], check=True)
    dst = out / 'erhai-multiboot-ui'
    shutil.copy2(obj / 'erhai-multiboot-ui', dst)
    print(dst)


def build_host(out, inputs, docker_image):
    prepare(out, inputs, need_sysroot=False)
    obj = out / 'obj-host'
    # Build inside docker if ninja isn't installed on host, or directly if ninja exists
    if shutil.which('ninja'):
        write_ninja(obj, str(out / 'src'), str(UI_DIR), os.environ.get('CC', 'cc'),
                    '-Wall -Wextra', '-Wl,--gc-sections -lm -lpthread')
        subprocess.run(['ninja', '-C', str(obj)], check=True)
    else:
        write_ninja(obj, '/work/src', '/ui', 'clang',
                    '-Wall -Wextra', '-Wl,--gc-sections -lm -lpthread')
        jobs = str(max(1, min(int(os.environ.get('ERHAI_BUILD_JOBS') or 8), os.cpu_count() or 1)))
        subprocess.run([
            'docker', 'run', '--rm', '--network=none', '--platform=linux/amd64', '--cpus', jobs,
            '--user', f'{os.getuid()}:{os.getgid()}',
            '-v', f'{UI_DIR}:/ui:ro', '-v', f'{out}:/work',
            '-e', 'PATH=/usr/lib/llvm-21/bin:/usr/bin:/bin',
            docker_image, 'ninja', '-C', '/work/obj-host', '-j', jobs,
        ], check=True)
    (out / 'host').mkdir(exist_ok=True)
    dst = out / 'host/erhai-multiboot-ui'
    shutil.copy2(obj / 'erhai-multiboot-ui', dst)
    print(dst)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--host', action='store_true')
    p.add_argument('--inputs', type=Path)
    p.add_argument('--docker-image', default=DEFAULT_DOCKER_IMAGE)
    p.add_argument('outdir', type=Path)
    args = p.parse_args()
    out = args.outdir.resolve()
    inputs = (args.inputs or out / 'inputs').resolve()
    if args.host:
        build_host(out, inputs, args.docker_image)
    else:
        build_device(out, inputs, args.docker_image)


if __name__ == '__main__':
    main()
