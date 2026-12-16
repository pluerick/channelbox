#!/usr/bin/env python3
"""ChannelBox standalone Wi-Fi Setup Hotspot and captive portal."""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import html
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

STATUS_PATH = Path('/run/channelbox-wifi/status.json')
CAPTIVE_CONF_PATH = Path('/etc/NetworkManager/dnsmasq-shared.d/channelbox-captive.conf')
WIFI_PROFILE_PATH = Path('/etc/NetworkManager/system-connections/channelbox-wifi.nmconnection')
AP_CON_NAME = 'channelbox-setup'
AP_IP = '10.42.0.1'
WIFI_CON_NAME = 'channelbox-wifi'
APP_PORT = 8778
HEALTH_URL = 'http://127.0.0.1:8779/api/health'
STARTUP_SAVED_WAIT = 25.0
STARTUP_FRESH_WAIT = 8.0
USB_SCAN_GRACE = 20.0
DISCONNECT_GRACE = 45.0
CONNECT_WAIT = 25.0
AP_TIMEOUT = 300.0

CAPTIVE_PATHS = frozenset({
    '/hotspot-detect.html',
    '/library/test/success.html',
    '/generate_204',
    '/gen_204',
    '/connecttest.txt',
    '/ncsi.txt',
    '/redirect',
    '/canonical.html',
    '/success.txt',
    '/fwlink',
})


def log(message):
    print(f'[wifi-setup {time.strftime("%H:%M:%S")}] {message}', flush=True)


def current_hostname():
    host = socket.gethostname().strip().lower().rstrip('.')
    return host or 'channelbox'


def ap_ssid_for_hostname(hostname=None):
    host = (hostname or current_hostname()).strip().lower()
    match = re.match(r'^channelbox-([a-z0-9]+)$', host)
    if match:
        return f'ChannelBox-{match.group(1).upper()}'
    return 'ChannelBox-Setup'


def _split_nmcli_line(line):
    fields = []
    buf = []
    escaped = False
    for ch in line:
        if escaped:
            buf.append(ch)
            escaped = False
        elif ch == '\\':
            escaped = True
        elif ch == ':':
            fields.append(''.join(buf))
            buf = []
        else:
            buf.append(ch)
    fields.append(''.join(buf))
    return fields


def parse_wifi_scan(output):
    best = {}
    for raw in output.splitlines():
        line = raw.strip()
        if not line:
            continue
        parts = _split_nmcli_line(line)
        if len(parts) < 2:
            continue
        ssid = parts[0].strip()
        if not ssid or ssid == '--':
            continue
        try:
            signal_strength = max(0, min(100, int(parts[1] or 0)))
        except ValueError:
            signal_strength = 0
        security = (parts[2] if len(parts) > 2 else '').strip()
        if security == '--':
            security = ''
        prev = best.get(ssid)
        if prev is None or signal_strength > prev['signal']:
            best[ssid] = {'ssid': ssid, 'signal': signal_strength, 'security': security}
    return sorted(best.values(), key=lambda item: (-item['signal'], item['ssid'].lower()))


def validate_wifi_credentials(ssid, password=''):
    ssid = str(ssid or '').strip()
    password = '' if password is None else str(password)
    if not ssid or any(ord(c) < 32 for c in ssid):
        raise ValueError('Enter a valid Wi-Fi network name (SSID).')
    if len(ssid.encode('utf-8')) > 32:
        raise ValueError('Wi-Fi network name must be 32 bytes or fewer.')
    if any(c in password for c in ('\r', '\n', '\0')):
        raise ValueError('Wi-Fi password contains invalid control characters.')
    if password and not (8 <= len(password) <= 63):
        raise ValueError('WPA/WPA2 Wi-Fi passwords must be 8 to 63 characters (or leave blank for an open network).')
    return ssid, password


def build_nmconnection(ssid, password='', interface='wlan0', conn_uuid=None):
    ssid, password = validate_wifi_credentials(ssid, password)
    cid = conn_uuid or str(uuid.uuid4())
    lines = [
        '[connection]',
        f'id={WIFI_CON_NAME}',
        f'uuid={cid}',
        'type=wifi',
        f'interface-name={interface}',
        'autoconnect=true',
        'autoconnect-priority=10',
        '',
        '[wifi]',
        'mode=infrastructure',
        f'ssid={ssid}',
        '',
    ]
    if password:
        lines.extend([
            '[wifi-security]',
            'key-mgmt=wpa-psk',
            f'psk={password}',
            '',
        ])
    lines.extend([
        '[ipv4]',
        'method=auto',
        '',
        '[ipv6]',
        'method=auto',
        'addr-gen-mode=default',
        '',
    ])
    return '\n'.join(lines)


class _ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def render_setup_page(status, networks):
    ap_ssid = html.escape(status.get('apSsid') or 'ChannelBox-Setup')
    local_url = html.escape(status.get('localUrl') or f'http://{current_hostname()}.local:{APP_PORT}')
    error = status.get('error') or ''
    error_html = f'<div class="notice error" role="alert">{html.escape(error)}</div>' if error else ''
    network_buttons = ''.join(
        f'<button type="button" class="net" data-ssid="{html.escape(item["ssid"])}">'
        f'<span class="net-name">{html.escape(item["ssid"])}</span>'
        f'<span class="net-meta">{"Locked" if item.get("security") else "Open"} · {int(item.get("signal", 0))}%</span>'
        f'</button>'
        for item in networks[:16]
    ) or '<p class="muted">No networks scanned yet. Type your Wi-Fi name below or tap Rescan.</p>'

    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ChannelBox Wi-Fi Setup</title>
<style>
:root{{--bg:#171e1d;--card:#212c2a;--ink:#f4f3e8;--muted:#b2bdb2;--line:#364541;--accent:#e7aa5a;--green:#c6db6b}}
*{{box-sizing:border-box}}body{{margin:0;font-family:Inter,Segoe UI,Arial,sans-serif;background:var(--bg);color:var(--ink);padding:18px}}
.wrap{{max-width:460px;margin:0 auto}}.brand{{display:flex;align-items:center;gap:12px;margin-bottom:14px}}
.mark{{display:inline-flex;align-items:center;justify-content:center;width:44px;height:40px;border-radius:11px;background:#f4f3e8;color:#171e1d;font:800 22px/1 sans-serif;letter-spacing:-2px}}
.mark span{{color:var(--accent);font-size:18px;margin-left:2px}}h1{{font-size:22px;margin:0}}.sub{{color:var(--muted);font-size:13px;margin:6px 0 16px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px;margin-bottom:14px}}
.nets{{display:flex;flex-direction:column;gap:8px;max-height:220px;overflow:auto;margin-bottom:14px}}
.net{{display:flex;justify-content:space-between;align-items:center;width:100%;padding:11px 12px;border-radius:9px;border:1px solid var(--line);background:#293634;color:var(--ink);font:inherit;text-align:left;cursor:pointer}}
.net:hover,.net.selected{{border-color:var(--accent);background:#32423f}}.net-name{{font-weight:600}}.net-meta{{font-size:12px;color:var(--muted);white-space:nowrap;margin-left:10px}}
label{{display:block;font-size:12px;font-weight:600;margin:12px 0 6px;color:var(--muted)}}
input{{width:100%;padding:12px;border-radius:9px;border:1px solid #495a55;background:#141b1a;color:var(--ink);font:inherit;font-size:15px}}
.row{{display:flex;gap:8px;margin-top:8px;align-items:center}}.row input{{flex:1}}.pw-row{{display:flex;align-items:center;gap:8px}}
.pw-row input{{flex:1}}.quiet{{padding:10px 12px;border-radius:9px;border:1px solid var(--line);background:#293634;color:var(--ink);font:inherit;font-size:13px;cursor:pointer;white-space:nowrap}}
.primary{{width:100%;margin-top:16px;padding:14px;border:0;border-radius:11px;background:var(--green);color:#171e1d;font:inherit;font-size:15px;font-weight:700;cursor:pointer}}
.notice{{padding:12px;border-radius:9px;margin-bottom:14px;font-size:13px;line-height:1.5}}.notice.error{{background:#5d2b26;border:1px solid #964940;color:#ffe7e4}}
.muted{{font-size:12px;color:var(--muted);line-height:1.55}}.actions{{display:flex;justify-content:space-between;align-items:center;margin-bottom:10px}}
code{{font-family:ui-monospace,Consolas,monospace;color:#d7e5ac}}
</style></head><body>
<div class="wrap">
  <div class="brand"><div class="mark">cb<span>•</span></div><div><h1>Wi-Fi Setup</h1><div class="muted">Hotspot: {ap_ssid}</div></div></div>
  <p class="sub">Connect this ChannelBox to your home Wi-Fi network.</p>
  {error_html}
  <div class="card">
    <div class="actions"><strong>Nearby networks</strong><form method="post" action="/rescan" style="margin:0"><button class="quiet" type="submit">Rescan</button></form></div>
    <div class="nets" id="nets">{network_buttons}</div>
    <form method="post" action="/connect" id="wifi-form">
      <label for="ssid">Wi-Fi network name (SSID)</label>
      <input id="ssid" name="ssid" required maxlength="32" autocomplete="off" autocapitalize="none" spellcheck="false" placeholder="Select above or enter network name">
      <label for="password">Password (leave blank if open network)</label>
      <div class="pw-row"><input id="password" name="password" type="password" maxlength="63" autocomplete="current-password"><button type="button" class="quiet" id="toggle-pw">Show</button></div>
      <button class="primary" type="submit">Connect to Wi-Fi</button>
    </form>
  </div>
  <div class="card muted">After connecting, switch your phone back to your home Wi-Fi and open <code>{local_url}</code> (or check your TV screen for the exact IP address and pairing code).</div>
</div>
<script>
document.querySelectorAll('.net').forEach(function(btn){{
  btn.addEventListener('click',function(){{
    document.querySelectorAll('.net').forEach(function(b){{b.classList.remove('selected');}});
    btn.classList.add('selected');
    document.getElementById('ssid').value=btn.getAttribute('data-ssid')||'';
    document.getElementById('password').focus();
  }});
}});
document.getElementById('toggle-pw').addEventListener('click',function(){{
  var pw=document.getElementById('password');
  var show=pw.type==='password';
  pw.type=show?'text':'password';
  this.textContent=show?'Hide':'Show';
}});
</script>
</body></html>'''


def render_handoff_page(ssid, hostname):
    safe_ssid = html.escape(ssid)
    local_url = f'http://{hostname}.local:{APP_PORT}'
    safe_url = html.escape(local_url)
    remote_url = html.escape(f'{local_url}/remote')
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ChannelBox Connecting…</title>
<style>
:root{{--bg:#171e1d;--card:#212c2a;--ink:#f4f3e8;--muted:#b2bdb2;--line:#364541;--green:#c6db6b;--accent:#e7aa5a}}
*{{box-sizing:border-box}}body{{margin:0;font-family:Inter,Segoe UI,Arial,sans-serif;background:var(--bg);color:var(--ink);padding:20px}}
.wrap{{max-width:460px;margin:0 auto}}.card{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:20px;margin-top:16px}}
h1{{font-size:22px;margin:0 0 8px}}ol{{padding-left:20px;line-height:1.7;margin:10px 0}}li{{margin-bottom:8px}}
.url-box{{display:flex;gap:8px;align-items:center;background:#141b1a;border:1px solid #495a55;border-radius:10px;padding:12px;margin:12px 0}}
.url-box code{{flex:1;font:700 14px ui-monospace,Consolas,monospace;color:#d7e5ac;overflow-wrap:anywhere}}
button{{padding:10px 14px;border-radius:8px;border:0;background:var(--green);color:#171e1d;font:inherit;font-weight:700;cursor:pointer}}
.muted{{color:var(--muted);font-size:13px;line-height:1.55}}
</style></head><body>
<div class="wrap">
  <h1>Connecting ChannelBox to “{safe_ssid}”…</h1>
  <p class="muted">This setup hotspot is turning off now so ChannelBox can join your Wi-Fi.</p>
  <div class="card">
    <ol>
      <li>Switch your phone back to Wi-Fi network <strong>{safe_ssid}</strong>.</li>
      <li>Open your ChannelBox remote page:
        <div class="url-box"><code id="local-url">{safe_url}</code><button type="button" id="copy-btn">Copy</button></div>
        <div class="muted">Direct phone remote view: <code>{remote_url}</code></div>
      </li>
      <li><strong>Look at your TV screen:</strong> as soon as ChannelBox joins <strong>{safe_ssid}</strong>, HDMI displays both <code>{safe_url}</code> and the exact IP address &amp; pairing code.</li>
    </ol>
    <p class="muted">If the password was wrong or the network couldn’t be reached, ChannelBox automatically restarts this setup hotspot after ~25 seconds.</p>
  </div>
</div>
<script>
document.getElementById('copy-btn').addEventListener('click',function(){{
  var text=document.getElementById('local-url').textContent;
  if(navigator.clipboard&&navigator.clipboard.writeText){{
    navigator.clipboard.writeText(text).then(function(){{document.getElementById('copy-btn').textContent='Copied';}});
  }}else{{
    var range=document.createRange();range.selectNodeContents(document.getElementById('local-url'));
    var sel=window.getSelection();sel.removeAllRanges();sel.addRange(range);
    try{{document.execCommand('copy');document.getElementById('copy-btn').textContent='Copied';}}catch(e){{}}
  }}
}});
</script>
</body></html>'''


class WifiSetupManager:
    def __init__(
        self,
        status_path=STATUS_PATH,
        captive_conf=CAPTIVE_CONF_PATH,
        profile_path=WIFI_PROFILE_PATH,
        runner=None,
        health_url=HEALTH_URL,
    ):
        self.status_path = Path(status_path)
        self.captive_conf = Path(captive_conf)
        self.profile_path = Path(profile_path)
        self.runner = runner or subprocess.run
        self.health_url = health_url
        self.lock = threading.RLock()
        self.stopping = threading.Event()
        self.networks = []
        self.server = None
        self.server_thread = None
        self.mode = 'starting'
        self.error = ''
        self.target_ssid = ''
        self.from_setup = False
        self.connecting_since = 0.0
        self.ap_started_at = 0.0
        self.connected_at = 0.0
        self.disconnected_since = None
        self.status = {}

    def run_cmd(self, args, check=False, timeout=15):
        try:
            return self.runner(args, capture_output=True, text=True, check=check, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            log(f'Command timed out after {timeout}s: {" ".join(str(a) for a in args)}')
            if check:
                raise
            out = exc.stdout.decode('utf-8', 'replace') if isinstance(exc.stdout, bytes) else (exc.stdout or '')
            err = exc.stderr.decode('utf-8', 'replace') if isinstance(exc.stderr, bytes) else (exc.stderr or 'timeout')
            return subprocess.CompletedProcess(args, 124, out, err)
        except FileNotFoundError as exc:
            if check:
                raise
            return subprocess.CompletedProcess(args, 127, '', str(exc))

    def hostname(self):
        return current_hostname()

    def write_status(self, **fields):
        with self.lock:
            host = self.hostname()
            ap_ssid = ap_ssid_for_hostname(host)
            payload = {
                'mode': self.mode,
                'apSsid': ap_ssid,
                'apIp': AP_IP,
                'hostname': host,
                'localUrl': f'http://{host}.local:{APP_PORT}',
                'ssid': '',
                'ip': '',
                'ipUrl': '',
                'targetSsid': self.target_ssid,
                'error': self.error,
                'connectedAt': self.connected_at,
                'fromSetup': self.from_setup,
                'updatedAt': time.time(),
            }
            payload.update(fields)
            self.status = payload
            self.status_path.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(self.status_path.parent, 0o755)
            except OSError:
                pass
            tmp = self.status_path.with_suffix('.tmp')
            tmp.write_text(json.dumps(payload), encoding='utf-8')
            try:
                os.chmod(tmp, 0o644)
            except OSError:
                pass
            tmp.replace(self.status_path)
            return payload

    def has_saved_wifi(self):
        res = self.run_cmd(['nmcli', '-t', '-f', 'TYPE,NAME', 'connection', 'show'], timeout=8)
        if res.returncode != 0:
            return False
        for line in res.stdout.splitlines():
            parts = _split_nmcli_line(line.strip())
            if len(parts) >= 2 and parts[0] == '802-11-wireless' and parts[1] != AP_CON_NAME:
                return True
        return False

    def interface_ipv4(self, iface):
        res = self.run_cmd(['ip', '-4', '-o', 'addr', 'show', 'dev', iface, 'scope', 'global'], timeout=5)
        if res.returncode != 0:
            return None
        for line in res.stdout.splitlines():
            match = re.search(r'\binet\s+(\d+\.\d+\.\d+\.\d+)/', line)
            if match:
                ip = match.group(1)
                if ip != AP_IP:
                    return ip
        return None

    def active_ssid(self, iface='wlan0'):
        res = self.run_cmd(['nmcli', '-t', '-f', 'ACTIVE,SSID,DEVICE', 'dev', 'wifi'], timeout=8)
        if res.returncode == 0:
            for line in res.stdout.splitlines():
                parts = _split_nmcli_line(line.strip())
                if len(parts) >= 3 and parts[0] == 'yes' and parts[2] == iface and parts[1] != ap_ssid_for_hostname():
                    return parts[1]
        res2 = self.run_cmd(['nmcli', '-t', '-f', 'GENERAL.CONNECTION,IP4.ADDRESS', 'dev', 'show', iface], timeout=8)
        if res2.returncode == 0:
            conn = ''
            for line in res2.stdout.splitlines():
                if line.startswith('GENERAL.CONNECTION:'):
                    conn = line.split(':', 1)[1].strip()
            if conn and conn not in ('--', AP_CON_NAME):
                return conn
        return ''

    def active_connection(self):
        if self.mode == 'ap':
            # Allow Ethernet fallback even if AP is running
            eth_ip = self.interface_ipv4('eth0')
            if eth_ip:
                return ('Ethernet', eth_ip)
            return None
        wlan_ip = self.interface_ipv4('wlan0')
        if wlan_ip:
            ssid = self.active_ssid('wlan0') or 'Wi-Fi'
            return (ssid, wlan_ip)
        eth_ip = self.interface_ipv4('eth0')
        if eth_ip:
            return ('Ethernet', eth_ip)
        return None

    def scan_wifi(self):
        res = self.run_cmd(['nmcli', '-t', '-f', 'SSID,SIGNAL,SECURITY', 'dev', 'wifi', 'list', '--rescan', 'yes'], timeout=18)
        if res.returncode != 0 or not res.stdout.strip():
            res = self.run_cmd(['nmcli', '-t', '-f', 'SSID,SIGNAL,SECURITY', 'dev', 'wifi', 'list'], timeout=10)
        if res.returncode == 0:
            self.networks = parse_wifi_scan(res.stdout)
        return self.networks

    def start_http(self):
        manager = self

        class PortalHandler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, *args):
                pass

            def send_bytes(self, code, data, content_type='text/html; charset=utf-8', extra_headers=None):
                self.send_response(code)
                self.send_header('Content-Type', content_type)
                self.send_header('Content-Length', str(len(data)))
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Connection', 'close')
                if extra_headers:
                    for k, v in extra_headers.items():
                        self.send_header(k, v)
                self.end_headers()
                if data:
                    self.wfile.write(data)

            def redirect_portal(self):
                self.send_response(302)
                self.send_header('Location', f'http://{AP_IP}/')
                self.send_header('Content-Length', '0')
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Connection', 'close')
                self.end_headers()

            def do_GET(self):
                host = (self.headers.get('Host') or '').split(':', 1)[0].strip().lower()
                path = urllib.parse.urlsplit(self.path).path
                if path in CAPTIVE_PATHS or (host and host != AP_IP):
                    self.redirect_portal()
                    return
                if path == '/status.json':
                    self.send_bytes(200, json.dumps(manager.status).encode('utf-8'), 'application/json')
                    return
                if path != '/':
                    self.redirect_portal()
                    return
                page = render_setup_page(manager.status, manager.networks)
                self.send_bytes(200, page.encode('utf-8'))

            def do_POST(self):
                path = urllib.parse.urlsplit(self.path).path
                try:
                    length = int(self.headers.get('Content-Length') or '0')
                except ValueError:
                    length = 0
                if length < 0 or length > 8192:
                    self.send_bytes(413, b'Request too large', 'text/plain')
                    return
                raw = self.rfile.read(length) if length else b''
                if path == '/rescan':
                    manager.ap_started_at = time.monotonic()
                    threading.Thread(target=manager.refresh_ap_scan, daemon=True).start()
                    self.redirect_portal()
                    return
                if path != '/connect':
                    self.redirect_portal()
                    return
                ctype = (self.headers.get('Content-Type') or '').lower()
                try:
                    if 'application/json' in ctype:
                        payload = json.loads(raw.decode('utf-8') or '{}')
                        ssid, password = payload.get('ssid', ''), payload.get('password', '')
                    else:
                        fields = urllib.parse.parse_qs(raw.decode('utf-8'), keep_blank_values=True)
                        ssid = fields.get('ssid', [''])[0]
                        password = fields.get('password', [''])[0]
                    ssid, password = validate_wifi_credentials(ssid, password)
                except (ValueError, UnicodeDecodeError) as exc:
                    manager.error = str(exc)
                    manager.write_status()
                    page = render_setup_page(manager.status, manager.networks)
                    self.send_bytes(400, page.encode('utf-8'))
                    return

                handoff = render_handoff_page(ssid, manager.hostname())
                self.send_bytes(200, handoff.encode('utf-8'))
                threading.Thread(target=manager._connect_worker, args=(ssid, password), daemon=True).start()

        server = _ReusableThreadingHTTPServer((AP_IP, 80), PortalHandler)
        self.server = server
        self.server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        self.server_thread.start()

    def stop_http(self):
        srv = self.server
        self.server = None
        if srv is not None:
            try:
                srv.shutdown()
            except Exception:
                pass
            try:
                srv.server_close()
            except Exception:
                pass

    def stop_ap(self):
        self.stop_http()
        try:
            if self.captive_conf.exists():
                self.captive_conf.unlink()
        except OSError:
            pass
        self.run_cmd(['nmcli', 'connection', 'down', AP_CON_NAME], timeout=10)
        self.run_cmd(['nmcli', 'connection', 'delete', AP_CON_NAME], timeout=10)

    def start_ap(self, rescan=True):
        with self.lock:
            self.stop_ap()
            if rescan:
                self.scan_wifi()
            ap_ssid = ap_ssid_for_hostname(self.hostname())
            self.captive_conf.parent.mkdir(parents=True, exist_ok=True)
            self.captive_conf.write_text(f'address=/#/{AP_IP}\n', encoding='utf-8')
            try:
                self.run_cmd(['rfkill', 'unblock', 'wifi'], timeout=5)
            except FileNotFoundError:
                pass
            self.run_cmd(['nmcli', 'radio', 'wifi', 'on'], timeout=8)
            self.run_cmd(['nmcli', 'device', 'disconnect', 'wlan0'], timeout=10)
            res = self.run_cmd([
                'nmcli', 'connection', 'add',
                'type', 'wifi',
                'ifname', 'wlan0',
                'con-name', AP_CON_NAME,
                'autoconnect', 'no',
                'ssid', ap_ssid,
                '802-11-wireless.mode', 'ap',
                '802-11-wireless.band', 'bg',
                '802-11-wireless.channel', '6',
                'ipv4.method', 'shared',
                'ipv4.addresses', f'{AP_IP}/24',
                'ipv6.method', 'disabled',
            ], timeout=15)
            if res.returncode != 0:
                log(f'Could not create AP profile: {res.stderr.strip()}')
                return False
            up = self.run_cmd(['nmcli', 'connection', 'up', AP_CON_NAME], timeout=20)
            if up.returncode != 0:
                log(f'Could not activate AP {ap_ssid}: {up.stderr.strip()}')
                self.run_cmd(['nmcli', 'connection', 'delete', AP_CON_NAME], timeout=10)
                return False
            self.mode = 'ap'
            self.ap_started_at = time.monotonic()
            self.disconnected_since = None
            self.write_status()
            self.start_http()
            log(f'Setup hotspot active: SSID={ap_ssid} IP={AP_IP}')
            return True

    def usb_media_status(self):
        if not self.health_url:
            return (False, False)
        try:
            with urllib.request.urlopen(self.health_url, timeout=1.5) as resp:
                data = json.loads(resp.read().decode('utf-8'))
            if isinstance(data, dict):
                return (bool(data.get('usbMediaReady')), bool(data.get('usbScanning')))
        except (OSError, ValueError, urllib.error.URLError):
            pass
        return (False, False)

    def enter_usb_mode(self, reason):
        with self.lock:
            if self.mode == 'usb':
                return
            if self.mode == 'ap':
                self.stop_ap()
            if not self.has_saved_wifi():
                self.run_cmd(['nmcli', 'radio', 'wifi', 'off'], timeout=8)
            self.mode = 'usb'
            self.error = ''
            self.disconnected_since = None
            self.ap_started_at = 0.0
            self.write_status()
            log(reason)

    def enter_timeout_mode(self):
        with self.lock:
            self.stop_ap()
            if not self.has_saved_wifi():
                self.run_cmd(['nmcli', 'radio', 'wifi', 'off'], timeout=8)
            self.mode = 'timeout'
            self.error = ''
            self.disconnected_since = None
            self.ap_started_at = 0.0
            self.write_status()
            log('Wi-Fi Setup Hotspot timed out after 5 minutes; stopped hotspot to stay cool.')

    def refresh_ap_scan(self):
        with self.lock:
            if self.mode != 'ap':
                return
            self.start_ap(rescan=True)

    def _connect_worker(self, ssid, password):
        time.sleep(1.5)
        try:
            self.connect_to_wifi(ssid, password)
        except Exception as exc:
            log(f'Unexpected error joining "{ssid}": {exc}')
            with self.lock:
                if self.mode == 'connecting':
                    self.mode = 'waiting'
                    self.disconnected_since = time.monotonic() - DISCONNECT_GRACE
                    self.write_status()

    def connect_to_wifi(self, ssid, password):
        with self.lock:
            self.mode = 'connecting'
            self.connecting_since = time.monotonic()
            self.target_ssid = ssid
            self.error = ''
            self.write_status()
            self.stop_ap()
            try:
                content = build_nmconnection(ssid, password)
                self.profile_path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.profile_path.with_suffix('.tmp')
                tmp.write_text(content, encoding='utf-8')
                os.chmod(tmp, 0o600)
                tmp.replace(self.profile_path)
            except OSError as exc:
                self.error = f'Could not save Wi-Fi configuration: {exc}'
                self.start_ap(rescan=False)
                return False

            self.run_cmd(['nmcli', 'connection', 'reload'], timeout=25)
            ip = self.interface_ipv4('wlan0')
            up = None
            if not ip:
                up = self.run_cmd(['nmcli', 'connection', 'up', WIFI_CON_NAME], timeout=30)
            deadline = time.monotonic() + CONNECT_WAIT
            while not ip and time.monotonic() < deadline and not self.stopping.is_set():
                ip = self.interface_ipv4('wlan0')
                if ip:
                    break
                if up is not None and up.returncode not in (0, 124) and time.monotonic() > deadline - (CONNECT_WAIT - 6):
                    break
                time.sleep(1)

            if ip:
                self.run_cmd(['systemctl', 'restart', 'avahi-daemon'], timeout=10)
                self.mode = 'connected'
                self.error = ''
                self.from_setup = True
                self.connected_at = time.time()
                self.disconnected_since = None
                host = self.hostname()
                self.write_status(ssid=ssid, ip=ip, ipUrl=f'http://{ip}:{APP_PORT}', localUrl=f'http://{host}.local:{APP_PORT}')
                log(f'Connected to "{ssid}" at {ip} ({host}.local:{APP_PORT})')
                return True

            log(f'Failed to join "{ssid}", returning to Setup Hotspot')
            self.run_cmd(['nmcli', 'connection', 'delete', WIFI_CON_NAME], timeout=10)
            try:
                if self.profile_path.exists():
                    self.profile_path.unlink()
            except OSError:
                pass
            self.error = f'Could not connect to "{ssid}". Check the password and try again.'
            self.target_ssid = ''
            self.start_ap(rescan=True)
            return False

    def step(self, startup=False):
        if self.mode == 'connecting':
            if (time.monotonic() - self.connecting_since) <= (CONNECT_WAIT + 40):
                return
            with self.lock:
                if self.mode == 'connecting':
                    self.mode = 'waiting'
                    self.disconnected_since = time.monotonic() - DISCONNECT_GRACE
        if not startup and self.mode in ('ap', 'timeout', 'waiting', 'starting'):
            usb_ready, _ = self.usb_media_status()
            if usb_ready:
                self.enter_usb_mode('USB media detected; cancelled Wi-Fi Setup Hotspot.')
                return
        if self.mode == 'ap':
            eth_ip = self.interface_ipv4('eth0')
            if eth_ip:
                with self.lock:
                    self.stop_ap()
                    self.mode = 'connected'
                    self.ap_started_at = 0.0
                    self.connected_at = time.time()
                    self.write_status(ssid='Ethernet', ip=eth_ip, ipUrl=f'http://{eth_ip}:{APP_PORT}')
                return
            if self.ap_started_at > 0 and (time.monotonic() - self.ap_started_at) >= AP_TIMEOUT:
                self.enter_timeout_mode()
            return
        if self.mode == 'timeout':
            eth_ip = self.interface_ipv4('eth0')
            if eth_ip:
                with self.lock:
                    self.mode = 'connected'
                    self.connected_at = time.time()
                    self.write_status(ssid='Ethernet', ip=eth_ip, ipUrl=f'http://{eth_ip}:{APP_PORT}')
            return
        if self.mode == 'usb':
            conn = self.active_connection()
            if conn:
                ssid, ip = conn
                with self.lock:
                    self.disconnected_since = None
                    self.mode = 'connected'
                    self.error = ''
                    self.connected_at = time.time()
                    self.write_status(ssid=ssid, ip=ip, ipUrl=f'http://{ip}:{APP_PORT}')
            return

        conn = self.active_connection()
        if conn:
            ssid, ip = conn
            with self.lock:
                self.disconnected_since = None
                if self.mode != 'connected' or self.status.get('ip') != ip or self.status.get('ssid') != ssid:
                    self.mode = 'connected'
                    self.error = ''
                    if not self.connected_at:
                        self.connected_at = time.time()
                    self.write_status(ssid=ssid, ip=ip, ipUrl=f'http://{ip}:{APP_PORT}')
            return

        if startup:
            return

        now = time.monotonic()
        if self.disconnected_since is None:
            self.disconnected_since = now
            self.mode = 'waiting'
            self.write_status()
            return
        if now - self.disconnected_since >= DISCONNECT_GRACE:
            self.start_ap(rescan=True)

    def run(self):
        wait_limit = STARTUP_SAVED_WAIT if self.has_saved_wifi() else STARTUP_FRESH_WAIT
        log(f'Waiting up to {int(wait_limit)}s for network connection...')
        deadline = time.monotonic() + wait_limit
        while time.monotonic() < deadline and not self.stopping.is_set():
            self.step(startup=True)
            if self.mode == 'connected':
                break
            usb_ready, _ = self.usb_media_status()
            if usb_ready:
                self.enter_usb_mode('USB media ready at boot; skipping Wi-Fi Setup Hotspot.')
                break
            self.stopping.wait(1.0)
        if self.mode not in ('connected', 'usb') and not self.stopping.is_set():
            usb_ready, usb_scanning = self.usb_media_status()
            if usb_ready:
                self.enter_usb_mode('USB media ready at boot; skipping Wi-Fi Setup Hotspot.')
            elif usb_scanning:
                scan_deadline = time.monotonic() + USB_SCAN_GRACE
                while time.monotonic() < scan_deadline and not self.stopping.is_set():
                    self.step(startup=True)
                    if self.mode == 'connected':
                        break
                    usb_ready, usb_scanning = self.usb_media_status()
                    if usb_ready:
                        self.enter_usb_mode('USB media ready at boot; skipping Wi-Fi Setup Hotspot.')
                        break
                    if not usb_scanning:
                        break
                    self.stopping.wait(1.0)
        if self.mode not in ('connected', 'usb') and not self.stopping.is_set():
            if not self.start_ap(rescan=True):
                self.disconnected_since = time.monotonic() - (DISCONNECT_GRACE - 15.0)
        try:
            while not self.stopping.is_set():
                self.stopping.wait(10.0 if self.mode == 'connected' else 2.0)
                if self.stopping.is_set():
                    break
                self.step(startup=False)
        finally:
            if self.mode == 'ap':
                self.stop_ap()
            else:
                self.stop_http()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--status-path', default=str(STATUS_PATH))
    args = parser.parse_args()
    manager = WifiSetupManager(status_path=args.status_path)
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: manager.stopping.set())
    manager.run()


if __name__ == '__main__':
    main()
