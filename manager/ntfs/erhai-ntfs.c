/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (c) 2026 Erhai MultiBoot contributors
 *
 * Pure userspace NTFS file operations helper powered by libntfs-3g.
 * Works directly on block devices (including 4K-sector UFS partitions) with
 * ZERO kernel module dependency (no ntfs3.ko, no fuse.ko), streaming large
 * files (e.g. 8 GiB+ Windows ISOs) in 4 MiB chunks with constant RAM usage.
 *
 * Usage:
 *   erhai-ntfs info  <dev>
 *   erhai-ntfs ls    <dev> <dir>
 *   erhai-ntfs stat  <dev> <path>
 *   erhai-ntfs get   <dev> <path> [offset [length]]
 *   erhai-ntfs put   <dev> <path>
 *   erhai-ntfs mkdir      <dev> <path>
 *   erhai-ntfs rm         <dev> <path>
 *   erhai-ntfs copy-range <dev> <src_path> <offset> <length> <dst_path>
 *   erhai-ntfs import-dir <dev> <local_dir> <ntfs_dst_dir>
 */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <locale.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#include <ntfs-3g/attrib.h>
#include <ntfs-3g/dir.h>
#include <ntfs-3g/inode.h>
#include <ntfs-3g/layout.h>
#include <ntfs-3g/logging.h>
#include <ntfs-3g/unistr.h>
#include <ntfs-3g/volume.h>

#define CHUNK_BYTES (4 * 1024 * 1024)

static void json_print_str(const char *s)
{
    putchar('"');
    for (; s && *s; s++) {
        unsigned char c = (unsigned char)*s;
        if (c == '"' || c == '\\') {
            putchar('\\');
            putchar(c);
        } else if (c == '\n') {
            fputs("\\n", stdout);
        } else if (c == '\r') {
            fputs("\\r", stdout);
        } else if (c == '\t') {
            fputs("\\t", stdout);
        } else if (c < 0x20) {
            printf("\\u%04x", c);
        } else {
            putchar(c);
        }
    }
    putchar('"');
}

static void normalize_path(const char *in, char *out, size_t n)
{
    if (!in || !*in || !strcmp(in, "/")) {
        snprintf(out, n, "/");
        return;
    }
    size_t j = 0;
    if (in[0] != '/' && j + 1 < n)
        out[j++] = '/';
    for (size_t i = 0; in[i] && j + 1 < n; i++) {
        char c = in[i] == '\\' ? '/' : in[i];
        if (c == '/' && j > 0 && out[j - 1] == '/')
            continue;
        out[j++] = c;
    }
    while (j > 1 && out[j - 1] == '/')
        j--;
    out[j] = '\0';
}

static int split_parent_base(const char *norm, char *parent, size_t pn, char *base, size_t bn)
{
    if (!strcmp(norm, "/"))
        return -1;
    const char *slash = strrchr(norm, '/');
    if (!slash || !slash[1])
        return -1;
    if (slash == norm) {
        snprintf(parent, pn, "/");
    } else {
        size_t len = (size_t)(slash - norm);
        if (len >= pn)
            return -1;
        memcpy(parent, norm, len);
        parent[len] = '\0';
    }
    snprintf(base, bn, "%s", slash + 1);
    return base[0] ? 0 : -1;
}

static int64_t inode_file_size(ntfs_inode *ni)
{
    if (!ni || (ni->mrec->flags & MFT_RECORD_IS_DIRECTORY))
        return 0;
    ntfs_attr *na = ntfs_attr_open(ni, AT_DATA, AT_UNNAMED, 0);
    if (!na)
        return ni->data_size;
    int64_t sz = (int64_t)na->data_size;
    ntfs_attr_close(na);
    return sz;
}

typedef struct {
    ntfs_volume *vol;
    int count;
} ls_ctx_t;

static int ls_filldir(void *dirent, const ntfschar *name, const int name_len,
                      const int name_type, const s64 pos, const MFT_REF mref,
                      const unsigned dt_type)
{
    (void)pos;
    ls_ctx_t *ctx = (ls_ctx_t *)dirent;
    if (name_type == FILE_NAME_DOS)
        return 0;

    char *utf8 = NULL;
    int ulen = ntfs_ucstombs(name, name_len, &utf8, 0);
    if (ulen < 0 || !utf8)
        return 0;

    /* Skip dot entries and internal NTFS metadata entries ($MFT, $Bitmap, etc.) */
    if (!strcmp(utf8, ".") || !strcmp(utf8, "..") || utf8[0] == '$') {
        free(utf8);
        return 0;
    }

    int is_dir = (dt_type == NTFS_DT_DIR);
    int64_t sz = 0;
    ntfs_inode *ni = ntfs_inode_open(ctx->vol, mref);
    if (ni) {
        is_dir = (ni->mrec->flags & MFT_RECORD_IS_DIRECTORY) ? 1 : 0;
        if (!is_dir)
            sz = inode_file_size(ni);
        ntfs_inode_close(ni);
    }

    if (ctx->count > 0)
        putchar(',');
    fputs("{\"name\":", stdout);
    json_print_str(utf8);
    printf(",\"is_dir\":%s,\"size\":%lld}", is_dir ? "true" : "false", (long long)sz);
    ctx->count++;
    free(utf8);
    return 0;
}

static ntfs_volume *open_vol(const char *dev, int writable)
{
    ntfs_mount_flags flags = NTFS_MNT_RECOVER | (writable ? 0 : NTFS_MNT_RDONLY);
    ntfs_volume *vol = ntfs_mount(dev, flags);
    if (!vol) {
        fprintf(stderr, "erhai-ntfs: cannot mount %s (%s): %s\n",
                dev, writable ? "rw" : "ro", strerror(errno));
    }
    return vol;
}

static int cmd_info(const char *dev)
{
    ntfs_volume *vol = open_vol(dev, 0);
    if (!vol)
        return 1;
    ntfs_volume_get_free_space(vol);
    int64_t total = (int64_t)vol->nr_clusters * (int64_t)vol->cluster_size;
    int64_t free_b = (int64_t)vol->free_clusters * (int64_t)vol->cluster_size;
    fputs("{\"total_bytes\":", stdout);
    printf("%lld,\"free_bytes\":%lld,\"cluster_size\":%u,\"label\":",
           (long long)total, (long long)free_b, (unsigned)vol->cluster_size);
    json_print_str(vol->vol_name ? vol->vol_name : "");
    puts("}");
    ntfs_umount(vol, FALSE);
    return 0;
}

static int cmd_ls(const char *dev, const char *raw_dir)
{
    char dir[4096];
    normalize_path(raw_dir, dir, sizeof dir);
    ntfs_volume *vol = open_vol(dev, 0);
    if (!vol)
        return 1;
    ntfs_inode *ni = ntfs_pathname_to_inode(vol, NULL, dir);
    if (!ni) {
        fprintf(stderr, "erhai-ntfs: not found: %s\n", dir);
        ntfs_umount(vol, FALSE);
        return 2;
    }
    if (!(ni->mrec->flags & MFT_RECORD_IS_DIRECTORY)) {
        fprintf(stderr, "erhai-ntfs: not a directory: %s\n", dir);
        ntfs_inode_close(ni);
        ntfs_umount(vol, FALSE);
        return 1;
    }
    putchar('[');
    s64 pos = 0;
    ls_ctx_t ctx = { .vol = vol, .count = 0 };
    int rc = ntfs_readdir(ni, &pos, &ctx, ls_filldir);
    puts("]");
    ntfs_inode_close(ni);
    ntfs_umount(vol, FALSE);
    return rc ? 1 : 0;
}

static int cmd_stat(const char *dev, const char *raw_path)
{
    char path[4096];
    normalize_path(raw_path, path, sizeof path);
    ntfs_volume *vol = open_vol(dev, 0);
    if (!vol)
        return 1;
    ntfs_inode *ni = ntfs_pathname_to_inode(vol, NULL, path);
    if (!ni) {
        ntfs_umount(vol, FALSE);
        return 2;
    }
    int is_dir = (ni->mrec->flags & MFT_RECORD_IS_DIRECTORY) ? 1 : 0;
    int64_t sz = is_dir ? 0 : inode_file_size(ni);
    printf("{\"exists\":true,\"is_dir\":%s,\"size\":%lld}\n",
           is_dir ? "true" : "false", (long long)sz);
    ntfs_inode_close(ni);
    ntfs_umount(vol, FALSE);
    return 0;
}

static int cmd_get(const char *dev, const char *raw_path, int64_t offset, int64_t length)
{
    char path[4096];
    normalize_path(raw_path, path, sizeof path);
    ntfs_volume *vol = open_vol(dev, 0);
    if (!vol)
        return 1;
    ntfs_inode *ni = ntfs_pathname_to_inode(vol, NULL, path);
    if (!ni) {
        fprintf(stderr, "erhai-ntfs: not found: %s\n", path);
        ntfs_umount(vol, FALSE);
        return 2;
    }
    if (ni->mrec->flags & MFT_RECORD_IS_DIRECTORY) {
        fprintf(stderr, "erhai-ntfs: cannot read directory: %s\n", path);
        ntfs_inode_close(ni);
        ntfs_umount(vol, FALSE);
        return 1;
    }
    ntfs_attr *na = ntfs_attr_open(ni, AT_DATA, AT_UNNAMED, 0);
    if (!na) {
        fprintf(stderr, "erhai-ntfs: cannot open $DATA: %s\n", strerror(errno));
        ntfs_inode_close(ni);
        ntfs_umount(vol, FALSE);
        return 1;
    }

    int64_t file_sz = (int64_t)na->data_size;
    if (offset < 0) offset = 0;
    if (offset > file_sz) offset = file_sz;
    int64_t rem = (length < 0 || offset + length > file_sz) ? (file_sz - offset) : length;

    unsigned char *buf = malloc(CHUNK_BYTES);
    if (!buf) {
        ntfs_attr_close(na);
        ntfs_inode_close(ni);
        ntfs_umount(vol, FALSE);
        return 1;
    }

    int rc = 0;
    int64_t pos = offset;
    while (rem > 0) {
        s64 want = rem > CHUNK_BYTES ? CHUNK_BYTES : (s64)rem;
        s64 got = ntfs_attr_pread(na, pos, want, buf);
        if (got <= 0) {
            rc = 1;
            break;
        }
        size_t off = 0;
        while (off < (size_t)got) {
            ssize_t w = write(STDOUT_FILENO, buf + off, (size_t)got - off);
            if (w <= 0) {
                rc = 1;
                break;
            }
            off += (size_t)w;
        }
        if (rc)
            break;
        pos += got;
        rem -= got;
    }
    free(buf);
    ntfs_attr_close(na);
    ntfs_inode_close(ni);
    ntfs_umount(vol, FALSE);
    return rc;
}

static int cmd_put(const char *dev, const char *raw_path)
{
    char path[4096], parent[4096], base[512];
    normalize_path(raw_path, path, sizeof path);
    if (split_parent_base(path, parent, sizeof parent, base, sizeof base) != 0) {
        fprintf(stderr, "erhai-ntfs: invalid target path: %s\n", raw_path);
        return 1;
    }

    ntfs_volume *vol = open_vol(dev, 1);
    if (!vol)
        return 1;

    ntfs_inode *ni = ntfs_pathname_to_inode(vol, NULL, path);
    if (ni) {
        if (ni->mrec->flags & MFT_RECORD_IS_DIRECTORY) {
            fprintf(stderr, "erhai-ntfs: target is a directory: %s\n", path);
            ntfs_inode_close(ni);
            ntfs_umount(vol, FALSE);
            return 1;
        }
    } else {
        ntfs_inode *dir_ni = ntfs_pathname_to_inode(vol, NULL, parent);
        if (!dir_ni) {
            fprintf(stderr, "erhai-ntfs: parent directory not found: %s\n", parent);
            ntfs_umount(vol, FALSE);
            return 2;
        }
        ntfschar *uname = NULL;
        int ulen = ntfs_mbstoucs(base, &uname);
        if (ulen <= 0 || !uname) {
            fprintf(stderr, "erhai-ntfs: invalid UTF-8 filename: %s\n", base);
            ntfs_inode_close(dir_ni);
            ntfs_umount(vol, FALSE);
            return 1;
        }
        ni = ntfs_create(dir_ni, 0, uname, (u8)ulen, S_IFREG);
        free(uname);
        ntfs_inode_close(dir_ni);
        if (!ni) {
            fprintf(stderr, "erhai-ntfs: ntfs_create failed for %s: %s\n", path, strerror(errno));
            ntfs_umount(vol, FALSE);
            return 1;
        }
    }

    ntfs_attr *na = ntfs_attr_open(ni, AT_DATA, AT_UNNAMED, 0);
    if (!na) {
        fprintf(stderr, "erhai-ntfs: cannot open $DATA: %s\n", strerror(errno));
        ntfs_inode_close(ni);
        ntfs_umount(vol, FALSE);
        return 1;
    }

    if (ntfs_attr_truncate(na, 0) != 0) {
        fprintf(stderr, "erhai-ntfs: truncate failed: %s\n", strerror(errno));
        ntfs_attr_close(na);
        ntfs_inode_close(ni);
        ntfs_umount(vol, FALSE);
        return 1;
    }

    unsigned char *buf = malloc(CHUNK_BYTES);
    if (!buf) {
        ntfs_attr_close(na);
        ntfs_inode_close(ni);
        ntfs_umount(vol, FALSE);
        return 1;
    }

    int rc = 0;
    s64 pos = 0;
    for (;;) {
        size_t filled = 0;
        while (filled < CHUNK_BYTES) {
            ssize_t r = read(STDIN_FILENO, buf + filled, CHUNK_BYTES - filled);
            if (r < 0) {
                if (errno == EINTR)
                    continue;
                rc = 1;
                break;
            }
            if (r == 0)
                break;
            filled += (size_t)r;
        }
        if (rc)
            break;
        if (filled == 0)
            break;
        size_t off = 0;
        while (off < filled) {
            s64 w = ntfs_attr_pwrite(na, pos, (s64)(filled - off), buf + off);
            if (w <= 0) {
                fprintf(stderr, "erhai-ntfs: write failed at offset %lld: %s\n",
                        (long long)pos, strerror(errno));
                rc = 1;
                break;
            }
            pos += w;
            off += (size_t)w;
        }
        if (rc)
            break;
    }

    free(buf);
    ntfs_attr_close(na);
    ntfs_inode_sync(ni);
    ntfs_inode_close(ni);
    ntfs_umount(vol, FALSE);
    return rc;
}

static int cmd_mkdir(const char *dev, const char *raw_path)
{
    char path[4096], parent[4096], base[512];
    normalize_path(raw_path, path, sizeof path);
    if (split_parent_base(path, parent, sizeof parent, base, sizeof base) != 0) {
        fprintf(stderr, "erhai-ntfs: invalid directory path: %s\n", raw_path);
        return 1;
    }
    ntfs_volume *vol = open_vol(dev, 1);
    if (!vol)
        return 1;
    ntfs_inode *existing = ntfs_pathname_to_inode(vol, NULL, path);
    if (existing) {
        int is_dir = (existing->mrec->flags & MFT_RECORD_IS_DIRECTORY) ? 1 : 0;
        ntfs_inode_close(existing);
        ntfs_umount(vol, FALSE);
        return is_dir ? 0 : 1;
    }
    ntfs_inode *dir_ni = ntfs_pathname_to_inode(vol, NULL, parent);
    if (!dir_ni) {
        fprintf(stderr, "erhai-ntfs: parent directory not found: %s\n", parent);
        ntfs_umount(vol, FALSE);
        return 2;
    }
    ntfschar *uname = NULL;
    int ulen = ntfs_mbstoucs(base, &uname);
    if (ulen <= 0 || !uname) {
        ntfs_inode_close(dir_ni);
        ntfs_umount(vol, FALSE);
        return 1;
    }
    ntfs_inode *created = ntfs_create(dir_ni, 0, uname, (u8)ulen, S_IFDIR);
    free(uname);
    ntfs_inode_close(dir_ni);
    if (!created) {
        fprintf(stderr, "erhai-ntfs: mkdir failed: %s\n", strerror(errno));
        ntfs_umount(vol, FALSE);
        return 1;
    }
    ntfs_inode_close(created);
    ntfs_umount(vol, FALSE);
    return 0;
}

static int cmd_rm(const char *dev, const char *raw_path)
{
    char path[4096], parent[4096], base[512];
    normalize_path(raw_path, path, sizeof path);
    if (split_parent_base(path, parent, sizeof parent, base, sizeof base) != 0) {
        fprintf(stderr, "erhai-ntfs: invalid path: %s\n", raw_path);
        return 1;
    }
    ntfs_volume *vol = open_vol(dev, 1);
    if (!vol)
        return 1;
    ntfs_inode *dir_ni = ntfs_pathname_to_inode(vol, NULL, parent);
    ntfs_inode *ni = ntfs_pathname_to_inode(vol, NULL, path);
    if (!dir_ni || !ni) {
        if (ni) ntfs_inode_close(ni);
        if (dir_ni) ntfs_inode_close(dir_ni);
        ntfs_umount(vol, FALSE);
        return 2;
    }
    ntfschar *uname = NULL;
    int ulen = ntfs_mbstoucs(base, &uname);
    if (ulen <= 0 || !uname) {
        ntfs_inode_close(ni);
        ntfs_inode_close(dir_ni);
        ntfs_umount(vol, FALSE);
        return 1;
    }
    /* Note: ntfs_delete closes both ni and dir_ni internally on success or failure */
    int rc = ntfs_delete(vol, path, ni, dir_ni, uname, (u8)ulen);
    free(uname);
    if (rc != 0)
        fprintf(stderr, "erhai-ntfs: delete failed for %s: %s\n", path, strerror(errno));
    ntfs_umount(vol, FALSE);
    return rc ? 1 : 0;
}

static int ensure_dir_open(ntfs_volume *vol, const char *norm_dir)
{
    if (!strcmp(norm_dir, "/"))
        return 0;
    ntfs_inode *existing = ntfs_pathname_to_inode(vol, NULL, norm_dir);
    if (existing) {
        int is_dir = (existing->mrec->flags & MFT_RECORD_IS_DIRECTORY) ? 1 : 0;
        ntfs_inode_close(existing);
        return is_dir ? 0 : -1;
    }
    char parent[4096], base[512];
    if (split_parent_base(norm_dir, parent, sizeof parent, base, sizeof base) != 0)
        return -1;
    if (ensure_dir_open(vol, parent) != 0)
        return -1;
    ntfs_inode *dir_ni = ntfs_pathname_to_inode(vol, NULL, parent);
    if (!dir_ni)
        return -1;
    ntfschar *uname = NULL;
    int ulen = ntfs_mbstoucs(base, &uname);
    if (ulen <= 0 || !uname) {
        ntfs_inode_close(dir_ni);
        return -1;
    }
    ntfs_inode *created = ntfs_create(dir_ni, 0, uname, (u8)ulen, S_IFDIR);
    free(uname);
    ntfs_inode_close(dir_ni);
    if (!created)
        return -1;
    ntfs_inode_close(created);
    return 0;
}

static ntfs_inode *open_or_create_file(ntfs_volume *vol, const char *norm_path)
{
    char parent[4096], base[512];
    if (split_parent_base(norm_path, parent, sizeof parent, base, sizeof base) != 0)
        return NULL;
    if (ensure_dir_open(vol, parent) != 0)
        return NULL;
    ntfs_inode *ni = ntfs_pathname_to_inode(vol, NULL, norm_path);
    if (ni) {
        if (ni->mrec->flags & MFT_RECORD_IS_DIRECTORY) {
            ntfs_inode_close(ni);
            return NULL;
        }
        return ni;
    }
    ntfs_inode *dir_ni = ntfs_pathname_to_inode(vol, NULL, parent);
    if (!dir_ni)
        return NULL;
    ntfschar *uname = NULL;
    int ulen = ntfs_mbstoucs(base, &uname);
    if (ulen <= 0 || !uname) {
        ntfs_inode_close(dir_ni);
        return NULL;
    }
    ni = ntfs_create(dir_ni, 0, uname, (u8)ulen, S_IFREG);
    free(uname);
    ntfs_inode_close(dir_ni);
    return ni;
}

static int cmd_copy_range(const char *dev, const char *raw_src, int64_t offset,
                          int64_t length, const char *raw_dst)
{
    char src_path[4096], dst_path[4096];
    normalize_path(raw_src, src_path, sizeof src_path);
    normalize_path(raw_dst, dst_path, sizeof dst_path);
    if (!strcmp(src_path, dst_path)) {
        fprintf(stderr, "erhai-ntfs: src and dst cannot be identical\n");
        return 1;
    }

    ntfs_volume *vol = open_vol(dev, 1);
    if (!vol)
        return 1;

    ntfs_inode *src_ni = ntfs_pathname_to_inode(vol, NULL, src_path);
    if (!src_ni || (src_ni->mrec->flags & MFT_RECORD_IS_DIRECTORY)) {
        fprintf(stderr, "erhai-ntfs: source file not found: %s\n", src_path);
        if (src_ni) ntfs_inode_close(src_ni);
        ntfs_umount(vol, FALSE);
        return 2;
    }
    ntfs_attr *src_na = ntfs_attr_open(src_ni, AT_DATA, AT_UNNAMED, 0);
    if (!src_na) {
        fprintf(stderr, "erhai-ntfs: cannot open source $DATA: %s\n", strerror(errno));
        ntfs_inode_close(src_ni);
        ntfs_umount(vol, FALSE);
        return 1;
    }

    int64_t file_sz = (int64_t)src_na->data_size;
    if (offset < 0 || offset > file_sz || length < 0 || offset + length > file_sz) {
        fprintf(stderr, "erhai-ntfs: invalid copy range off=%lld len=%lld size=%lld\n",
                (long long)offset, (long long)length, (long long)file_sz);
        ntfs_attr_close(src_na);
        ntfs_inode_close(src_ni);
        ntfs_umount(vol, FALSE);
        return 1;
    }

    ntfs_inode *dst_ni = open_or_create_file(vol, dst_path);
    if (!dst_ni) {
        fprintf(stderr, "erhai-ntfs: cannot create destination %s: %s\n", dst_path, strerror(errno));
        ntfs_attr_close(src_na);
        ntfs_inode_close(src_ni);
        ntfs_umount(vol, FALSE);
        return 1;
    }
    ntfs_attr *dst_na = ntfs_attr_open(dst_ni, AT_DATA, AT_UNNAMED, 0);
    if (!dst_na || ntfs_attr_truncate(dst_na, 0) != 0) {
        fprintf(stderr, "erhai-ntfs: cannot prepare destination $DATA: %s\n", strerror(errno));
        if (dst_na) ntfs_attr_close(dst_na);
        ntfs_inode_close(dst_ni);
        ntfs_attr_close(src_na);
        ntfs_inode_close(src_ni);
        ntfs_umount(vol, FALSE);
        return 1;
    }

    unsigned char *buf = malloc(CHUNK_BYTES);
    if (!buf) {
        ntfs_attr_close(dst_na);
        ntfs_inode_close(dst_ni);
        ntfs_attr_close(src_na);
        ntfs_inode_close(src_ni);
        ntfs_umount(vol, FALSE);
        return 1;
    }

    int rc = 0;
    int64_t done = 0;
    int64_t last_report = 0;
    while (done < length) {
        int64_t rem = length - done;
        s64 want = rem > CHUNK_BYTES ? CHUNK_BYTES : (s64)rem;
        s64 got = ntfs_attr_pread(src_na, offset + done, want, buf);
        if (got <= 0) {
            fprintf(stderr, "erhai-ntfs: read error at %lld: %s\n",
                    (long long)(offset + done), strerror(errno));
            rc = 1;
            break;
        }
        s64 off = 0;
        while (off < got) {
            s64 w = ntfs_attr_pwrite(dst_na, done + off, got - off, buf + off);
            if (w <= 0) {
                fprintf(stderr, "erhai-ntfs: write error at %lld: %s\n",
                        (long long)(done + off), strerror(errno));
                rc = 1;
                break;
            }
            off += w;
        }
        if (rc)
            break;
        done += got;
        if (done - last_report >= 64 * 1024 * 1024 || done == length) {
            fprintf(stderr, "PROGRESS %lld %lld\n", (long long)done, (long long)length);
            fflush(stderr);
            last_report = done;
        }
    }

    free(buf);
    ntfs_attr_close(dst_na);
    ntfs_inode_sync(dst_ni);
    ntfs_inode_close(dst_ni);
    ntfs_attr_close(src_na);
    ntfs_inode_close(src_ni);
    ntfs_umount(vol, FALSE);
    return rc;
}

static int import_tree_rec(ntfs_volume *vol, const char *local_dir, const char *ntfs_dir,
                           unsigned char *buf, int *files_copied)
{
    if (ensure_dir_open(vol, ntfs_dir) != 0) {
        fprintf(stderr, "erhai-ntfs: failed to create dir %s: %s\n", ntfs_dir, strerror(errno));
        return -1;
    }
    DIR *dp = opendir(local_dir);
    if (!dp) {
        fprintf(stderr, "erhai-ntfs: opendir %s failed: %s\n", local_dir, strerror(errno));
        return -1;
    }
    struct dirent *de;
    int rc = 0;
    while ((de = readdir(dp)) != NULL) {
        if (!strcmp(de->d_name, ".") || !strcmp(de->d_name, ".."))
            continue;
        char lpath[4096], npath[4096];
        snprintf(lpath, sizeof lpath, "%s/%s", local_dir, de->d_name);
        if (!strcmp(ntfs_dir, "/"))
            snprintf(npath, sizeof npath, "/%s", de->d_name);
        else
            snprintf(npath, sizeof npath, "%s/%s", ntfs_dir, de->d_name);

        struct stat st;
        if (lstat(lpath, &st) != 0)
            continue;
        if (S_ISDIR(st.st_mode)) {
            if (import_tree_rec(vol, lpath, npath, buf, files_copied) != 0) {
                rc = -1;
                break;
            }
        } else if (S_ISREG(st.st_mode)) {
            int fd = open(lpath, O_RDONLY);
            if (fd < 0) {
                fprintf(stderr, "erhai-ntfs: open %s failed: %s\n", lpath, strerror(errno));
                rc = -1;
                break;
            }
            ntfs_inode *ni = open_or_create_file(vol, npath);
            if (!ni) {
                fprintf(stderr, "erhai-ntfs: create %s failed: %s\n", npath, strerror(errno));
                close(fd);
                rc = -1;
                break;
            }
            ntfs_attr *na = ntfs_attr_open(ni, AT_DATA, AT_UNNAMED, 0);
            if (!na || ntfs_attr_truncate(na, 0) != 0) {
                if (na) ntfs_attr_close(na);
                ntfs_inode_close(ni);
                close(fd);
                rc = -1;
                break;
            }
            s64 pos = 0;
            for (;;) {
                ssize_t r = read(fd, buf, CHUNK_BYTES);
                if (r < 0) {
                    if (errno == EINTR) continue;
                    rc = -1;
                    break;
                }
                if (r == 0) break;
                ssize_t off = 0;
                while (off < r) {
                    s64 w = ntfs_attr_pwrite(na, pos, (s64)(r - off), buf + off);
                    if (w <= 0) {
                        rc = -1;
                        break;
                    }
                    pos += w;
                    off += (ssize_t)w;
                }
                if (rc) break;
            }
            ntfs_attr_close(na);
            ntfs_inode_sync(ni);
            ntfs_inode_close(ni);
            close(fd);
            if (rc) break;
            (*files_copied)++;
        }
    }
    closedir(dp);
    return rc;
}

static int cmd_import_dir(const char *dev, const char *local_dir, const char *raw_dst_dir)
{
    char dst_dir[4096];
    normalize_path(raw_dst_dir, dst_dir, sizeof dst_dir);
    ntfs_volume *vol = open_vol(dev, 1);
    if (!vol)
        return 1;
    unsigned char *buf = malloc(CHUNK_BYTES);
    if (!buf) {
        ntfs_umount(vol, FALSE);
        return 1;
    }
    int files_copied = 0;
    int rc = import_tree_rec(vol, local_dir, dst_dir, buf, &files_copied);
    free(buf);
    ntfs_umount(vol, FALSE);
    if (rc == 0)
        printf("{\"files_copied\":%d}\n", files_copied);
    return rc ? 1 : 0;
}

int main(int argc, char **argv)
{
    setlocale(LC_ALL, "C.UTF-8");
    ntfs_log_set_handler(ntfs_log_handler_stderr);
    ntfs_log_clear_levels(NTFS_LOG_LEVEL_PROGRESS | NTFS_LOG_LEVEL_INFO | NTFS_LOG_LEVEL_VERBOSE);

    if (argc < 3) {
        fprintf(stderr, "Usage: erhai-ntfs <info|ls|stat|get|put|mkdir|rm> <dev> [path ...]\n");
        return 2;
    }
    const char *cmd = argv[1];
    const char *dev = argv[2];
    if (!strcmp(cmd, "info"))
        return cmd_info(dev);
    if (!strcmp(cmd, "ls"))
        return cmd_ls(dev, argc >= 4 ? argv[3] : "/");
    if (!strcmp(cmd, "stat") && argc >= 4)
        return cmd_stat(dev, argv[3]);
    if (!strcmp(cmd, "get") && argc >= 4) {
        int64_t off = argc >= 5 ? strtoll(argv[4], NULL, 10) : 0;
        int64_t len = argc >= 6 ? strtoll(argv[5], NULL, 10) : -1;
        return cmd_get(dev, argv[3], off, len);
    }
    if (!strcmp(cmd, "put") && argc >= 4)
        return cmd_put(dev, argv[3]);
    if (!strcmp(cmd, "mkdir") && argc >= 4)
        return cmd_mkdir(dev, argv[3]);
    if (!strcmp(cmd, "rm") && argc >= 4)
        return cmd_rm(dev, argv[3]);
    if (!strcmp(cmd, "copy-range") && argc >= 7) {
        int64_t off = strtoll(argv[4], NULL, 10);
        int64_t len = strtoll(argv[5], NULL, 10);
        return cmd_copy_range(dev, argv[3], off, len, argv[6]);
    }
    if (!strcmp(cmd, "import-dir") && argc >= 5)
        return cmd_import_dir(dev, argv[3], argv[4]);

    fprintf(stderr, "erhai-ntfs: unknown command or missing arguments\n");
    return 2;
}
