/* SPDX-License-Identifier: BSD-2-Clause-Patent */
/* Verify a SHNGDATA store produced by tools/shng-shrink.py opens cleanly with
 * the actual macOS kernel driver PersistOverlay.h from onepluspad-2pro-macos. */
#include <cstdio>
#include <cstdlib>
#include <cstdint>
#include <cstring>
#include <vector>
#include "PersistOverlay.h"

struct FileOps {
    FILE *f;
    bool read(uint64_t block, uint32_t count, void *dst) {
        if (fseeko(f, static_cast<off_t>(block) * persist::kBlock, SEEK_SET) != 0) return false;
        return fread(dst, persist::kBlock, count, f) == count;
    }
    bool write(uint64_t, uint32_t, const void *) { return false; }
    bool sync() { return true; }
};

int main(int argc, char **argv) {
    if (argc != 4) {
        fprintf(stderr, "usage: %s <store.img> <expected_pages> <seed_sha256_hex>\n", argv[0]);
        return 2;
    }
    FILE *f = fopen(argv[1], "rb");
    if (!f) { perror("fopen"); return 1; }
    uint64_t pages = strtoull(argv[2], nullptr, 10);
    uint8_t seed[32] = {};
    if (strlen(argv[3]) != 64) { fprintf(stderr, "bad hex\n"); return 2; }
    for (int i = 0; i < 32; ++i) {
        unsigned v = 0;
        if (sscanf(argv[3] + 2 * i, "%2x", &v) != 1) return 2;
        seed[i] = static_cast<uint8_t>(v);
    }
    FileOps ops{f};
    std::vector<uint8_t> bitmap(persist::bitmapBlocks(pages) * persist::kBlock, 0);
    persist::Overlay ov;
    auto st = ov.open(ops, pages, seed, /*ro=*/true, bitmap.data(), /*systemSeed=*/true);
    fclose(f);
    if (st != persist::Open::Resumed || !ov.active || !ov.selfContained || !ov.system || !ov.sameSeed) {
        fprintf(stderr, "PersistOverlay::open FAILED: status=%d header=%d active=%d self=%d sys=%d same=%d\n",
                static_cast<int>(st), ov.header, ov.active, ov.selfContained, ov.system, ov.sameSeed);
        return 1;
    }
    printf("PersistOverlay::open RESUMED OK (pages=%llu present=%llu gen=%llu)\n",
           static_cast<unsigned long long>(ov.pages),
           static_cast<unsigned long long>(ov.present),
           static_cast<unsigned long long>(ov.generation));
    return 0;
}
