/* SPDX-License-Identifier: BSD-2-Clause-Patent */
/*
 * Adapted from yzddmr6/onepluspad-2pro-macos boot/stage0/stage0_fdt.h
 * (originally lenzhang/UniXNU-xiaomipad8pro firmware/selector/selector_fdt.h).
 * Byte-only FDT parser safe before MMU enable.
 */
#ifndef ERHAI_STAGE0_FDT_H
#define ERHAI_STAGE0_FDT_H

#include "stage0_multi.h"

#define STAGE0_FDT_MAX (64u << 20)

static inline unsigned stage0_fdt_u32(const stage0_u8 *p)
{
	return ((unsigned)p[0] << 24) | ((unsigned)p[1] << 16) |
	       ((unsigned)p[2] << 8) | (unsigned)p[3];
}

static inline unsigned stage0_fdt_strlen(const stage0_u8 *p, unsigned max_bytes)
{
	unsigned i = 0u;

	while (i < max_bytes && p[i])
		++i;
	return i;
}

static inline int stage0_fdt_has_token(
	const stage0_u8 *bootargs,
	unsigned bootargs_len,
	const char *token,
	unsigned token_len)
{
	unsigned i = 0u, end, j;

	if (!token_len)
		return 0;
	while (i < bootargs_len) {
		while (i < bootargs_len && (bootargs[i] == ' ' || bootargs[i] == '\t'))
			++i;
		end = i;
		while (end < bootargs_len && bootargs[end] != ' ' && bootargs[end] != '\t')
			++end;
		if (end - i == token_len) {
			for (j = 0u; j < token_len && bootargs[i + j] == (stage0_u8)token[j]; ++j)
				;
			if (j == token_len)
				return 1;
		}
		i = end;
	}
	return 0;
}

static inline int stage0_fdt_matches_any(
	const stage0_u8 *bootargs,
	unsigned bootargs_len,
	const char *pattern_list,
	unsigned pattern_cap)
{
	unsigned i = 0u, end;

	if (!pattern_list)
		return 0;
	while (i < pattern_cap && pattern_list[i]) {
		while (i < pattern_cap && (pattern_list[i] == ' ' || pattern_list[i] == '\t'))
			++i;
		end = i;
		while (end < pattern_cap && pattern_list[end] &&
		       pattern_list[end] != ' ' && pattern_list[end] != '\t')
			++end;
		if (end > i && stage0_fdt_has_token(bootargs, bootargs_len, pattern_list + i, end - i))
			return 1;
		i = end;
	}
	return 0;
}

static inline unsigned stage0_fdt_bootmode(
	const stage0_u8 *fdt,
	unsigned max_bytes,
	const char *charger_args,
	unsigned charger_cap,
	const char *recovery_args,
	unsigned recovery_cap)
{
	unsigned totalsize, off_struct, off_strings, size_strings, size_struct;
	unsigned pos, end, depth = 0u, in_chosen = 0u;

	if (!fdt || max_bytes < 40u)
		return STAGE0_MODE_INVALID;
	if (stage0_fdt_u32(fdt) != 0xD00DFEEDu)
		return STAGE0_MODE_INVALID;
	totalsize = stage0_fdt_u32(fdt + 4);
	off_struct = stage0_fdt_u32(fdt + 8);
	off_strings = stage0_fdt_u32(fdt + 12);
	size_strings = stage0_fdt_u32(fdt + 32);
	size_struct = stage0_fdt_u32(fdt + 36);
	if (totalsize < 40u || totalsize > max_bytes)
		return STAGE0_MODE_INVALID;
	if (off_struct > totalsize || size_struct > totalsize - off_struct || (off_struct & 3u))
		return STAGE0_MODE_INVALID;
	if (off_strings > totalsize || size_strings > totalsize - off_strings)
		return STAGE0_MODE_INVALID;

	pos = off_struct;
	end = off_struct + size_struct;
	while (pos + 4u <= end) {
		unsigned tok = stage0_fdt_u32(fdt + pos);
		pos += 4u;
		if (tok == 1u) { /* FDT_BEGIN_NODE */
			unsigned nlen = stage0_fdt_strlen(fdt + pos, end - pos);
			if (pos + nlen >= end)
				return STAGE0_MODE_INVALID;
			if (depth == 1u && nlen == 6u &&
			    fdt[pos] == 'c' && fdt[pos + 1] == 'h' && fdt[pos + 2] == 'o' &&
			    fdt[pos + 3] == 's' && fdt[pos + 4] == 'e' && fdt[pos + 5] == 'n')
				in_chosen = 1u;
			++depth;
			pos = (pos + nlen + 4u) & ~3u;
		} else if (tok == 2u) { /* FDT_END_NODE */
			if (!depth)
				return STAGE0_MODE_INVALID;
			--depth;
			if (depth <= 1u)
				in_chosen = 0u;
		} else if (tok == 3u) { /* FDT_PROP */
			unsigned plen, noff, pad;
			if (pos + 8u > end)
				return STAGE0_MODE_INVALID;
			plen = stage0_fdt_u32(fdt + pos);
			noff = stage0_fdt_u32(fdt + pos + 4);
			pos += 8u;
			pad = (plen + 3u) & ~3u;
			if (pad < plen || plen > end - pos || pad > end - pos)
				return STAGE0_MODE_INVALID;
			if (in_chosen && depth == 2u && noff < size_strings) {
				const stage0_u8 *name = fdt + off_strings + noff;
				unsigned klen = stage0_fdt_strlen(name, size_strings - noff);
				if (klen == 8u &&
				    name[0] == 'b' && name[1] == 'o' && name[2] == 'o' && name[3] == 't' &&
				    name[4] == 'a' && name[5] == 'r' && name[6] == 'g' && name[7] == 's') {
					unsigned blen = stage0_fdt_strlen(fdt + pos, plen);
					if (stage0_fdt_matches_any(fdt + pos, blen, charger_args, charger_cap))
						return STAGE0_MODE_CHARGER;
					if (stage0_fdt_matches_any(fdt + pos, blen, recovery_args, recovery_cap))
						return STAGE0_MODE_RECOVERY;
					return STAGE0_MODE_NORMAL;
				}
			}
			pos += pad;
		} else if (tok == 4u) { /* FDT_NOP */
			continue;
		} else if (tok == 9u) { /* FDT_END */
			return STAGE0_MODE_NORMAL;
		} else {
			return STAGE0_MODE_INVALID;
		}
	}
	return STAGE0_MODE_NORMAL;
}

#endif /* ERHAI_STAGE0_FDT_H */
