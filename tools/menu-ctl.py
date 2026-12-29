#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Manage EFI/UniXNU/unixnu.toml boot entries (EFI, Linux, or Stage 0 extra boot.img slots)."""
import argparse
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SLOTBOOT = ROOT / 'out/slotboot.efi'
UTIL_ACTIONS = frozenset(('reset', 'shutdown', 'fastboot', 'exit', 'tools'))
PICKER_MAX_OS = 4


def fail(msg):
    raise ValueError(msg)


def toml_quote(val, field):
    if not isinstance(val, str):
        fail(f'{field} must be a string')
    out = ['"']
    for ch in val:
        code = ord(ch)
        if code < 0x20 or code >= 0x7F:
            fail(f'{field} must be printable ASCII (got U+{code:04X})')
        out.append('\\\\' if ch == '\\' else '\\"' if ch == '"' else ch)
    out.append('"')
    return ''.join(out)


def require_abs_path(path, field):
    if not path or path[0] not in ('/', '\\'):
        fail(f'{field} must start with "/" or "\\"')
    return path


def resolve_config(args):
    if args.config:
        return args.config
    if args.esp:
        return args.esp / 'EFI/UniXNU/unixnu.toml'
    fail('specify --config or --esp')


def split_blocks(text):
    """Split a TOML document into header blocks starting at '[' lines, preserving comments and formatting."""
    return re.split(r'(?m)^(?=[ \t]*\[)', text)


def block_entry_id(block):
    if not re.match(r'^\s*\[\[entry\]\]\s*$', block.splitlines()[0] if block else ''):
        return None
    m = re.search(r'^\s*id\s*=\s*(?:"([^"\\]*)"|\'([^\']*)\')', block, re.M)
    return (m[1] if m[1] is not None else m[2]) if m else None


def is_utility(entry):
    return entry.get('type') == 'action' and entry.get('action') in UTIL_ACTIONS


def render_entry(fields):
    lines = ['[[entry]]']
    for key, val in fields:
        if val is not None:
            lines.append(f'{key} = {toml_quote(val, key)}')
    return '\n'.join(lines) + '\n'


def write_atomic(path, text):
    tomllib.loads(text)
    path = Path(path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.unixnu.', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except Exception:
        Path(tmp).unlink(missing_ok=True)
        raise


def upsert_entry(text, entry_id, block_text):
    blocks = split_blocks(text)
    for i, blk in enumerate(blocks):
        if block_entry_id(blk) == entry_id:
            blocks[i] = block_text + ('\n' if i + 1 < len(blocks) else '')
            return ''.join(blocks)
    # Insert before the first utility action (reset/shutdown/fastboot) or installer entry so OS entries stay grouped.
    doc = tomllib.loads(text)
    util_ids = {e.get('id') for e in doc.get('entry', []) if is_utility(e) or e.get('id') == 'installer'}
    insert_at = len(blocks)
    for i, blk in enumerate(blocks):
        eid = block_entry_id(blk)
        if eid in util_ids:
            insert_at = i
            break
    if insert_at > 0 and not blocks[insert_at - 1].endswith('\n\n'):
        blocks[insert_at - 1] = blocks[insert_at - 1].rstrip('\n') + '\n\n'
    blocks.insert(insert_at, block_text + ('\n' if insert_at < len(blocks) else ''))
    return ''.join(blocks)


def remove_entry(text, entry_id):
    doc = tomllib.loads(text)
    entries = doc.get('entry', [])
    remaining_os = [e for e in entries if e.get('id') != entry_id and not is_utility(e) and e.get('id') != 'installer']
    if not remaining_os:
        fail('refusing to remove the last remaining OS entry')
    blocks = split_blocks(text)
    new_blocks = [b for b in blocks if block_entry_id(b) != entry_id]
    if len(new_blocks) == len(blocks):
        fail(f'entry {entry_id!r} not found')
    updated = ''.join(new_blocks)
    if (doc.get('boot') or {}).get('default') == entry_id:
        updated = set_boot_key(updated, 'default', toml_quote(remaining_os[0]['id'], 'default'))
    return updated


def set_boot_key(text, key, raw_value):
    blocks = split_blocks(text)
    for i, blk in enumerate(blocks):
        if re.match(r'^\s*\[boot\]\s*$', blk.splitlines()[0] if blk else ''):
            pat = re.compile(rf'^(\s*{re.escape(key)}\s*=\s*).*?(\s*(?:#.*)?)$', re.M)
            if pat.search(blk):
                blocks[i] = pat.sub(rf'\g<1>{raw_value}\g<2>', blk, count=1)
            else:
                blocks[i] = blk.rstrip('\n') + f'\n{key} = {raw_value}\n\n'
            return ''.join(blocks)
    fail('no [boot] section in unixnu.toml')


def rename_entry(text, entry_id, new_title):
    quoted = toml_quote(new_title, 'title')
    blocks = split_blocks(text)
    for i, blk in enumerate(blocks):
        if block_entry_id(blk) == entry_id:
            pat = re.compile(r'^(\s*title\s*=\s*).*?(\s*(?:#.*)?)$', re.M)
            if pat.search(blk):
                blocks[i] = pat.sub(rf'\g<1>{quoted}\g<2>', blk, count=1)
            else:
                blocks[i] = blk.rstrip('\n') + f'\ntitle = {quoted}\n\n'
            return ''.join(blocks)
    fail(f'entry {entry_id!r} not found')


def move_entry(text, entry_id, direction):
    """Move a non-utility [[entry]] up (direction < 0) or down (direction > 0) among non-utility entries."""
    doc = tomllib.loads(text)
    util_ids = {e.get('id') for e in doc.get('entry', []) if is_utility(e)}
    blocks = split_blocks(text)
    order_indices = [
        i for i, blk in enumerate(blocks)
        if (eid := block_entry_id(blk)) is not None and eid not in util_ids
    ]
    pos = None
    for idx_in_order, blk_idx in enumerate(order_indices):
        if block_entry_id(blocks[blk_idx]) == entry_id:
            pos = idx_in_order
            break
    if pos is None:
        fail(f'entry {entry_id!r} not found')
    target_pos = pos + (-1 if direction < 0 else 1)
    if target_pos < 0 or target_pos >= len(order_indices):
        return text
    ia, ib = order_indices[pos], order_indices[target_pos]
    ba = blocks[ia].rstrip('\n')
    bb = blocks[ib].rstrip('\n')
    blocks[ia] = bb + ('\n\n' if ia + 1 < len(blocks) else '\n')
    blocks[ib] = ba + ('\n\n' if ib + 1 < len(blocks) else '\n')
    return ''.join(blocks)


def check_picker_hint(text):
    doc = tomllib.loads(text)
    non_util = [e for e in doc.get('entry', []) if not is_utility(e)]
    if len(non_util) > PICKER_MAX_OS:
        print(f'NOTE: {len(non_util)} non-utility entries (> {PICKER_MAX_OS}): '
              'UniXNU.efi will display list mode instead of 4-card graphical picker.', file=sys.stderr)


def cmd_list(args):
    cfg = resolve_config(args)
    doc = tomllib.loads(cfg.read_text(encoding='utf-8'))
    boot = doc.get('boot', {})
    print(f'Config:  {cfg}')
    print(f'Default: {boot.get("default")}  Timeout: {boot.get("timeout")}s')
    for e in doc.get('entry', []):
        mark = '*' if e.get('id') == boot.get('default') else ' '
        kind = e.get('type', 'efi')
        extra = e.get('path') or e.get('action') or ''
        if e.get('args'):
            extra += f'  args={e["args"]!r}'
        if e.get('volume'):
            extra += f'  vol={e["volume"]}'
        print(f' {mark} [{e.get("id")}] {e.get("title")} ({kind}) -> {extra}')
    return 0


def cmd_add_efi(args):
    cfg = resolve_config(args)
    text = cfg.read_text(encoding='utf-8')
    entry = render_entry([
        ('id', args.id),
        ('title', args.title),
        ('type', 'efi'),
        ('volume', args.volume),
        ('path', require_abs_path(args.path, 'path')),
        ('args', args.args),
    ])
    updated = upsert_entry(text, args.id, entry)
    if args.ensure_timeout and (tomllib.loads(updated).get('boot') or {}).get('timeout', 0) == 0:
        updated = set_boot_key(updated, 'timeout', '5')
    write_atomic(cfg, updated)
    check_picker_hint(updated)
    print(f'Added/updated EFI entry {args.id!r} in {cfg}')
    return 0


def cmd_add_slot(args):
    if not (0 <= args.slot <= 3):
        fail('slot must be 0..3')
    cfg = resolve_config(args)
    efi_rel = require_abs_path(args.efi_path, 'efi_path')
    if args.esp and args.install_efi:
        dst = args.esp / efi_rel.lstrip('/\\')
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(args.slotboot, dst)
        print(f'Installed {args.slotboot} -> {dst}')
    text = cfg.read_text(encoding='utf-8')
    entry = render_entry([
        ('id', args.id),
        ('title', args.title),
        ('type', 'efi'),
        ('path', efi_rel),
        ('args', f'slot={args.slot}'),
    ])
    updated = upsert_entry(text, args.id, entry)
    if (tomllib.loads(updated).get('boot') or {}).get('timeout', 0) == 0:
        updated = set_boot_key(updated, 'timeout', '5')
    write_atomic(cfg, updated)
    check_picker_hint(updated)
    print(f'Added/updated Stage 0 slot={args.slot} entry {args.id!r} in {cfg}')
    return 0


def cmd_add_linux(args):
    cfg = resolve_config(args)
    text = cfg.read_text(encoding='utf-8')
    entry = render_entry([
        ('id', args.id),
        ('title', args.title),
        ('type', 'linux'),
        ('volume', args.volume),
        ('path', require_abs_path(args.path, 'path')),
        ('initrd', require_abs_path(args.initrd, 'initrd') if args.initrd else None),
        ('dtb', require_abs_path(args.dtb, 'dtb') if args.dtb else None),
        ('args_file', require_abs_path(args.args_file, 'args_file') if args.args_file else None),
        ('args', args.args),
    ])
    updated = upsert_entry(text, args.id, entry)
    if args.with_ext4_driver and 'Ext4Dxe.efi' not in updated:
        updated = updated.rstrip('\n') + '\n\n[[driver]]\npath = "/EFI/UniXNU/Ext4Dxe.efi"\nconnect = true\n'
    if (tomllib.loads(updated).get('boot') or {}).get('timeout', 0) == 0:
        updated = set_boot_key(updated, 'timeout', '5')
    write_atomic(cfg, updated)
    check_picker_hint(updated)
    print(f'Added/updated Linux entry {args.id!r} in {cfg}')
    return 0


def cmd_remove(args):
    cfg = resolve_config(args)
    updated = remove_entry(cfg.read_text(encoding='utf-8'), args.id)
    write_atomic(cfg, updated)
    print(f'Removed entry {args.id!r} from {cfg}')
    return 0


def cmd_set_default(args):
    cfg = resolve_config(args)
    text = cfg.read_text(encoding='utf-8')
    doc = tomllib.loads(text)
    ids = [e.get('id') for e in doc.get('entry', [])]
    if args.id not in ids:
        fail(f'entry {args.id!r} not found (available: {", ".join(str(i) for i in ids)})')
    updated = set_boot_key(text, 'default', toml_quote(args.id, 'default'))
    write_atomic(cfg, updated)
    print(f'Default set to {args.id!r} in {cfg}')
    return 0


def cmd_set_timeout(args):
    if args.seconds < -1:
        fail('timeout must be >= -1')
    cfg = resolve_config(args)
    updated = set_boot_key(cfg.read_text(encoding='utf-8'), 'timeout', str(args.seconds))
    write_atomic(cfg, updated)
    print(f'Timeout set to {args.seconds}s in {cfg}')
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--config', type=Path, help='path to unixnu.toml')
    p.add_argument('--esp', type=Path, help='mounted macos_esp root directory')
    sub = p.add_subparsers(dest='cmd', required=True)

    sub.add_parser('list', help='list menu entries')

    ae = sub.add_parser('add-efi', help='add/update an arbitrary .efi menu entry')
    ae.add_argument('--id', required=True)
    ae.add_argument('--title', required=True)
    ae.add_argument('--path', required=True)
    ae.add_argument('--args')
    ae.add_argument('--volume')
    ae.add_argument('--ensure-timeout', action='store_true', default=True)

    aslot = sub.add_parser('add-slot', help='add/update a Stage 0 extra boot.img slot entry via slotboot.efi')
    aslot.add_argument('--id', required=True)
    aslot.add_argument('--title', required=True)
    aslot.add_argument('--slot', type=int, required=True, help='extra slot index 0..3')
    aslot.add_argument('--efi-path', default='/EFI/MultiBoot/slotboot.efi')
    aslot.add_argument('--slotboot', type=Path, default=DEFAULT_SLOTBOOT)
    aslot.add_argument('--no-install-efi', dest='install_efi', action='store_false', default=True)

    al = sub.add_parser('add-linux', help='add/update a Linux kernel/initrd/dtb entry')
    al.add_argument('--id', required=True)
    al.add_argument('--title', required=True)
    al.add_argument('--path', required=True)
    al.add_argument('--initrd')
    al.add_argument('--dtb')
    al.add_argument('--args')
    al.add_argument('--args-file')
    al.add_argument('--volume')
    al.add_argument('--with-ext4-driver', action='store_true')

    rm = sub.add_parser('remove', help='remove a menu entry')
    rm.add_argument('--id', required=True)

    sd = sub.add_parser('set-default', help='set default boot entry')
    sd.add_argument('--id', required=True)

    st = sub.add_parser('set-timeout', help='set menu timeout in seconds (-1 wait forever, 0 instant)')
    st.add_argument('seconds', type=int)

    args = p.parse_args()
    try:
        return {
            'list': cmd_list,
            'add-efi': cmd_add_efi,
            'add-slot': cmd_add_slot,
            'add-linux': cmd_add_linux,
            'remove': cmd_remove,
            'set-default': cmd_set_default,
            'set-timeout': cmd_set_timeout,
        }[args.cmd](args)
    except ValueError as err:
        print(f'error: {err}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
