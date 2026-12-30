#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""USB CDC-NCM mini DHCPv4 server + Multi-Partition Web File Manager (FAT32/EXT4/NTFS)
+ Pure-RAM USB Block Export Command Helper page.

Pure Python standard library (runs inside the tablet's Linux RAM environment).
  - Quick Upload tab: drag-and-drop .img & .efi into macos_esp/EFI/MultiBoot/{slots,efi}
  - Multi-Partition Browser tab: browse, mkdir, download, delete, and stream-upload
    up to 64 GiB files (e.g. 8 GiB+ Windows 11 ISOs) to macos_esp and tail partitions
    (FAT32, EXT4, and userspace NTFS via erhai-ntfs with zero kernel module dependency).
  - USB Export Helper server: pure-RAM HTTP page on port 80 while NBD/iSCSI is active,
    offering 1-click copy buttons and Windows PowerShell iSCSI connect/disconnect scripts
    without EVER touching macos_esp or any disk partition.
"""
import html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import threading
import urllib.parse

SERVER_IP = '172.16.42.1'
CLIENT_IP = '172.16.42.2'
SUBNET_MASK = '255.255.255.0'
DHCP_MAGIC = b'\x63\x82\x53\x63'

ALLOWED_UPLOAD_DIRS = {
    'efi': 'EFI/MultiBoot/efi',
    'slots': 'EFI/MultiBoot/slots',
}

MAX_QUICK_UPLOAD_BYTES = 160 * (1 << 20)    # 160 MiB for boot.img / .efi
MAX_VOL_UPLOAD_BYTES = 64 * (1 << 30)       # 64 GiB for tail partitions (e.g. Win11 ISO)

PAGE_HTML = r'''<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Erhai MultiBoot Manager · 文件管理</title>
<style>
  :root { --bg:#0A0B0E; --card:#14161B; --well:#1B1E26; --bdr:#262A33; --fg:#F2F4F8; --muted:#8E94A0; --blue:#9CBEFF; --bluebg:#1B283D; --amber:#F5B971; --ok:#6EE7B7; --err:#F87171; }
  * { box-sizing:border-box; }
  body { margin:0; padding:22px; background:var(--bg); color:var(--fg); font-family:system-ui,-apple-system,sans-serif; max-width:1020px; margin:0 auto; }
  h1 { font-size:22px; margin:0 0 6px; font-weight:600; }
  .sub { color:var(--muted); font-size:13px; margin-bottom:18px; }
  .tabs { display:flex; gap:10px; margin-bottom:18px; flex-wrap:wrap; }
  .tab { background:var(--card); color:var(--fg); border:1px solid var(--bdr); border-radius:10px; padding:10px 18px; font-size:14px; font-weight:600; cursor:pointer; }
  .tab.active { background:var(--bluebg); color:var(--blue); border-color:var(--blue); }
  .pane { display:none; }
  .pane.active { display:block; }
  .grid { display:grid; grid-template-columns:1fr 1fr; gap:16px; margin-bottom:18px; }
  @media (max-width:720px) { .grid { grid-template-columns:1fr; } }
  .card { background:var(--card); border:1px solid var(--bdr); border-radius:14px; padding:18px; margin-bottom:16px; }
  .card h2 { font-size:16px; margin:0 0 8px; }
  .hint { color:var(--muted); font-size:13px; margin:0 0 12px; line-height:1.5; }
  .drop { border:2px dashed var(--bdr); border-radius:10px; padding:20px; text-align:center; background:var(--well); cursor:pointer; transition:.15s; }
  .drop:hover, .drop.drag { border-color:var(--amber); }
  .btn { display:inline-block; background:#E8ECF4; color:#0A0B0E; border:none; border-radius:8px; padding:8px 14px; font-weight:600; cursor:pointer; font-size:13px; text-decoration:none; }
  .btn-ghost { background:var(--well); color:var(--fg); border:1px solid var(--bdr); }
  .btn-del { background:transparent; color:var(--err); border:1px solid var(--bdr); padding:4px 10px; font-size:12px; }
  .btn-dl { background:transparent; color:var(--fg); border:1px solid var(--bdr); padding:4px 10px; font-size:12px; margin-right:6px; }
  .bar { height:7px; background:var(--bdr); border-radius:4px; overflow:hidden; margin-top:10px; display:none; }
  .bar > div { height:100%; background:var(--amber); width:0%; transition:width .1s; }
  .status { font-size:13px; margin-top:8px; min-height:18px; }
  table { width:100%; border-collapse:collapse; font-size:14px; }
  th, td { text-align:left; padding:10px 8px; border-bottom:1px solid var(--bdr); }
  th { color:var(--muted); font-weight:500; font-size:12px; }
  .mono { font-family:ui-monospace,monospace; font-size:13px; word-break:break-all; }
  .tag { display:inline-block; padding:2px 8px; border-radius:6px; font-size:12px; background:var(--well); color:var(--amber); }
  .tag-ok { color:var(--ok); }
  .tag-blue { color:var(--blue); }
  .volbar { display:flex; gap:8px; flex-wrap:wrap; margin-bottom:14px; }
  .volpill { background:var(--well); color:var(--fg); border:1px solid var(--bdr); border-radius:10px; padding:8px 14px; cursor:pointer; font-size:13px; }
  .volpill.active { background:var(--bluebg); border-color:var(--blue); color:var(--blue); }
  .toolbar { display:flex; justify-content:space-between; align-items:center; gap:10px; flex-wrap:wrap; margin-bottom:12px; }
  .crumb { font-family:ui-monospace,monospace; font-size:13px; color:var(--blue); }
  .crumb a { color:var(--blue); text-decoration:none; }
  .dirlink { color:var(--blue); cursor:pointer; font-weight:600; text-decoration:none; }
</style>
</head>
<body>
  <h1>Erhai MultiBoot Manager · 文件管理</h1>
  <div class="sub">支持 USB 3.0 与 Wi-Fi 无线传文件 · 原生支持 macos_esp 及 FAT32 / EXT4 / NTFS（8GB+ 大镜像直写）</div>

  <div class="tabs">
    <button class="tab active" id="tab-quick" onclick="switchTab('quick')">快速上传（boot.img / .efi）</button>
    <button class="tab" id="tab-vols" onclick="switchTab('vols')">多分区文件管理（FAT32 / EXT4 / NTFS）</button>
  </div>

  <div class="pane active" id="pane-quick">
    <div class="grid">
      <div class="card">
        <h2>上传 boot.img 镜像（槽位仓库）</h2>
        <p class="hint">适用于 Windows WoA UEFI（如 erhai-uefi-*.img）或任意 ARM64 boot.img，存入 <span class="mono">/EFI/MultiBoot/slots/</span></p>
        <div class="drop" id="drop-slots" onclick="document.getElementById('file-slots').click()">
          点击或拖拽 .img 文件到这里
          <input id="file-slots" type="file" accept=".img,.bin" style="display:none" onchange="uploadQuick('slots', this.files[0])">
        </div>
        <div class="bar" id="bar-slots"><div></div></div>
        <div class="status" id="st-slots"></div>
      </div>

      <div class="card">
        <h2>上传 .efi 应用</h2>
        <p class="hint">适用于 UEFI Shell、GRUB、其他 EFI 工具或引导器，存入 <span class="mono">/EFI/MultiBoot/efi/</span></p>
        <div class="drop" id="drop-efi" onclick="document.getElementById('file-efi').click()">
          点击或拖拽 .efi 文件到这里
          <input id="file-efi" type="file" accept=".efi" style="display:none" onchange="uploadQuick('efi', this.files[0])">
        </div>
        <div class="bar" id="bar-efi"><div></div></div>
        <div class="status" id="st-efi"></div>
      </div>
    </div>

    <div class="card">
      <h2>macos_esp 已上传启动文件</h2>
      <table>
        <thead><tr><th>类别</th><th>文件名</th><th>大小</th><th>操作</th></tr></thead>
        <tbody>__ROWS__</tbody>
      </table>
    </div>
  </div>

  <div class="pane" id="pane-vols">
    <div class="card">
      <h2>选择分区（Android / macOS 核心区已安全隔离）</h2>
      <div class="volbar" id="volbar">正在加载分区列表…</div>
      <div id="vol-note" class="hint"></div>

      <div class="toolbar">
        <div class="crumb" id="crumb">/</div>
        <div style="display:flex;gap:8px;">
          <button class="btn btn-ghost" onclick="volUp()">上级目录</button>
          <button class="btn btn-ghost" onclick="volMkdir()">新建文件夹</button>
          <button class="btn btn-ghost" onclick="loadDir()">刷新</button>
        </div>
      </div>

      <div class="drop" id="drop-vol" onclick="document.getElementById('file-vol').click()" style="margin-bottom:14px;">
        点击或拖拽任意大文件上传到当前目录（NTFS / EXT4 支持 8GB+ Windows 镜像流式直写）
        <input id="file-vol" type="file" style="display:none" onchange="uploadVol(this.files[0])">
      </div>
      <div class="bar" id="bar-vol"><div></div></div>
      <div class="status" id="st-vol"></div>

      <table>
        <thead><tr><th>类型</th><th>名称</th><th>大小</th><th>操作</th></tr></thead>
        <tbody id="vol-rows"><tr><td colspan="4" style="color:var(--muted);text-align:center">请选择上方分区</td></tr></tbody>
      </table>
    </div>
  </div>

<script>
let VOLS = [];
let curVol = null;
let curPath = '/';

function switchTab(t) {
  document.getElementById('tab-quick').classList.toggle('active', t === 'quick');
  document.getElementById('tab-vols').classList.toggle('active', t === 'vols');
  document.getElementById('pane-quick').classList.toggle('active', t === 'quick');
  document.getElementById('pane-vols').classList.toggle('active', t === 'vols');
  if (t === 'vols' && VOLS.length === 0) loadVolumes();
}

function bindDrop(id, fn) {
  const el = document.getElementById(id);
  el.addEventListener('dragover', e => { e.preventDefault(); el.classList.add('drag'); });
  el.addEventListener('dragleave', () => el.classList.remove('drag'));
  el.addEventListener('drop', e => {
    e.preventDefault(); el.classList.remove('drag');
    if (e.dataTransfer.files.length) fn(e.dataTransfer.files[0]);
  });
}
bindDrop('drop-slots', f => uploadQuick('slots', f));
bindDrop('drop-efi', f => uploadQuick('efi', f));
bindDrop('drop-vol', f => uploadVol(f));

function uploadQuick(kind, file) {
  if (!file) return;
  const bar = document.getElementById('bar-' + kind);
  const fill = bar.firstElementChild;
  const st = document.getElementById('st-' + kind);
  bar.style.display = 'block'; fill.style.width = '0%';
  st.style.color = 'var(--amber)'; st.textContent = '正在上传 ' + file.name + ' ...';
  const xhr = new XMLHttpRequest();
  xhr.open('PUT', '/upload/' + kind + '/' + encodeURIComponent(file.name));
  xhr.upload.onprogress = e => {
    if (e.lengthComputable) {
      const pct = Math.round(e.loaded * 100 / e.total);
      fill.style.width = pct + '%';
      st.textContent = '正在上传 ' + file.name + ' (' + pct + '%)';
    }
  };
  xhr.onload = () => {
    if (xhr.status === 200) {
      fill.style.width = '100%';
      st.style.color = 'var(--ok)'; st.textContent = '上传并同步成功：' + file.name;
      setTimeout(() => location.reload(), 500);
    } else {
      st.style.color = 'var(--err)'; st.textContent = '失败：' + xhr.responseText;
    }
  };
  xhr.onerror = () => { st.style.color = 'var(--err)'; st.textContent = '网络连接中断'; };
  xhr.send(file);
}

function delFile(kind, name) {
  if (!confirm('确认删除 ' + name + ' ?')) return;
  fetch('/delete/' + kind + '/' + encodeURIComponent(name), { method: 'POST' })
    .then(r => { if (r.ok) location.reload(); else r.text().then(alert); });
}

function escHtml(s) {
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

function loadVolumes() {
  fetch('/api/volumes').then(r => r.json()).then(list => {
    VOLS = list;
    const bar = document.getElementById('volbar');
    bar.innerHTML = '';
    list.forEach((v, idx) => {
      const b = document.createElement('button');
      b.className = 'volpill' + ((curVol ? curVol.id === v.id : idx === 0) ? ' active' : '');
      b.textContent = v.label + ' (' + v.fs + (v.size_str ? ' · ' + v.size_str : '') + ')';
      b.onclick = () => selectVol(v);
      bar.appendChild(b);
    });
    if (!curVol && list.length) selectVol(list[0]);
  });
}

function selectVol(v) {
  curVol = v;
  curPath = '/';
  document.querySelectorAll('.volpill').forEach((el, i) => {
    el.classList.toggle('active', VOLS[i] && VOLS[i].id === v.id);
  });
  document.getElementById('vol-note').textContent = v.note || '';
  loadDir();
}

function joinPath(base, name) {
  return (base === '/' ? '' : base) + '/' + name;
}

function volUp() {
  if (curPath === '/') return;
  const parts = curPath.split('/').filter(Boolean);
  parts.pop();
  curPath = '/' + parts.join('/');
  loadDir();
}

function loadDir() {
  if (!curVol) return;
  document.getElementById('crumb').textContent = curVol.label + ':' + curPath;
  const tbody = document.getElementById('vol-rows');
  tbody.innerHTML = '<tr><td colspan="4" style="color:var(--muted);text-align:center">正在读取…</td></tr>';
  fetch('/api/vol/' + encodeURIComponent(curVol.id) + '/ls?path=' + encodeURIComponent(curPath))
    .then(async r => {
      if (!r.ok) throw new Error(await r.text());
      return r.json();
    })
    .then(items => {
      if (!items.length) {
        tbody.innerHTML = '<tr><td colspan="4" style="color:var(--muted);text-align:center">空目录</td></tr>';
        return;
      }
      tbody.innerHTML = items.map(it => {
        const full = joinPath(curPath, it.name);
        const fullAttr = escHtml(full);
        const nameCell = it.is_dir
          ? `<a class="dirlink" data-path="${fullAttr}" onclick="curPath=this.dataset.path;loadDir();return false;" href="#">📁 ${escHtml(it.name)}/</a>`
          : `<span class="mono">${escHtml(it.name)}</span>`;
        const tag = it.is_dir ? '<span class="tag tag-blue">目录</span>' : '<span class="tag">文件</span>';
        const dl = it.is_dir ? '' : `<a class="btn btn-dl" href="/api/vol/${encodeURIComponent(curVol.id)}/get?path=${encodeURIComponent(full)}">下载</a>`;
        const rm = it.protected ? '' : `<button class="btn btn-del" data-path="${fullAttr}" onclick="volRm(this.dataset.path)">删除</button>`;
        return `<tr><td>${tag}</td><td>${nameCell}</td><td>${escHtml(it.size_str || '')}</td><td>${dl}${rm}</td></tr>`;
      }).join('');
    })
    .catch(err => {
      tbody.innerHTML = `<tr><td colspan="4" style="color:var(--err);text-align:center">${escHtml(err.message)}</td></tr>`;
    });
}

function uploadVol(file) {
  if (!curVol || !file) return;
  const target = joinPath(curPath, file.name);
  const bar = document.getElementById('bar-vol');
  const fill = bar.firstElementChild;
  const st = document.getElementById('st-vol');
  bar.style.display = 'block'; fill.style.width = '0%';
  const t0 = Date.now();
  st.style.color = 'var(--amber)'; st.textContent = '正在流式写入 ' + target + ' ...';
  const xhr = new XMLHttpRequest();
  xhr.open('PUT', '/api/vol/' + encodeURIComponent(curVol.id) + '/put?path=' + encodeURIComponent(target));
  xhr.upload.onprogress = e => {
    if (e.lengthComputable) {
      const pct = (e.loaded * 100 / e.total).toFixed(1);
      const sec = Math.max(0.1, (Date.now() - t0) / 1000);
      const mbps = (e.loaded / 1048576 / sec).toFixed(1);
      fill.style.width = pct + '%';
      st.textContent = `正在写入 ${file.name} (${pct}% · ${mbps} MiB/s)`;
    }
  };
  xhr.onload = () => {
    if (xhr.status === 200) {
      fill.style.width = '100%';
      st.style.color = 'var(--ok)'; st.textContent = '写入并同步完成：' + target;
      loadDir();
    } else {
      st.style.color = 'var(--err)'; st.textContent = '写入失败：' + xhr.responseText;
    }
  };
  xhr.onerror = () => { st.style.color = 'var(--err)'; st.textContent = '网络连接中断'; };
  xhr.send(file);
}

function volMkdir() {
  if (!curVol) return;
  const name = prompt('输入新文件夹名称：');
  if (!name || !name.trim()) return;
  const target = joinPath(curPath, name.trim());
  fetch('/api/vol/' + encodeURIComponent(curVol.id) + '/mkdir?path=' + encodeURIComponent(target), { method: 'POST' })
    .then(async r => { if (r.ok) loadDir(); else alert(await r.text()); });
}

function volRm(full) {
  if (!curVol || !confirm('确认永久删除 ' + full + ' ？')) return;
  fetch('/api/vol/' + encodeURIComponent(curVol.id) + '/rm?path=' + encodeURIComponent(full), { method: 'POST' })
    .then(async r => { if (r.ok) loadDir(); else alert(await r.text()); });
}
</script>
</body>
</html>
'''

HELPER_HTML = r'''<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Erhai MultiBoot · USB 虚拟磁盘连接助手</title>
<style>
  :root { --bg:#0A0B0E; --card:#14161B; --well:#1B1E26; --bdr:#262A33; --fg:#F2F4F8; --muted:#8E94A0; --blue:#9CBEFF; --amber:#F5B971; --ok:#6EE7B7; --err:#F87171; }
  * { box-sizing:border-box; }
  body { margin:0; padding:24px; background:var(--bg); color:var(--fg); font-family:system-ui,-apple-system,sans-serif; max-width:940px; margin:0 auto; }
  h1 { font-size:22px; margin:0 0 6px; }
  .sub { color:var(--muted); font-size:13px; margin-bottom:18px; }
  .warn { background:#2B2112; border:1px solid var(--amber); color:var(--amber); border-radius:12px; padding:14px 16px; font-size:13px; margin-bottom:18px; line-height:1.5; }
  .card { background:var(--card); border:1px solid var(--bdr); border-radius:14px; padding:18px; margin-bottom:16px; }
  .card h2 { font-size:16px; margin:0 0 10px; }
  pre { background:var(--well); border:1px solid var(--bdr); border-radius:10px; padding:14px; overflow-x:auto; font-size:13px; line-height:1.6; margin:8px 0 12px; color:var(--fg); }
  .row { display:flex; gap:10px; flex-wrap:wrap; align-items:center; }
  .btn { background:#E8ECF4; color:#0A0B0E; border:none; border-radius:8px; padding:9px 15px; font-weight:600; cursor:pointer; font-size:13px; text-decoration:none; }
  .btn-ghost { background:var(--well); color:var(--fg); border:1px solid var(--bdr); }
  .pill { display:inline-block; padding:4px 10px; border-radius:8px; font-size:13px; background:var(--well); border:1px solid var(--bdr); margin-right:8px; margin-bottom:6px; }
  .ok { color:var(--ok); border-color:var(--ok); }
  .busy { color:var(--err); border-color:var(--err); }
  .toast { color:var(--ok); font-size:13px; margin-left:8px; }
</style>
</head>
<body>
  <h1>USB 虚拟磁盘直通挂载 · 一键复制助手</h1>
  <div class="sub">纯内存静态助手页（绝不触碰平板任何磁盘分区）</div>
  <div class="warn">风险自担提示：以下分区正以原始块设备暴露给电脑。操作完毕后，请务必先在电脑端安全卸载并断开连接，再到平板上点击绿色按钮结束挂载！</div>

  <div class="card">
    <h2>实时挂载状态</h2>
    <div id="live-status" class="row">正在读取状态…</div>
    <div id="part-list" style="margin-top:10px;"></div>
  </div>

  <div class="card">
    <h2 style="color:var(--blue)">Linux / Ubuntu（NBD · 自动识别子分区）</h2>
    <pre id="cmd-nbd-conn">sudo modprobe nbd max_part=16 &amp;&amp; sudo qemu-nbd -f raw -c /dev/nbd0 __NBD_URL__ &amp;&amp; sleep 1 &amp;&amp; lsblk -f /dev/nbd0</pre>
    <div class="row">
      <button class="btn" onclick="copyEl('cmd-nbd-conn','t1')">一键复制连接命令</button>
      <span class="toast" id="t1"></span>
    </div>
    <pre id="cmd-nbd-disc">sudo umount /dev/nbd0p* 2&gt;/dev/null ; sudo qemu-nbd -d /dev/nbd0</pre>
    <div class="row">
      <button class="btn btn-ghost" onclick="copyEl('cmd-nbd-disc','t2')">一键复制安全断开命令</button>
      <span class="toast" id="t2"></span>
    </div>
  </div>

  <div class="card">
    <h2 style="color:var(--ok)">Windows 10 / 11（系统自带 iSCSI · 免驱）</h2>
    <pre id="cmd-win">目标 IP：__PORTAL_IP__
目标 IQN：__IQN__
手动步骤：Win+R 输入 iscsicpl → 目标填入 __PORTAL_IP__ → 点「快速连接」→ 打开磁盘管理</pre>
    <div class="row">
      <button class="btn" onclick="copyText('__PORTAL_IP__','t3')">复制目标 IP</button>
      <a class="btn btn-ghost" href="/script/connect-iscsi.ps1">下载一键连接脚本 (.ps1)</a>
      <a class="btn btn-ghost" href="/script/disconnect-iscsi.ps1">下载一键断开脚本 (.ps1)</a>
      <span class="toast" id="t3"></span>
    </div>
  </div>

<script>
function copyText(txt, tid) {
  const done = () => {
    const el = document.getElementById(tid);
    el.textContent = '✓ 已复制';
    setTimeout(() => el.textContent = '', 1800);
  };
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(txt).then(done).catch(() => fallbackCopy(txt, done));
  } else {
    fallbackCopy(txt, done);
  }
}
function fallbackCopy(txt, cb) {
  const ta = document.createElement('textarea');
  ta.value = txt; document.body.appendChild(ta); ta.select();
  try { document.execCommand('copy'); } catch (_) {}
  ta.remove(); cb();
}
function copyEl(id, tid) { copyText(document.getElementById(id).textContent, tid); }

function refresh() {
  fetch('/api/status').then(r => r.json()).then(st => {
    const cls = st.active_clients > 0 ? 'busy' : 'ok';
    const rmib = (st.bytes_read / 1048576).toFixed(1);
    const wmib = (st.bytes_written / 1048576).toFixed(1);
    document.getElementById('live-status').innerHTML =
      `<span class="pill ${cls}">活跃连接：${st.active_clients}（NBD: ${st.nbd_clients} · iSCSI: ${st.iscsi_clients}）</span>` +
      `<span class="pill">读取：${rmib} MiB · 写入：${wmib} MiB</span>`;
    document.getElementById('part-list').innerHTML = (st.partitions || []).map(p =>
      `<span class="pill">#${p.number} ${p.name} (${(p.size_bytes / 1073741824).toFixed(2)} GiB)</span>`
    ).join('');
  }).catch(() => {});
}
refresh();
setInterval(refresh, 2000);
</script>
</body>
</html>
'''


def sanitize_filename(name):
    raw = urllib.parse.unquote(name).strip()
    if not raw or raw in ('.', '..') or '..' in raw or any(c in raw for c in '/\\:*?"<>|\x00'):
        return None
    if len(raw) > 120:
        return None
    return raw


def sanitize_rel_path(path):
    raw = urllib.parse.unquote(path or '/').replace('\\', '/').strip()
    if not raw:
        return '/'
    parts = []
    for seg in raw.split('/'):
        if not seg or seg == '.':
            continue
        if seg == '..' or '\x00' in seg:
            return None
        parts.append(seg)
    return '/' + '/'.join(parts)


def fmt_size(n):
    if n >= (1 << 30):
        return f'{n / (1 << 30):.2f} GiB'
    if n >= (1 << 20):
        return f'{n / (1 << 20):.2f} MiB'
    if n >= 1024:
        return f'{n / 1024:.1f} KiB'
    return f'{n} B'


class MiniDhcpServer:
    """Tiny single-client DHCPv4 server on usb0 handing out 172.16.42.2 to the connected host PC."""

    def __init__(self, iface='usb0', server_ip=SERVER_IP, client_ip=CLIENT_IP):
        self.iface = iface
        self.server_ip = socket.inet_aton(server_ip)
        self.client_ip = socket.inet_aton(client_ip)
        self.mask = socket.inet_aton(SUBNET_MASK)
        self._stop = threading.Event()
        self._sock = None
        self._thread = None

    def start(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, self.iface.encode() + b'\0')
        except OSError:
            pass
        sock.settimeout(0.5)
        sock.bind(('0.0.0.0', 67))
        self._sock = sock
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1.5)
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    def _serve(self):
        while not self._stop.is_set():
            try:
                pkt, _ = self._sock.recvfrom(1500)
            except socket.timeout:
                continue
            except OSError:
                break
            reply = self._handle(pkt)
            if reply:
                try:
                    self._sock.sendto(reply, ('255.255.255.255', 68))
                except OSError:
                    pass

    def _handle(self, pkt):
        if len(pkt) < 240 or pkt[0] != 1 or pkt[236:240] != DHCP_MAGIC:
            return None
        msg_type = None
        i = 240
        while i < len(pkt):
            opt = pkt[i]
            if opt == 255:
                break
            if opt == 0:
                i += 1
                continue
            if i + 1 >= len(pkt):
                break
            ln = pkt[i + 1]
            if opt == 53 and ln == 1 and i + 2 < len(pkt):
                msg_type = pkt[i + 2]
            i += 2 + ln
        if msg_type == 1:      # DISCOVER -> OFFER
            reply_type = 2
        elif msg_type == 3:    # REQUEST -> ACK
            reply_type = 5
        else:
            return None

        out = bytearray(240)
        out[0] = 2             # BOOTREPLY
        out[1] = pkt[1]        # htype
        out[2] = pkt[2]        # hlen
        out[4:8] = pkt[4:8]    # xid
        out[10:12] = pkt[10:12]
        out[16:20] = self.client_ip   # yiaddr
        out[20:24] = self.server_ip   # siaddr
        out[28:44] = pkt[28:44]       # chaddr
        out[236:240] = DHCP_MAGIC
        opts = bytearray()
        opts += bytes([53, 1, reply_type])
        opts += bytes([54, 4]) + self.server_ip
        opts += bytes([51, 4]) + struct.pack('!I', 3600)
        opts += bytes([1, 4]) + self.mask
        # Intentionally omit Option 3 (Router / Default Gateway) and Option 6 (DNS)
        # so connected PCs only add a link-local 172.16.42.0/24 route and never hijack internet/Clash routing.
        opts += bytes([255])
        return bytes(out + opts)


class UsbExportHelperWebServer:
    """Pure-RAM HTTP helper server running alongside USB Block Export (zero disk touches)."""

    def __init__(self, get_status, port=80, bind_host='0.0.0.0'):
        self.get_status = get_status
        self.port = port
        self.bind_host = bind_host
        self.server = None
        self.thread = None

    def start(self):
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def _send(self, code, body, ctype='text/plain; charset=utf-8', extra_headers=None):
                data = body.encode('utf-8') if isinstance(body, str) else body
                self.send_response(code)
                self.send_header('Content-Type', ctype)
                self.send_header('Content-Length', str(len(data)))
                if extra_headers:
                    for k, v in extra_headers.items():
                        self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                st = owner.get_status()
                host_hdr = (self.headers.get('Host') or '').split(':')[0]
                portal_ip = host_hdr if host_hdr and host_hdr not in ('0.0.0.0',) else st.get('portal_ip', SERVER_IP)
                nbd_port = st.get('nbd_port', 10809)
                nbd_url = f'nbd://{portal_ip}:{nbd_port}/erhai'
                iqn = st.get('iscsi_iqn', 'iqn.2026-12.io.erhai:multiboot')

                if self.path == '/' or self.path.startswith('/?'):
                    body = (
                        HELPER_HTML
                        .replace('__NBD_URL__', html.escape(nbd_url))
                        .replace('__PORTAL_IP__', html.escape(portal_ip))
                        .replace('__IQN__', html.escape(iqn))
                    )
                    return self._send(200, body, 'text/html; charset=utf-8')

                if self.path == '/api/status':
                    return self._send(200, json.dumps(st, ensure_ascii=False), 'application/json; charset=utf-8')

                if self.path == '/script/connect-iscsi.ps1':
                    ps = (
                        '# Run as Administrator in Windows PowerShell\r\n'
                        '$ErrorActionPreference = "Stop"\r\n'
                        'Set-Service -Name MSiSCSI -StartupType Manual -ErrorAction SilentlyContinue\r\n'
                        'Start-Service -Name MSiSCSI\r\n'
                        f'$portal = Get-IscsiTargetPortal -TargetPortalAddress {portal_ip} -ErrorAction SilentlyContinue\r\n'
                        f'if (-not $portal) {{ New-IscsiTargetPortal -TargetPortalAddress {portal_ip} | Out-Null }}\r\n'
                        f'else {{ Update-IscsiTargetPortal -TargetPortalAddress {portal_ip} | Out-Null }}\r\n'
                        'Get-IscsiTarget | Format-Table NodeAddress, IsConnected -AutoSize\r\n'
                        f'Connect-IscsiTarget -NodeAddress "{iqn}" -TargetPortalAddress {portal_ip} | Out-Null\r\n'
                        'Write-Host "Connected! Open Disk Management (diskmgmt.msc) to inspect partitions." -ForegroundColor Green\r\n'
                    )
                    return self._send(200, ps, 'text/plain; charset=utf-8', {
                        'Content-Disposition': 'attachment; filename="connect-erhai-iscsi.ps1"',
                    })

                if self.path == '/script/disconnect-iscsi.ps1':
                    ps = (
                        '# Run as Administrator in Windows PowerShell\r\n'
                        f'Disconnect-IscsiTarget -NodeAddress "{iqn}" -Confirm:$false -ErrorAction SilentlyContinue\r\n'
                        f'Remove-IscsiTargetPortal -TargetPortalAddress {portal_ip} -Confirm:$false -ErrorAction SilentlyContinue\r\n'
                        'Write-Host "Disconnected! You may now stop USB Export on the tablet."\r\n'
                    )
                    return self._send(200, ps, 'text/plain; charset=utf-8', {
                        'Content-Disposition': 'attachment; filename="disconnect-erhai-iscsi.ps1"',
                    })

                self._send(404, 'Not found')

        ThreadingHTTPServer.allow_reuse_address = True
        self.server = ThreadingHTTPServer((self.bind_host, self.port), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
        if self.thread:
            self.thread.join(timeout=2)
            self.thread = None


class EspWebServer:
    """Thread-safe HTTP Multi-Partition File Manager (macos_esp + FAT32/EXT4/NTFS tail volumes)."""

    def __init__(self, esp_root, port=80, on_change=None, bind_host='0.0.0.0', volumes=None):
        self.esp_root = Path(esp_root)
        self.port = port
        self.on_change = on_change
        self.bind_host = bind_host
        self.server = None
        self.thread = None
        self.uploads = 0
        self.last_file = ''
        self._ntfs_locks = {}
        self.volumes = []
        if volumes is not None:
            self.volumes = list(volumes)
        else:
            self.volumes = [{
                'id': 'esp',
                'label': 'macos_esp',
                'fs': 'FAT32',
                'size_str': '',
                'kind': 'dir',
                'root': str(self.esp_root),
                'protect_efi_core': True,
                'note': 'EFI 启动分区（/EFI/DARWIN 与 /EFI/UniXNU 受保护不可误删）',
            }]
        self._vol_map = {v['id']: v for v in self.volumes}
        for v in self.volumes:
            if v.get('kind') == 'ntfs':
                self._ntfs_locks[v['id']] = threading.Lock()

    def _resolve_dir_target(self, vol, rel):
        root = Path(vol['root']).resolve()
        sub = rel.lstrip('/')
        target = (root / sub).resolve() if sub else root
        if target != root and not str(target).startswith(str(root) + os.sep):
            raise ValueError('非法路径')
        return root, target

    def _is_protected_path(self, vol, rel):
        if not vol.get('protect_efi_core'):
            return False
        low = rel.lower()
        return (
            low == '/efi/darwin' or low.startswith('/efi/darwin/')
            or low == '/efi/unixnu' or low.startswith('/efi/unixnu/')
        )

    def start(self):
        for rel in ALLOWED_UPLOAD_DIRS.values():
            (self.esp_root / rel).mkdir(parents=True, exist_ok=True)
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def _send(self, code, body, ctype='text/plain; charset=utf-8'):
                data = body.encode('utf-8') if isinstance(body, str) else body
                self.send_response(code)
                self.send_header('Content-Type', ctype)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _parse_vol_api(self):
                parsed = urllib.parse.urlsplit(self.path)
                segs = [s for s in parsed.path.split('/') if s]
                # /api/vol/<vid>/<op>
                if len(segs) != 4 or segs[0] != 'api' or segs[1] != 'vol':
                    return None, None, None
                vid = urllib.parse.unquote(segs[2])
                op = segs[3]
                qs = urllib.parse.parse_qs(parsed.query)
                rel = sanitize_rel_path((qs.get('path') or ['/'])[0])
                vol = owner._vol_map.get(vid)
                return vol, op, rel

            def do_GET(self):
                parsed = urllib.parse.urlsplit(self.path)
                if parsed.path == '/':
                    rows = []
                    for kind, rel in ALLOWED_UPLOAD_DIRS.items():
                        folder = owner.esp_root / rel
                        if not folder.is_dir():
                            continue
                        for p in sorted(folder.iterdir()):
                            if not p.is_file() or p.name.endswith('.NEW'):
                                continue
                            esc = html.escape(p.name)
                            q = urllib.parse.quote(p.name)
                            tag = 'boot.img' if kind == 'slots' else '.efi'
                            rows.append(
                                f'<tr><td><span class="tag">{tag}</span></td>'
                                f'<td class="mono">{esc}</td>'
                                f'<td>{fmt_size(p.stat().st_size)}</td>'
                                f'<td><a class="btn btn-dl" href="/download/{kind}/{q}">下载</a>'
                                f'<button class="btn btn-del" onclick="delFile(\'{kind}\',\'{esc}\')">删除</button></td></tr>'
                            )
                    if not rows:
                        rows.append('<tr><td colspan="4" style="color:var(--muted);text-align:center">暂无文件，请在上方拖拽上传</td></tr>')
                    return self._send(200, PAGE_HTML.replace('__ROWS__', ''.join(rows)), 'text/html; charset=utf-8')

                if parsed.path == '/api/volumes':
                    out = [
                        {
                            'id': v['id'], 'label': v['label'], 'fs': v['fs'],
                            'size_str': v.get('size_str', ''), 'kind': v['kind'],
                            'note': v.get('note', ''),
                        }
                        for v in owner.volumes
                    ]
                    return self._send(200, json.dumps(out, ensure_ascii=False), 'application/json; charset=utf-8')

                if parsed.path.startswith('/api/vol/'):
                    vol, op, rel = self._parse_vol_api()
                    if not vol or rel is None:
                        return self._send(400, 'Invalid volume or path')
                    if op == 'ls':
                        return self._handle_vol_ls(vol, rel)
                    if op == 'get':
                        return self._handle_vol_get(vol, rel)
                    return self._send(404, 'Not found')

                if parsed.path.startswith('/download/'):
                    parts = parsed.path.split('/', 3)
                    if len(parts) == 4 and parts[2] in ALLOWED_UPLOAD_DIRS:
                        name = sanitize_filename(parts[3])
                        if name:
                            target = owner.esp_root / ALLOWED_UPLOAD_DIRS[parts[2]] / name
                            if target.is_file():
                                self.send_response(200)
                                self.send_header('Content-Type', 'application/octet-stream')
                                self.send_header('Content-Disposition', f'attachment; filename="{name}"')
                                self.send_header('Content-Length', str(target.stat().st_size))
                                self.end_headers()
                                with target.open('rb') as f:
                                    while buf := f.read(1 << 20):
                                        self.wfile.write(buf)
                                return
                self._send(404, 'Not found')

            def _handle_vol_ls(self, vol, rel):
                try:
                    if vol['kind'] == 'dir':
                        _, target = owner._resolve_dir_target(vol, rel)
                        if not target.is_dir():
                            return self._send(404, 'Directory not found')
                        entries = []
                        for p in sorted(target.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
                            if p.name.endswith('.NEW'):
                                continue
                            child_rel = ('' if rel == '/' else rel) + '/' + p.name
                            is_d = p.is_dir()
                            sz = 0 if is_d else p.stat().st_size
                            entries.append({
                                'name': p.name, 'is_dir': is_d, 'size': sz,
                                'size_str': '' if is_d else fmt_size(sz),
                                'protected': owner._is_protected_path(vol, child_rel),
                            })
                        return self._send(200, json.dumps(entries, ensure_ascii=False), 'application/json; charset=utf-8')
                    elif vol['kind'] == 'ntfs':
                        with owner._ntfs_locks[vol['id']]:
                            r = subprocess.run([vol['ntfs_bin'], 'ls', vol['dev'], rel], capture_output=True, text=True)
                        if r.returncode != 0:
                            return self._send(500, (r.stderr or 'NTFS ls failed').strip())
                        raw = json.loads(r.stdout or '[]')
                        raw.sort(key=lambda x: (not x['is_dir'], x['name'].lower()))
                        for it in raw:
                            it['size_str'] = '' if it['is_dir'] else fmt_size(it['size'])
                            it['protected'] = False
                        return self._send(200, json.dumps(raw, ensure_ascii=False), 'application/json; charset=utf-8')
                except Exception as exc:
                    return self._send(500, str(exc))
                return self._send(400, 'Unsupported volume')

            def _handle_vol_get(self, vol, rel):
                name = Path(rel).name or 'download.bin'
                try:
                    if vol['kind'] == 'dir':
                        _, target = owner._resolve_dir_target(vol, rel)
                        if not target.is_file():
                            return self._send(404, 'File not found')
                        self.send_response(200)
                        self.send_header('Content-Type', 'application/octet-stream')
                        self.send_header('Content-Disposition', f'attachment; filename="{name}"')
                        self.send_header('Content-Length', str(target.stat().st_size))
                        self.end_headers()
                        with target.open('rb') as f:
                            while buf := f.read(2 << 20):
                                self.wfile.write(buf)
                        return
                    elif vol['kind'] == 'ntfs':
                        with owner._ntfs_locks[vol['id']]:
                            st_r = subprocess.run([vol['ntfs_bin'], 'stat', vol['dev'], rel], capture_output=True, text=True)
                            if st_r.returncode != 0:
                                return self._send(404, 'File not found')
                            info = json.loads(st_r.stdout)
                            if info.get('is_dir'):
                                return self._send(400, 'Cannot download directory')
                            self.send_response(200)
                            self.send_header('Content-Type', 'application/octet-stream')
                            self.send_header('Content-Disposition', f'attachment; filename="{name}"')
                            self.send_header('Content-Length', str(info['size']))
                            self.end_headers()
                            proc = subprocess.Popen([vol['ntfs_bin'], 'get', vol['dev'], rel], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                            try:
                                while buf := proc.stdout.read(2 << 20):
                                    self.wfile.write(buf)
                            finally:
                                proc.stdout.close()
                                proc.wait()
                        return
                except Exception as exc:
                    return self._send(500, str(exc))
                return self._send(400, 'Unsupported volume')

            def do_PUT(self):
                parsed = urllib.parse.urlsplit(self.path)
                if parsed.path.startswith('/api/vol/'):
                    vol, op, rel = self._parse_vol_api()
                    if not vol or op != 'put' or not rel or rel == '/':
                        return self._send(400, 'Invalid volume upload target')
                    if owner._is_protected_path(vol, rel):
                        return self._send(403, 'Protected system folder')
                    length = int(self.headers.get('Content-Length', '-1'))
                    if length < 0 or length > MAX_VOL_UPLOAD_BYTES:
                        return self._send(400, f'Invalid Content-Length: {length}')
                    try:
                        if vol['kind'] == 'dir':
                            _, target = owner._resolve_dir_target(vol, rel)
                            target.parent.mkdir(parents=True, exist_ok=True)
                            staged = target.with_name(target.name + '.NEW')
                            try:
                                rem = length
                                with staged.open('wb') as f:
                                    while rem > 0:
                                        chunk = self.rfile.read(min(2 << 20, rem))
                                        if not chunk:
                                            raise IOError('unexpected EOF')
                                        f.write(chunk)
                                        rem -= len(chunk)
                                    f.flush()
                                    os.fsync(f.fileno())
                                os.replace(staged, target)
                                subprocess.run(['sync'], check=False)
                            except Exception:
                                staged.unlink(missing_ok=True)
                                raise
                        elif vol['kind'] == 'ntfs':
                            with owner._ntfs_locks[vol['id']]:
                                proc = subprocess.Popen(
                                    [vol['ntfs_bin'], 'put', vol['dev'], rel],
                                    stdin=subprocess.PIPE, stderr=subprocess.PIPE,
                                )
                                rem = length
                                try:
                                    while rem > 0:
                                        chunk = self.rfile.read(min(2 << 20, rem))
                                        if not chunk:
                                            raise IOError('unexpected EOF')
                                        proc.stdin.write(chunk)
                                        rem -= len(chunk)
                                    proc.stdin.close()
                                    err = proc.stderr.read().decode(errors='replace').strip()
                                    rc = proc.wait()
                                    if rc != 0:
                                        raise RuntimeError(err or f'erhai-ntfs put failed ({rc})')
                                except Exception:
                                    try:
                                        proc.kill()
                                    except OSError:
                                        pass
                                    proc.wait()
                                    raise
                        else:
                            return self._send(400, 'Unsupported volume')
                    except Exception as exc:
                        return self._send(500, f'Write failed: {exc}')
                    owner.uploads += 1
                    owner.last_file = f'{vol["label"]}:{rel}'
                    if owner.on_change:
                        owner.on_change(owner.last_file)
                    return self._send(200, 'OK')

                if not parsed.path.startswith('/upload/'):
                    return self._send(404, 'Not found')
                parts = parsed.path.split('/', 3)
                if len(parts) != 4 or parts[2] not in ALLOWED_UPLOAD_DIRS:
                    return self._send(400, 'Invalid upload target')
                kind = parts[2]
                name = sanitize_filename(parts[3])
                if not name:
                    return self._send(400, 'Invalid filename')
                length = int(self.headers.get('Content-Length', '0'))
                if length <= 0 or length > MAX_QUICK_UPLOAD_BYTES:
                    return self._send(400, f'File size {length} out of range (1 B .. 160 MiB)')
                folder = owner.esp_root / ALLOWED_UPLOAD_DIRS[kind]
                folder.mkdir(parents=True, exist_ok=True)
                target = folder / name
                staged = folder / (name + '.NEW')
                try:
                    rem = length
                    with staged.open('wb') as f:
                        while rem > 0:
                            chunk = self.rfile.read(min(1 << 20, rem))
                            if not chunk:
                                raise IOError('unexpected EOF')
                            f.write(chunk)
                            rem -= len(chunk)
                        f.flush()
                        os.fsync(f.fileno())
                    os.replace(staged, target)
                    subprocess.run(['sync'], check=False)
                except Exception as exc:
                    staged.unlink(missing_ok=True)
                    return self._send(500, f'Write failed: {exc}')
                owner.uploads += 1
                owner.last_file = f'{kind}/{name}'
                if owner.on_change:
                    owner.on_change(owner.last_file)
                self._send(200, 'OK')

            def do_POST(self):
                parsed = urllib.parse.urlsplit(self.path)
                if parsed.path.startswith('/api/vol/'):
                    vol, op, rel = self._parse_vol_api()
                    if not vol or not rel or rel == '/':
                        return self._send(400, 'Invalid volume or path')
                    if owner._is_protected_path(vol, rel):
                        return self._send(403, 'Protected system folder')
                    try:
                        if op == 'mkdir':
                            if vol['kind'] == 'dir':
                                _, target = owner._resolve_dir_target(vol, rel)
                                target.mkdir(parents=True, exist_ok=True)
                                subprocess.run(['sync'], check=False)
                                return self._send(200, 'OK')
                            elif vol['kind'] == 'ntfs':
                                with owner._ntfs_locks[vol['id']]:
                                    r = subprocess.run([vol['ntfs_bin'], 'mkdir', vol['dev'], rel], capture_output=True, text=True)
                                if r.returncode != 0:
                                    return self._send(500, (r.stderr or 'mkdir failed').strip())
                                return self._send(200, 'OK')
                        elif op == 'rm':
                            if vol['kind'] == 'dir':
                                _, target = owner._resolve_dir_target(vol, rel)
                                if target.is_dir():
                                    target.rmdir()
                                elif target.is_file():
                                    target.unlink()
                                else:
                                    return self._send(404, 'Not found')
                                subprocess.run(['sync'], check=False)
                                if owner.on_change:
                                    owner.on_change(f'deleted:{vol["label"]}:{rel}')
                                return self._send(200, 'OK')
                            elif vol['kind'] == 'ntfs':
                                with owner._ntfs_locks[vol['id']]:
                                    r = subprocess.run([vol['ntfs_bin'], 'rm', vol['dev'], rel], capture_output=True, text=True)
                                if r.returncode != 0:
                                    return self._send(500, (r.stderr or 'rm failed').strip())
                                if owner.on_change:
                                    owner.on_change(f'deleted:{vol["label"]}:{rel}')
                                return self._send(200, 'OK')
                    except Exception as exc:
                        return self._send(500, str(exc))
                    return self._send(404, 'Not found')

                if parsed.path.startswith('/delete/'):
                    parts = parsed.path.split('/', 3)
                    if len(parts) == 4 and parts[2] in ALLOWED_UPLOAD_DIRS:
                        name = sanitize_filename(parts[3])
                        if name:
                            target = owner.esp_root / ALLOWED_UPLOAD_DIRS[parts[2]] / name
                            if target.is_file():
                                target.unlink()
                                subprocess.run(['sync'], check=False)
                                if owner.on_change:
                                    owner.on_change(f'deleted:{parts[2]}/{name}')
                                return self._send(200, 'OK')
                self._send(404, 'Not found')

        ThreadingHTTPServer.allow_reuse_address = True
        self.server = ThreadingHTTPServer((self.bind_host, self.port), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
        if self.thread:
            self.thread.join(timeout=2)
            self.thread = None


GADGET_DIR = Path('/sys/kernel/config/usb_gadget/erhai-multiboot')


def _find_udc():
    udc_dir = Path('/sys/class/udc')
    if not udc_dir.is_dir():
        return None
    for p in sorted(udc_dir.iterdir()):
        return p.name
    return None


def set_usb_ncm_enabled(enabled):
    """Dynamically attach or detach ncm.usb0 on the ConfigFS gadget so USB NIC is only active when needed."""
    if not GADGET_DIR.is_dir():
        return False
    func = GADGET_DIR / 'functions/ncm.usb0'
    link = GADGET_DIR / 'configs/c.1/ncm.usb0'
    udc_file = GADGET_DIR / 'UDC'
    if not func.is_dir() or not udc_file.is_file():
        return False
    already = link.is_symlink() or link.exists()
    if enabled == already:
        return True
    udc_name = udc_file.read_text().strip() or _find_udc()
    if not udc_name:
        return False
    try:
        udc_file.write_text('\n')
        if enabled:
            link.symlink_to(func)
        else:
            link.unlink(missing_ok=True)
        udc_file.write_text(udc_name + '\n')
        return True
    except OSError:
        try:
            if not udc_file.read_text().strip():
                udc_file.write_text(udc_name + '\n')
        except OSError:
            pass
        return False


def configure_usb_ncm(iface='usb0', ip=SERVER_IP, wait_s=3.5):
    """Bring up usb0 with static IP 172.16.42.1/24 (best-effort; succeeds on tablet with ncm.usb0)."""
    import time
    deadline = time.monotonic() + wait_s
    while not Path(f'/sys/class/net/{iface}').exists():
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.1)
    subprocess.run(['ip', 'link', 'set', iface, 'down'], check=False)
    subprocess.run(['ip', 'addr', 'flush', 'dev', iface], check=False)
    subprocess.run(['ip', 'addr', 'add', f'{ip}/24', 'dev', iface], check=False)
    subprocess.run(['ip', 'link', 'set', iface, 'up'], check=False)
    return True
