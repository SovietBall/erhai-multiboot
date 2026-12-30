#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Build static ARM64 (and --host) wimlib-imagex (with NTFS-3G + slice reader) + 7zzs."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile

WINDEPLOY_DIR = Path(__file__).resolve().parent
ROOT = WINDEPLOY_DIR.parent.parent
import importlib.util

def _load_mod(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

ui_build = _load_mod('ui_build', ROOT / 'manager/ui/build.py')
ntfs_build = _load_mod('ntfs_build', ROOT / 'manager/ntfs/build.py')

PATCH_VERSION = 'erhai-ntfs-slice-v2'

PINS = {
    '7zip_arm64': {
        'url': 'https://github.com/ip7z/7zip/releases/download/26.07/7z2607-linux-arm64.tar.xz',
        'filename': '7z2607-linux-arm64.tar.xz',
        'sha256': '0258c6db458e72ea7bdcf7537f5ea7a0668b6427dd87858aebec715a31d6149b',
    },
    '7zip_x64': {
        'url': 'https://github.com/ip7z/7zip/releases/download/26.07/7z2607-linux-x64.tar.xz',
        'filename': '7z2607-linux-x64.tar.xz',
        'sha256': None,
    },
    'wimlib': {
        'url': 'https://wimlib.net/downloads/wimlib-1.14.4.tar.gz',
        'filename': 'wimlib-1.14.4.tar.gz',
        'sha256': '3633db2b6c8b255eb86d3bf3df3059796bd1f08e50b8c9728c7eb66662e51300',
    },
}

# Clean virtual-slice reader patch for wimlib-1.14.4:
#   - `file-slice:<path>|<offset>|<length>` -> direct pread() slice inside a local file/ISO
#   - `ntfs-slice:<dev>|<ntfs_path>|<offset>|<length>` -> thread-safe libntfs-3g RO pread()
#     slice directly inside an ISO on an NTFS partition (zero temp copy, zero kernel ntfs3/fuse!)
FILE_IO_H_PATCH = '''#ifndef _WIMLIB_FILE_IO_H
#define _WIMLIB_FILE_IO_H

#include <stdbool.h>
#include <stddef.h>
#include <sys/types.h>

struct filedes {
	int fd;
	unsigned int is_pipe : 1;
	off_t offset;
	off_t slice_base;
	off_t slice_size;
	void *ntfs_vol;
	void *ntfs_ni;
	void *ntfs_na;
};

int full_read(struct filedes *fd, void *buf, size_t n);
int full_pread(struct filedes *fd, void *buf, size_t nbyte, off_t offset);
int full_write(struct filedes *fd, const void *buf, size_t n);
int full_pwrite(struct filedes *fd, const void *buf, size_t count, off_t offset);

#ifndef _WIN32
#  define O_BINARY 0
#endif

off_t filedes_seek(struct filedes *fd, off_t offset);
bool filedes_is_seekable(struct filedes *fd);
int filedes_open_slice(const char *uri, struct filedes *fd_ret);
int filedes_close_ex(struct filedes *fd);

static inline void filedes_init(struct filedes *fd, int raw_fd)
{
	fd->fd = raw_fd;
	fd->offset = 0;
	fd->is_pipe = 0;
	fd->slice_base = 0;
	fd->slice_size = 0;
	fd->ntfs_vol = NULL;
	fd->ntfs_ni = NULL;
	fd->ntfs_na = NULL;
}

static inline void filedes_invalidate(struct filedes *fd)
{
	fd->fd = -1;
	fd->slice_base = 0;
	fd->slice_size = 0;
	fd->ntfs_vol = NULL;
	fd->ntfs_ni = NULL;
	fd->ntfs_na = NULL;
}

#define filedes_close(f) filedes_close_ex(f)

static inline bool filedes_valid(const struct filedes *fd)
{
	return fd->fd != -1 || fd->ntfs_na != NULL;
}

#endif /* _WIMLIB_FILE_IO_H */
'''

FILE_IO_C_PATCH = '''#ifdef HAVE_CONFIG_H
#  include "config.h"
#endif

#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#ifdef WITH_NTFS_3G
#  include <ntfs-3g/attrib.h>
#  include <ntfs-3g/dir.h>
#  include <ntfs-3g/inode.h>
#  include <ntfs-3g/volume.h>
#endif

#include "wimlib/error.h"
#include "wimlib/file_io.h"
#include "wimlib/util.h"

#ifdef _WIN32
#  include "wimlib/win32.h"
#  define read win32_read
#  define write win32_write
#  define pread win32_pread
#  define pwrite win32_pwrite
#endif

static pthread_mutex_t g_ntfs_slice_mu = PTHREAD_MUTEX_INITIALIZER;

static int parse_tail_slice(const char *s, char *head, size_t hlen, off_t *off_out, off_t *len_out)
{
	const char *p2 = strrchr(s, '|');
	if (!p2 || p2 == s)
		return -1;
	const char *p1 = p2 - 1;
	while (p1 > s && *p1 != '|')
		p1--;
	if (*p1 != '|' || p1 == s)
		return -1;
	size_t n = (size_t)(p1 - s);
	if (n >= hlen)
		return -1;
	memcpy(head, s, n);
	head[n] = '\\0';
	*off_out = (off_t)strtoll(p1 + 1, NULL, 10);
	*len_out = (off_t)strtoll(p2 + 1, NULL, 10);
	return (*off_out >= 0 && *len_out > 0) ? 0 : -1;
}

int filedes_open_slice(const char *uri, struct filedes *fd_ret)
{
	if (strncmp(uri, "file-slice:", 11) == 0) {
		char path[4096];
		off_t off = 0, len = 0;
		if (parse_tail_slice(uri + 11, path, sizeof path, &off, &len) != 0) {
			errno = EINVAL;
			return WIMLIB_ERR_OPEN;
		}
		int raw_fd = open(path, O_RDONLY | O_BINARY);
		if (raw_fd < 0)
			return WIMLIB_ERR_OPEN;
		if (lseek(raw_fd, off, SEEK_SET) == -1) {
			close(raw_fd);
			return WIMLIB_ERR_OPEN;
		}
		filedes_init(fd_ret, raw_fd);
		fd_ret->slice_base = off;
		fd_ret->slice_size = len;
		return 0;
	}
#ifdef WITH_NTFS_3G
	if (strncmp(uri, "ntfs-slice:", 11) == 0) {
		char head[4096], dev[2048], npath[2048];
		off_t off = 0, len = 0;
		if (parse_tail_slice(uri + 11, head, sizeof head, &off, &len) != 0) {
			errno = EINVAL;
			return WIMLIB_ERR_OPEN;
		}
		char *bar = strchr(head, '|');
		if (!bar || bar == head || !bar[1]) {
			errno = EINVAL;
			return WIMLIB_ERR_OPEN;
		}
		size_t dlen = (size_t)(bar - head);
		if (dlen >= sizeof dev || strlen(bar + 1) >= sizeof npath) {
			errno = ENAMETOOLONG;
			return WIMLIB_ERR_OPEN;
		}
		memcpy(dev, head, dlen);
		dev[dlen] = '\\0';
		strcpy(npath, bar + 1);

		ntfs_volume *vol = ntfs_mount(dev, NTFS_MNT_RDONLY | NTFS_MNT_RECOVER);
		if (!vol)
			return WIMLIB_ERR_OPEN;
		ntfs_inode *ni = ntfs_pathname_to_inode(vol, NULL, npath);
		if (!ni) {
			ntfs_umount(vol, FALSE);
			errno = ENOENT;
			return WIMLIB_ERR_OPEN;
		}
		ntfs_attr *na = ntfs_attr_open(ni, AT_DATA, AT_UNNAMED, 0);
		if (!na) {
			ntfs_inode_close(ni);
			ntfs_umount(vol, FALSE);
			return WIMLIB_ERR_OPEN;
		}
		filedes_init(fd_ret, -1);
		fd_ret->slice_base = off;
		fd_ret->slice_size = len;
		fd_ret->ntfs_vol = vol;
		fd_ret->ntfs_ni = ni;
		fd_ret->ntfs_na = na;
		return 0;
	}
#endif
	return -1;
}

int filedes_close_ex(struct filedes *fd)
{
#ifdef WITH_NTFS_3G
	if (fd->ntfs_na) {
		ntfs_attr_close((ntfs_attr *)fd->ntfs_na);
		ntfs_inode_close((ntfs_inode *)fd->ntfs_ni);
		ntfs_umount((ntfs_volume *)fd->ntfs_vol, FALSE);
		filedes_invalidate(fd);
		return 0;
	}
#endif
	if (fd->fd != -1) {
		int r = close(fd->fd);
		filedes_invalidate(fd);
		return r;
	}
	return 0;
}

int full_read(struct filedes *fd, void *buf, size_t count)
{
#ifdef WITH_NTFS_3G
	if (fd->ntfs_na) {
		int r = full_pread(fd, buf, count, fd->offset);
		if (r == 0)
			fd->offset += (off_t)count;
		return r;
	}
#endif
	if (fd->slice_size > 0 && fd->offset + (off_t)count > fd->slice_size) {
		errno = EINVAL;
		return WIMLIB_ERR_UNEXPECTED_END_OF_FILE;
	}
	while (count) {
		ssize_t ret = read(fd->fd, buf, count);
		if (unlikely(ret <= 0)) {
			if (ret == 0) {
				errno = EINVAL;
				return WIMLIB_ERR_UNEXPECTED_END_OF_FILE;
			}
			if (errno == EINTR)
				continue;
			return WIMLIB_ERR_READ;
		}
		buf = (char *)buf + ret;
		count -= (size_t)ret;
		fd->offset += ret;
	}
	return 0;
}

static int pipe_read(struct filedes *fd, void *buf, size_t count, off_t offset)
{
	int ret;
	if (offset < fd->offset) {
		ERROR("Can't seek backwards in pipe (offset %"PRIu64" => %"PRIu64").",
		      (u64)fd->offset, (u64)offset);
		errno = ESPIPE;
		return WIMLIB_ERR_RESOURCE_ORDER;
	}
	while (fd->offset != offset) {
		size_t bytes_to_read = min((size_t)(offset - fd->offset), (size_t)BUFFER_SIZE);
		u8 dummy[bytes_to_read];
		ret = full_read(fd, dummy, bytes_to_read);
		if (ret)
			return ret;
	}
	return full_read(fd, buf, count);
}

int full_pread(struct filedes *fd, void *buf, size_t count, off_t offset)
{
	if (fd->is_pipe)
		goto is_pipe;
#ifdef WITH_NTFS_3G
	if (fd->ntfs_na) {
		if (offset < 0 || (fd->slice_size > 0 && offset + (off_t)count > fd->slice_size)) {
			errno = EINVAL;
			return WIMLIB_ERR_UNEXPECTED_END_OF_FILE;
		}
		off_t pos = fd->slice_base + offset;
		while (count) {
			pthread_mutex_lock(&g_ntfs_slice_mu);
			s64 ret = ntfs_attr_pread((ntfs_attr *)fd->ntfs_na, pos, (s64)count, buf);
			pthread_mutex_unlock(&g_ntfs_slice_mu);
			if (unlikely(ret <= 0)) {
				if (ret == 0) {
					errno = EINVAL;
					return WIMLIB_ERR_UNEXPECTED_END_OF_FILE;
				}
				return WIMLIB_ERR_READ;
			}
			buf = (char *)buf + ret;
			count -= (size_t)ret;
			pos += ret;
		}
		return 0;
	}
#endif
	if (fd->slice_size > 0 && (offset < 0 || offset + (off_t)count > fd->slice_size)) {
		errno = EINVAL;
		return WIMLIB_ERR_UNEXPECTED_END_OF_FILE;
	}
	off_t real_off = fd->slice_base + offset;
	while (count) {
		ssize_t ret = pread(fd->fd, buf, count, real_off);
		if (unlikely(ret <= 0)) {
			if (ret == 0) {
				errno = EINVAL;
				return WIMLIB_ERR_UNEXPECTED_END_OF_FILE;
			}
			if (errno == EINTR)
				continue;
			if (errno == ESPIPE) {
				fd->is_pipe = 1;
				goto is_pipe;
			}
			return WIMLIB_ERR_READ;
		}
		buf = (char *)buf + ret;
		count -= (size_t)ret;
		real_off += ret;
	}
	return 0;

is_pipe:
	return pipe_read(fd, buf, count, offset);
}

int full_write(struct filedes *fd, const void *buf, size_t count)
{
	while (count) {
		ssize_t ret = write(fd->fd, buf, count);
		if (unlikely(ret < 0)) {
			if (errno == EINTR)
				continue;
			return WIMLIB_ERR_WRITE;
		}
		buf = (const char *)buf + ret;
		count -= (size_t)ret;
		fd->offset += ret;
	}
	return 0;
}

int full_pwrite(struct filedes *fd, const void *buf, size_t count, off_t offset)
{
	while (count) {
		ssize_t ret = pwrite(fd->fd, buf, count, offset);
		if (unlikely(ret < 0)) {
			if (errno == EINTR)
				continue;
			return WIMLIB_ERR_WRITE;
		}
		buf = (const char *)buf + ret;
		count -= (size_t)ret;
		offset += ret;
	}
	return 0;
}

off_t filedes_seek(struct filedes *fd, off_t offset)
{
	if (fd->is_pipe) {
		errno = ESPIPE;
		return -1;
	}
	if (fd->ntfs_na) {
		fd->offset = offset;
		return offset;
	}
	if (fd->offset != offset) {
		if (lseek(fd->fd, fd->slice_base + offset, SEEK_SET) == -1)
			return -1;
		fd->offset = offset;
	}
	return offset;
}

bool filedes_is_seekable(struct filedes *fd)
{
	if (fd->ntfs_na)
		return true;
	return !fd->is_pipe && lseek(fd->fd, 0, SEEK_CUR) != -1;
}
'''


def ensure_wimlib_src(ui_out, inputs):
    tarball = ui_build.fetch_pin(PINS['wimlib'], inputs)
    src_dir = ui_out / 'src/wimlib-1.14.4'
    stamp = ui_out / 'src/.wimlib-patch-stamp'
    if not src_dir.is_dir() or not stamp.is_file() or stamp.read_text().strip() != PATCH_VERSION:
        if src_dir.is_dir():
            shutil.rmtree(src_dir)
        with tarfile.open(tarball, 'r:gz') as tf:
            tf.extractall(ui_out / 'src', filter='data')

        # Apply virtual-slice reader patch to file_io.h, file_io.c, and wim.c
        (src_dir / 'include/wimlib/file_io.h').write_text(FILE_IO_H_PATCH, encoding='utf-8')
        (src_dir / 'src/file_io.c').write_text(FILE_IO_C_PATCH, encoding='utf-8')

        wim_c_path = src_dir / 'src/wim.c'
        wim_c = wim_c_path.read_text(encoding='utf-8')
        old_open = '''static int
open_wim_file(const tchar *filename, struct filedes *fd_ret)
{
\tint raw_fd;

\traw_fd = topen(filename, O_RDONLY | O_BINARY);
\tif (raw_fd < 0) {
\t\tERROR_WITH_ERRNO("Can't open \\"%"TS"\\" read-only", filename);
\t\treturn WIMLIB_ERR_OPEN;
\t}
\tfiledes_init(fd_ret, raw_fd);
\treturn 0;
}'''
        new_open = '''static int
open_wim_file(const tchar *filename, struct filedes *fd_ret)
{
\tint sret = filedes_open_slice(filename, fd_ret);
\tif (sret != -1) {
\t\tif (sret != 0)
\t\t\tERROR_WITH_ERRNO("Can't open slice \\"%"TS"\\"", filename);
\t\treturn sret;
\t}
\tint raw_fd = topen(filename, O_RDONLY | O_BINARY);
\tif (raw_fd < 0) {
\t\tERROR_WITH_ERRNO("Can't open \\"%"TS"\\" read-only", filename);
\t\treturn WIMLIB_ERR_OPEN;
\t}
\tfiledes_init(fd_ret, raw_fd);
\treturn 0;
}'''
        assert old_open in wim_c, 'open_wim_file signature changed'
        wim_c = wim_c.replace(old_open, new_open, 1)

        old_stat = '''\t\t/* The file size is needed for enforcing some limits later. */
\t\tif (fstat(wim->in_fd.fd, &stbuf) == 0)
\t\t\twim->file_size = stbuf.st_size;

\t\t/* The absolute path to the WIM is requested so that'''
        new_stat = '''\t\t/* The file size is needed for enforcing some limits later. */
\t\tif (wim->in_fd.slice_size > 0) {
\t\t\twim->file_size = (u64)wim->in_fd.slice_size;
\t\t\twim->filename = TSTRDUP(wimfile);
\t\t\tif (!wim->filename)
\t\t\t\treturn WIMLIB_ERR_NOMEM;
\t\t} else {
\t\tif (fstat(wim->in_fd.fd, &stbuf) == 0)
\t\t\twim->file_size = stbuf.st_size;

\t\t/* The absolute path to the WIM is requested so that'''
        assert old_stat in wim_c, 'begin_read stat block changed'
        wim_c = wim_c.replace(old_stat, new_stat, 1)

        old_rp_end = '''\t\t\telse
\t\t\t\treturn WIMLIB_ERR_NO_FILENAME;
\t\t}
\t}'''
        new_rp_end = '''\t\t\telse
\t\t\t\treturn WIMLIB_ERR_NO_FILENAME;
\t\t}
\t\t}
\t}'''
        assert old_rp_end in wim_c, 'begin_read realpath end block changed'
        wim_c = wim_c.replace(old_rp_end, new_rp_end, 1)

        wim_c_path.write_text(wim_c, encoding='utf-8')

        # Clean stale build dirs whenever patch changes
        for d in ('obj-wim-arm64', 'obj-wim-host'):
            p = ui_out / d
            if p.is_dir():
                shutil.rmtree(p)
        stamp.write_text(PATCH_VERSION, encoding='utf-8')
    return src_dir


def build_device(outdir, ui_out, inputs, docker_image):
    ntfs_build.ensure_ntfs_sysroot(ui_out, inputs, need_src=False)
    ensure_wimlib_src(ui_out, inputs)
    outdir.mkdir(parents=True, exist_ok=True)

    # 1. Extract static ARM64 7zzs
    z_arm = ui_build.fetch_pin(PINS['7zip_arm64'], inputs)
    dst_7z = outdir / '7zzs'
    if not dst_7z.is_file():
        subprocess.run(['tar', '-xJf', str(z_arm), '-C', str(outdir), '7zzs'], check=True)
        dst_7z.chmod(0o755)
    print(dst_7z)

    # 2. Cross-compile static ARM64 wimlib-imagex WITH libntfs-3g & virtual-slice support!
    dst_wim = outdir / 'wimlib-imagex'
    stamp_file = outdir / '.wim-arm64-stamp'
    if not dst_wim.is_file() or not stamp_file.is_file() or stamp_file.read_text().strip() != PATCH_VERSION:
        jobs = str(max(1, min(int(os.environ.get('ERHAI_BUILD_JOBS') or 8), os.cpu_count() or 1)))
        subprocess.run([
            'docker', 'run', '--rm', '--network=none', '--platform=linux/amd64', '--cpus', jobs,
            '--user', f'{os.getuid()}:{os.getgid()}',
            '-v', f'{ui_out}:/work',
            '-v', f'{outdir}:/out',
            '-e', 'PATH=/usr/lib/llvm-21/bin:/usr/bin:/bin',
            docker_image, 'sh', '-c', f'''
                set -e
                mkdir -p /work/obj-wim-arm64 && cd /work/obj-wim-arm64
                if [ ! -f Makefile ]; then
                    CC="clang --target=aarch64-linux-gnu --sysroot=/work/src/sysroot" \
                    AR=llvm-ar RANLIB=llvm-ranlib STRIP=llvm-strip \
                    CFLAGS="-O2 -g0 -I/work/src/sysroot/usr/include" \
                    LDFLAGS="-fuse-ld=lld -static" \
                    LIBNTFS_3G_CFLAGS="-I/work/src/sysroot/usr/include" \
                    LIBNTFS_3G_LIBS="-L/work/src/sysroot/usr/lib/aarch64-linux-gnu -lntfs-3g" \
                    /work/src/wimlib-1.14.4/configure \
                        --host=aarch64-linux-gnu \
                        --without-fuse --with-ntfs-3g \
                        --disable-shared --enable-static >/dev/null
                fi
                make -j{jobs} wimlib-imagex \
                    LDFLAGS="-all-static -fuse-ld=lld -Wl,--gc-sections -Wl,-s -Wl,--build-id=none" \
                    LIBNTFS_3G_LIBS="-L/work/src/sysroot/usr/lib/aarch64-linux-gnu -lntfs-3g" >/dev/null
                cp wimlib-imagex /out/wimlib-imagex
            ''',
        ], check=True)
        stamp_file.write_text(PATCH_VERSION, encoding='utf-8')
    print(dst_wim)


def build_host(outdir, ui_out, inputs, docker_image):
    sysroot = ntfs_build.ensure_ntfs_sysroot(ui_out, inputs, need_src=False)
    ensure_wimlib_src(ui_out, inputs)
    host_dir = outdir / 'host'
    host_dir.mkdir(parents=True, exist_ok=True)

    # 1. Host 7zzs
    dst_7z = host_dir / '7zzs'
    if not dst_7z.is_file():
        z_x64 = inputs / PINS['7zip_x64']['filename']
        if not z_x64.is_file():
            subprocess.run(['curl', '-sL', PINS['7zip_x64']['url'], '-o', str(z_x64)], check=True)
        subprocess.run(['tar', '-xJf', str(z_x64), '-C', str(host_dir), '7zzs'], check=True)
        dst_7z.chmod(0o755)
    print(dst_7z)

    # 2. Host wimlib-imagex WITH libntfs-3g & virtual-slice support!
    dst_wim = host_dir / 'wimlib-imagex'
    stamp_file = host_dir / '.wim-host-stamp'
    if not dst_wim.is_file() or not stamp_file.is_file() or stamp_file.read_text().strip() != PATCH_VERSION:
        libs = sorted(Path('/usr/lib/x86_64-linux-gnu').glob('libntfs-3g.so*'))
        if not libs:
            raise RuntimeError('Host libntfs-3g.so not found in /usr/lib/x86_64-linux-gnu')
        lib_name = libs[-1].name
        # Stage ONLY ntfs-3g/ headers in an isolated dir so host glibc headers are never shadowed
        ntfs_inc = ui_out / 'obj-ntfs-inc'
        if not (ntfs_inc / 'ntfs-3g').is_dir():
            (ntfs_inc / 'ntfs-3g').parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(sysroot / 'usr/include/ntfs-3g', ntfs_inc / 'ntfs-3g', dirs_exist_ok=True)
        jobs = str(max(1, min(int(os.environ.get('ERHAI_BUILD_JOBS') or 8), os.cpu_count() or 1)))
        obj_host = ui_out / 'obj-wim-host'
        if obj_host.is_dir():
            shutil.rmtree(obj_host)
        obj_host.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ)
        env['CC'] = env.get('CC', 'cc')
        env['CFLAGS'] = f'-O2 -g0 -I{ntfs_inc}'
        env['LIBNTFS_3G_CFLAGS'] = f'-I{ntfs_inc}'
        env['LIBNTFS_3G_LIBS'] = f'-L/usr/lib/x86_64-linux-gnu -l:{lib_name}'
        subprocess.run([
            str(ui_out / 'src/wimlib-1.14.4/configure'),
            '--without-fuse', '--with-ntfs-3g',
            '--disable-shared', '--enable-static',
        ], cwd=obj_host, env=env, check=True, stdout=subprocess.DEVNULL)
        subprocess.run([
            'make', f'-j{jobs}', 'wimlib-imagex',
            f'LIBNTFS_3G_LIBS=-L/usr/lib/x86_64-linux-gnu -l:{lib_name}',
        ], cwd=obj_host, env=env, check=True, stdout=subprocess.DEVNULL)
        shutil.copy2(obj_host / 'wimlib-imagex', dst_wim)
        stamp_file.write_text(PATCH_VERSION, encoding='utf-8')
    print(dst_wim)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--host', action='store_true')
    p.add_argument('--ui-out', type=Path, default=ROOT / 'out/ui')
    p.add_argument('--inputs', type=Path)
    p.add_argument('--docker-image', default=ui_build.DEFAULT_DOCKER_IMAGE)
    p.add_argument('outdir', type=Path, nargs='?', default=ROOT / 'out/windeploy')
    args = p.parse_args()
    ui_out = args.ui_out.resolve()
    inputs = (args.inputs or ui_out / 'inputs').resolve()
    outdir = args.outdir.resolve()
    if args.host:
        build_host(outdir, ui_out, inputs, args.docker_image)
    else:
        build_device(outdir, ui_out, inputs, args.docker_image)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
