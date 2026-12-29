#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""USB CDC-NCM mini DHCPv4 server + dark-mode HTTP Web File Manager for macos_esp.

Pure Python standard library (runs inside the tablet's Linux RAM environment).
Exposes EFI/MultiBoot/efi and EFI/MultiBoot/slots for drag-and-drop uploads from
any Windows, macOS, or Linux browser at http://172.16.42.1 (or tablet Wi-Fi IP).
"""
import html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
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

PAGE_HTML = '''<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Erhai MultiBoot Manager · 文件传输</title>
<style>
  :root { --bg:#0A0B0E; --card:#14161B; --well:#1B1E26; --bdr:#262A33; --fg:#F2F4F8; --muted:#8E94A0; --amber:#F5B971; --ok:#6EE7B7; --err:#F87171; }
  * { box-sizing:border-box; }
  body { margin:0; padding:24px; background:var(--bg); color:var(--fg); font-family:system-ui,-apple-system,sans-serif; max-width:920px; margin:0 auto; }
  h1 { font-size:22px; margin:0 0 6px; font-weight:600; }
  .sub { color:var(--muted); font-size:14px; margin-bottom:20px; }
  .grid { display:grid; grid-template-columns:1fr 1fr; gap:16px; margin-bottom:20px; }
  @media (max-width:720px) { .grid { grid-template-columns:1fr; } }
  .card { background:var(--card); border:1px solid var(--bdr); border-radius:14px; padding:18px; }
  .card h2 { font-size:16px; margin:0 0 8px; }
  .hint { color:var(--muted); font-size:13px; margin:0 0 14px; line-height:1.5; }
  .drop { border:2px dashed var(--bdr); border-radius:10px; padding:22px; text-align:center; background:var(--well); cursor:pointer; transition:.15s; }
  .drop:hover, .drop.drag { border-color:var(--amber); }
  .btn { display:inline-block; background:#E8ECF4; color:#0A0B0E; border:none; border-radius:8px; padding:9px 16px; font-weight:600; cursor:pointer; font-size:14px; text-decoration:none; }
  .btn-del { background:transparent; color:var(--err); border:1px solid var(--bdr); padding:4px 10px; font-size:12px; }
  .btn-dl { background:transparent; color:var(--fg); border:1px solid var(--bdr); padding:4px 10px; font-size:12px; margin-right:6px; }
  .bar { height:6px; background:var(--bdr); border-radius:4px; overflow:hidden; margin-top:12px; display:none; }
  .bar > div { height:100%; background:var(--amber); width:0%; transition:width .1s; }
  .status { font-size:13px; margin-top:8px; min-height:18px; }
  table { width:100%; border-collapse:collapse; font-size:14px; }
  th, td { text-align:left; padding:10px 8px; border-bottom:1px solid var(--bdr); }
  th { color:var(--muted); font-weight:500; font-size:12px; }
  .mono { font-family:ui-monospace,monospace; font-size:13px; }
  .tag { display:inline-block; padding:2px 8px; border-radius:6px; font-size:12px; background:var(--well); color:var(--amber); }
</style>
</head>
<body>
  <h1>Erhai MultiBoot Manager</h1>
  <div class="sub">安全上传 .efi 与第三方 boot.img 到平板 macos_esp（单方原子写入，不破坏 FAT32）</div>

  <div class="grid">
    <div class="card">
      <h2>上传 boot.img 镜像（槽位仓库）</h2>
      <p class="hint">适用于 Windows WoA UEFI（如 erhai-uefi-*.img）或任意第三方 ARM64 boot.img，存入 <span class="mono">/EFI/MultiBoot/slots/</span></p>
      <div class="drop" id="drop-slots" onclick="document.getElementById('file-slots').click()">
        点击或拖拽 .img 文件到这里
        <input id="file-slots" type="file" accept=".img,.bin" style="display:none" onchange="uploadFile('slots', this.files[0])">
      </div>
      <div class="bar" id="bar-slots"><div></div></div>
      <div class="status" id="st-slots"></div>
    </div>

    <div class="card">
      <h2>上传 .efi 应用</h2>
      <p class="hint">适用于 UEFI Shell、GRUB、其他 EFI 工具或引导器，存入 <span class="mono">/EFI/MultiBoot/efi/</span></p>
      <div class="drop" id="drop-efi" onclick="document.getElementById('file-efi').click()">
        点击或拖拽 .efi 文件到这里
        <input id="file-efi" type="file" accept=".efi" style="display:none" onchange="uploadFile('efi', this.files[0])">
      </div>
      <div class="bar" id="bar-efi"><div></div></div>
      <div class="status" id="st-efi"></div>
    </div>
  </div>

  <div class="card">
    <h2>macos_esp 已上传文件</h2>
    <table>
      <thead><tr><th>类别</th><th>文件名</th><th>大小</th><th>操作</th></tr></thead>
      <tbody>__ROWS__</tbody>
    </table>
  </div>

<script>
function bindDrop(kind) {
  const el = document.getElementById('drop-' + kind);
  el.addEventListener('dragover', e => { e.preventDefault(); el.classList.add('drag'); });
  el.addEventListener('dragleave', () => el.classList.remove('drag'));
  el.addEventListener('drop', e => {
    e.preventDefault(); el.classList.remove('drag');
    if (e.dataTransfer.files.length) uploadFile(kind, e.dataTransfer.files[0]);
  });
}
bindDrop('slots'); bindDrop('efi');

function uploadFile(kind, file) {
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
      setTimeout(() => location.reload(), 600);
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


def fmt_size(n):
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


class EspWebServer:
    """Thread-safe HTTP file manager serving macos_esp/EFI/MultiBoot/{efi,slots}."""

    def __init__(self, esp_root, port=80, on_change=None, bind_host='0.0.0.0'):
        self.esp_root = Path(esp_root)
        self.port = port
        self.on_change = on_change
        self.bind_host = bind_host
        self.server = None
        self.thread = None
        self.uploads = 0
        self.last_file = ''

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

            def do_GET(self):
                if self.path == '/' or self.path.startswith('/?'):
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
                    self._send(200, PAGE_HTML.replace('__ROWS__', ''.join(rows)), 'text/html; charset=utf-8')
                    return

                if self.path.startswith('/download/'):
                    parts = self.path.split('/', 3)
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

            def do_PUT(self):
                if not self.path.startswith('/upload/'):
                    return self._send(404, 'Not found')
                parts = self.path.split('/', 3)
                if len(parts) != 4 or parts[2] not in ALLOWED_UPLOAD_DIRS:
                    return self._send(400, 'Invalid upload target')
                kind = parts[2]
                name = sanitize_filename(parts[3])
                if not name:
                    return self._send(400, 'Invalid filename')
                length = int(self.headers.get('Content-Length', '0'))
                if length <= 0 or length > 160 * (1 << 20):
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
                if self.path.startswith('/delete/'):
                    parts = self.path.split('/', 3)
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
        # Best-effort rebind UDC so ACM serial isn't left detached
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
    # Bounce link so connected Windows/macOS/Linux host immediately re-runs DHCP DISCOVER
    subprocess.run(['ip', 'link', 'set', iface, 'down'], check=False)
    subprocess.run(['ip', 'addr', 'flush', 'dev', iface], check=False)
    subprocess.run(['ip', 'addr', 'add', f'{ip}/24', 'dev', iface], check=False)
    subprocess.run(['ip', 'link', 'set', iface, 'up'], check=False)
    return True
