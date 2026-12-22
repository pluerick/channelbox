#!/usr/bin/env python3
"""ChannelBox standalone display and GPIO/IR worker; coordinator runs locally.

Only Python's standard library is required unless optional buttons are enabled.
The device key is used by this agent, never placed in mpv argv or a browser page.
"""
import argparse
from collections import deque
import html
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import threading
import queue
import textwrap
import time
import urllib.error
import urllib.parse
import urllib.request
from infrared import IrWorker
try:
    from guide_stream import GuideStreamServer
except ImportError:
    GuideStreamServer = None

CLIENT_VERSION = '0.5.35'
WIFI_STATUS_PATH = Path('/run/channelbox-wifi/status.json')
POWER_HELPER = '/opt/channelbox/pi/power-helper.py'

def read_system_health():
    cpu_temp_c = None
    try:
        raw_temp = Path('/sys/class/thermal/thermal_zone0/temp').read_text(encoding='utf-8').strip()
        if raw_temp:
            cpu_temp_c = round(int(raw_temp) / 1000.0, 1)
    except (OSError, ValueError):
        pass
    wifi_dbm = None
    try:
        for line in Path('/proc/net/wireless').read_text(encoding='utf-8').splitlines()[2:]:
            parts = line.split()
            if len(parts) >= 4 and ':' in parts[0]:
                val = int(float(parts[3].rstrip('.')))
                if val > 0:
                    val -= 256
                wifi_dbm = val
                break
    except (OSError, ValueError):
        pass
    return cpu_temp_c, wifi_dbm

def log(message):
    print(f'[{time.strftime("%H:%M:%S")}] {message}', flush=True)

def optional_property(player, name, default=None):
    """mpv properties can be unavailable until the first media packet arrives."""
    try: return player.command(['get_property', name])
    except RuntimeError as error:
        if str(error).strip().lower() in ('mpv: property unavailable', 'mpv: property not found'): return default
        raise

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl): return None

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
MAX_BODY = 1024 * 1024
MAX_UPLOAD_BODY = 20 * 1024 * 1024

def server_url(value):
    parsed = urllib.parse.urlsplit(value.strip())
    if parsed.scheme != 'http' or parsed.hostname not in ('127.0.0.1','localhost') or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ('', '/'):
        raise ValueError('Standalone playback uses the local app at http://127.0.0.1:8779')
    return value.strip().rstrip('/')

def request_json(base, path, token=None, data=None, timeout=4):
    headers = {'Accept': 'application/json'}
    if token: headers['Authorization'] = 'Bearer ' + token
    payload = None if data is None else json.dumps(data).encode()
    if payload is not None: headers['Content-Type'] = 'application/json'
    request = urllib.request.Request(base + path, data=payload, headers=headers)
    with OPENER.open(request, timeout=timeout) as response:
        return json.loads(response.read(MAX_BODY).decode())

def local_hosts(base):
    hostname = socket.gethostname().lower()
    hosts = {'localhost', '127.0.0.1', '::1', hostname, hostname + '.local'}
    for probe_ip in ('192.0.2.1', '100.100.100.100'):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.connect((probe_ip, 9))  # Route lookup only; no packets are sent.
                hosts.add(probe.getsockname()[0])
        except OSError:
            pass
    return hosts

class Mpv:
    def __init__(self, config, runtime='/run/channelbox-client'):
        self.config = config
        self.socket_path = str(Path(runtime) / 'mpv.sock')
        self.overlay_path = Path(runtime) / 'display.json'
        self.process = None
        self.serial = 0
        self.logs = deque(maxlen=15)
        self.modern = True
        self._lock = threading.RLock()
        self._sock = None
        self._buf = b''
        self._recent_logs = {}
    def _close_sock(self):
        sock, self._sock, self._buf = self._sock, None, b''
        if sock is not None:
            try: sock.close()
            except OSError: pass
    def close(self):
        with self._lock:
            self._close_sock()
        child, self.process = self.process, None
        if child and child.poll() is None:
            log('Stopping mpv player')
            child.terminate()
            try: child.wait(timeout=3)
            except subprocess.TimeoutExpired: child.kill(); child.wait(timeout=2)
        try: Path(self.socket_path).unlink()
        except FileNotFoundError: pass
    def ensure(self):
        if self.process and self.process.poll() is None and Path(self.socket_path).exists(): return False
        self.close()
        Path(self.socket_path).parent.mkdir(parents=True, exist_ok=True)
        self.logs.clear()
        args = ['mpv', '--no-config', '--idle=yes', '--force-window=immediate', '--keep-open=always',
                '--fullscreen=yes', '--osc=no', '--input-default-bindings=no', '--input-builtin-bindings=no',
                '--input-terminal=no', '--term-status-msg=', '--msg-level=all=warn', '--ytdl=no',
                '--vo=gpu', '--gpu-context=drm', '--gpu-api=opengl', '--opengl-es=yes', '--profile=fast',
                '--gpu-dumb-mode=yes', '--opengl-pbo=yes', '--sws-fast=yes', '--framedrop=vo',
                '--scale=bilinear', '--cscale=bilinear', '--dither=no', '--correct-downscaling=no',
                '--hr-seek=no',
                '--hwdec='+self.config.get('hwdec','auto-safe'),
                '--drm-draw-plane=overlay', '--drm-drmprime-video-plane=primary',
                '--ao=alsa', '--cache=yes', '--cache-secs=2',
                '--cache-pause-initial=yes', '--cache-pause-wait=0.35',
                '--demuxer-lavf-o=analyzeduration=500000,probesize=524288',
                '--demuxer-max-bytes=6MiB', '--demuxer-max-back-bytes=0',
                '--input-ipc-server=' + self.socket_path,
                '--osd-level=0',
                '--force-rgba-osd-rendering=yes',
                '--script=' + str(Path(__file__).with_name('channelbox-overlay.lua')),
                '--script=' + str(Path(__file__).resolve().parents[1] / 'app/device/channelbox-guide.lua'),
                '--script-opts=channelbox-overlay-state=' + str(self.overlay_path),
                '--slang=eng,en']
        if not self.config.get('subtitles'): args.append('--sid=no')
        drm_mode = self.config.get('drm_mode', '1920x1080@60')
        if drm_mode: args.append('--drm-mode=' + str(drm_mode))
        if self.config.get('audio_device'): args.append('--audio-device=' + self.config['audio_device'])
        if self.config.get('drm_device'): args.append('--drm-device=' + self.config['drm_device'])
        if self.config.get('decoder'): args.append('--vd=' + self.config['decoder'])
        env = {**os.environ, 'MALLOC_ARENA_MAX': '2', 'MALLOC_TRIM_THRESHOLD_': '131072'}
        self.process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
        important = re.compile(r'hwdec|v4l2|drmprime|egl|dmabuf|error|fail|could not|unable|timeout|vo/|ao/|ffmpeg|lua|overlay|script|osd|bitmap|surface', re.I)
        def consume(child):
            stream = child.stdout if child.stdout is not None else child.stderr
            if stream is None: return
            for line in stream:
                line = re.sub(r'https?://\S+', '[stream]', line.strip())[:500]
                if line:
                    self.logs.append(line)
                    if important.search(line):
                        now = time.monotonic()
                        if now - self._recent_logs.get(line, 0) >= 10:
                            self._recent_logs[line] = now
                            if len(self._recent_logs) > 64: self._recent_logs.clear()
                            log('mpv: ' + line)
        threading.Thread(target=consume, args=(self.process,), daemon=True).start()
        # A socket can exist before DRM and scripts finish starting. Query the
        # actual player instead of launching a second mpv just for its version.
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if self.process.poll() is not None: break
            if Path(self.socket_path).exists():
                try:
                    version = self.command(['get_property', 'mpv-version'])
                    match = re.search(r'\bmpv\s+v?(\d+)\.(\d+)', str(version))
                    self.modern = not match or int(match[1]) > 0 or int(match[2]) >= 38
                    log(f'mpv started ({version}, hwdec={self.config.get("hwdec", "auto-safe")})')
                    return True
                except (OSError, RuntimeError):
                    pass
            time.sleep(.1)
        reason = ' | '.join(self.logs)[-1200:] or 'mpv could not open the HDMI display/DRM device. Check the service journal.'
        self.close(); raise RuntimeError(reason)
    def command(self, command):
        with self._lock:
            self.serial += 1
            ident = self.serial
            if self._sock is None:
                sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                sock.settimeout(2)
                sock.connect(self.socket_path)
                self._sock = sock
                self._buf = b''
            try:
                self._sock.settimeout(2)
                self._sock.sendall((json.dumps({'command': command, 'request_id': ident}) + '\n').encode())
                while len(self._buf) < 65536:
                    while b'\n' in self._buf:
                        line, self._buf = self._buf.split(b'\n', 1)
                        if not line: continue
                        value = json.loads(line)
                        if value.get('request_id') == ident:
                            if value.get('error') not in (None, 'success'): raise RuntimeError('mpv: ' + value['error'])
                            return value.get('data')
                    chunk = self._sock.recv(8192)
                    if not chunk: raise RuntimeError('mpv disconnected')
                    self._buf += chunk
                raise RuntimeError('mpv response was too large')
            except Exception as error:
                if not (isinstance(error, RuntimeError) and str(error).startswith('mpv: ')):
                    self._close_sock()
                raise

class TuningDisplay:
    """Dial state rendered locally, independently of video loading and IPC."""
    def __init__(self, filename=None):
        self.filename = filename
        self.feedback = {'power': False, 'channel': 1, 'title': 'Loading...'}
        self.channels = {}
        self.generation = 0
        self.dial_generation = 0
        self.loading = False
        self.splash = ''
        self.wifi = {}
        self.network_hint = ''
        self.lock = threading.RLock()

    def _write_display_locked(self):
        if self.filename is None:
            return
        self.filename.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.filename.with_suffix('.tmp')
        temporary.write_text(json.dumps({
            'generation': self.generation,
            'power': bool(self.feedback.get('power')),
            'loading': self.loading,
            'splash': self.splash,
            'channel': int(self.feedback.get('channel', 1)),
            'title': str(self.feedback.get('title') or 'Loading...'),
            'wifi': self.wifi,
            'networkHint': self.network_hint,
            'ass': tuning_osd(self.feedback),
        }), encoding='utf-8')
        temporary.replace(self.filename)

    def set_wifi(self, wifi_overlay, network_hint=''):
        with self.lock:
            wifi_overlay = dict(wifi_overlay or {})
            network_hint = str(network_hint or '')
            if wifi_overlay == self.wifi and network_hint == self.network_hint:
                return False
            self.wifi = wifi_overlay
            self.network_hint = network_hint
            self.generation += 1
            self._write_display_locked()
            return True

    def set_system_splash(self, splash):
        with self.lock:
            self.splash = str(splash)
            self.loading = True
            self.generation += 1
            self.dial_generation += 1
            self._write_display_locked()

    def update(self, feedback, loading, splash=None):
        with self.lock:
            feedback = dict(feedback)
            power = bool(feedback.get('power'))
            if splash in ('shutdown', 'reboot'):
                next_splash = str(splash)
            elif splash is None and self.splash in ('shutdown', 'reboot'):
                next_splash = self.splash
            elif not (loading and power):
                next_splash = ''
            elif splash is None:
                next_splash = self.splash
            else:
                next_splash = str(splash)
            changed = feedback != self.feedback
            if not changed and loading == self.loading and next_splash == self.splash:
                return
            if changed or next_splash != self.splash:
                self.generation += 1
                self.dial_generation += 1
            elif loading and not self.loading:
                self.dial_generation += 1
            self.feedback = feedback
            self.loading = loading
            self.splash = next_splash
            self._write_display_locked()

    def preview(self, action):
        with self.lock:
            feedback = dict(self.feedback)
            if action in ('up', 'down') and feedback.get('power'):
                channel = (int(feedback['channel']) - 1 + (1 if action == 'up' else -1)) % 200 + 1
                program = self.channels.get(channel, {})
                title = program.get('title', 'Loading...')
                if program.get('endsAt') and time.time() * 1000 >= program['endsAt']:
                    title = 'Loading...'
                feedback.update(channel=channel, title=title, digits='', splash='')
                self.update(feedback, True, splash='')
                return {'action': 'tune', 'channel': channel}
            if action == 'power':
                if not feedback.get('power'):
                    channel = int(feedback.get('channel', 1))
                    program = self.channels.get(channel, {})
                    title = program.get('title', 'Resuming...')
                    if program.get('endsAt') and time.time() * 1000 >= program['endsAt']:
                        title = 'Resuming...'
                    feedback.update(power=True, title=title, digits='', splash='')
                    self.update(feedback, True, splash='boot')
                else:
                    feedback.update(power=False, digits='', splash='')
                    self.update(feedback, False, splash='')
                return {'action': 'power'}
            if action == 'new-lineup':
                feedback.update(power=True, channel=1, title='Building fresh lineup...', digits='', splash='fresh')
                self.update(feedback, True, splash='fresh')
                return {'action': 'new-lineup'}
            if action == 'guide':
                feedback.update(power=True, channel=42, title='TV GUIDE', digits='', splash='')
                self.update(feedback, True, splash='')
                return {'action': 'guide'}
            return {'action': action}

class Agent:
    def __init__(self, config, player=None, guide_stream=None, wifi_status_path=WIFI_STATUS_PATH):
        self.config = config
        self.base = server_url(config['server'])
        self.token = config['token']
        self.port = int(config.get('port', 8778))
        self.hosts = local_hosts(self.base)
        self._hosts_checked_at = 0.0
        self.wifi_status_path = Path(wifi_status_path)
        self.media_count = None
        self.desired_mode = ''
        self.wifi_dismissed_at = 0.0
        self.player = player or Mpv(config)
        if guide_stream is not None:
            self.guide_stream = guide_stream
        elif GuideStreamServer is not None and GuideStreamServer.available():
            self.guide_stream = GuideStreamServer()
        else:
            self.guide_stream = None
        self.revision = None
        self.play_id = None
        self.overlay_revision = None
        self.loaded_at = 0
        self.progress_at = 0
        self.last_position = None
        self.next_health_check = 0
        self.error = ''
        self.connection_error = ''
        self.connected = False
        self.stopping = threading.Event()
        self.buttons = []
        self.controls = queue.Queue()
        self.selection_lock = threading.RLock()
        self.control_serial = 0
        self.control_ack = 0
        self.instruction_sequence = -1
        self.instruction_session = None
        self.selection_changed_at = 0
        self.display = TuningDisplay(getattr(self.player, 'overlay_path', None))
        self.desired = None
        self.error_revision = None
        self.player_generation = 0
        self.playing_revision = None
        self.seek_issued = False
        self.in_guide = False
        self._guide_mode = None
        self._volume = 100
        self._subtitles = False
        self._power_action_pending = False
        self.rapid_flip = False
        self._last_overlay_state = (0, 0, False, '')
        self._loading_active = False
        self.wake_playback = threading.Event()
        self._decoder_cache = (None, None, '? / ?')
        parsed_base = urllib.parse.urlsplit(self.base)
        self._api_host = parsed_base.hostname or '127.0.0.1'
        self._api_port = parsed_base.port or 8779
        self._http_local = threading.local()
        try: self.boot_id = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        except OSError: self.boot_id = None
        self.boot_registered = False
        self.ir = IrWorker(self.send_ir)
    @property
    def display_ready(self):
        process = getattr(self.player, 'process', None)
        return bool(process and process.poll() is None and self.revision is not None and not self.error)
    def api(self, path, data=None, timeout=4):
        headers = {'Accept': 'application/json', 'Connection': 'keep-alive'}
        if self.token: headers['Authorization'] = 'Bearer ' + self.token
        payload = None if data is None else json.dumps(data).encode()
        if payload is not None: headers['Content-Type'] = 'application/json'
        method = 'GET' if payload is None else 'POST'
        for attempt in range(2):
            conn = getattr(self._http_local, 'conn', None)
            reused = conn is not None
            if conn is None:
                conn = http.client.HTTPConnection(self._api_host, self._api_port, timeout=timeout)
                self._http_local.conn = conn
            else:
                conn.timeout = timeout
                if conn.sock is not None:
                    try: conn.sock.settimeout(timeout)
                    except OSError: pass
            try:
                conn.request(method, path, body=payload, headers=headers)
                resp = conn.getresponse()
                body = resp.read(MAX_BODY)
                if resp.getheader('Connection', '').lower() == 'close':
                    conn.close()
                    self._http_local.conn = None
                if resp.status >= 400:
                    raise urllib.error.HTTPError(self.base + path, resp.status, resp.reason, resp.headers, None)
                return json.loads(body.decode())
            except TimeoutError:
                conn.close(); self._http_local.conn = None
                raise
            except (http.client.HTTPException, ConnectionResetError, BrokenPipeError, OSError) as error:
                conn.close(); self._http_local.conn = None
                if isinstance(error, urllib.error.HTTPError) or not reused or attempt == 1:
                    raise
    def update_wifi_status(self):
        try:
            raw = self.wifi_status_path.read_text(encoding='utf-8')
            data = json.loads(raw)
        except (OSError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        mode = str(data.get('mode') or '')
        host = socket.gethostname().strip().lower().rstrip('.') or 'channelbox'
        default_local_url = f'http://{host}.local:{self.port}'
        local_url = str(data.get('localUrl') or '')
        ip_url = str(data.get('ipUrl') or '')
        network_hint = ' · '.join(part for part in (local_url or default_local_url, ip_url) if part)
        playing_media = self.desired_mode == 'play' and (self.media_count or 0) > 0
        overlay = {}
        if mode == 'connecting' or (mode == 'ap' and not playing_media):
            overlay = {
                'mode': mode,
                'apSsid': str(data.get('apSsid') or 'ChannelBox-Setup'),
                'apIp': str(data.get('apIp') or '10.42.0.1'),
                'localUrl': local_url or default_local_url,
                'targetSsid': str(data.get('targetSsid') or ''),
                'error': str(data.get('error') or ''),
            }
        elif mode == 'connected':
            connected_at = float(data.get('connectedAt') or 0)
            if not playing_media and data.get('fromSetup') and connected_at > self.wifi_dismissed_at and (time.time() - connected_at) < 60:
                overlay = {
                    'mode': 'connected',
                    'ssid': str(data.get('ssid') or 'Wi-Fi'),
                    'ipUrl': ip_url,
                    'localUrl': local_url or default_local_url,
                }
        elif mode == 'timeout' and not playing_media:
            overlay = {'mode': 'timeout'}
        if not overlay and mode != 'usb' and self.media_count == 0 and self.desired_mode != 'guide':
            overlay = {
                'mode': 'media',
                'ssid': str(data.get('ssid') or ''),
                'ipUrl': ip_url,
                'localUrl': local_url or default_local_url,
            }
        if self.display.set_wifi(overlay, network_hint):
            self.wake_playback.set()

    def control(self, action):
        self.wifi_dismissed_at = time.time()
        with self.selection_lock:
            self.control_serial += 1
            intent = self.display.preview(action)
            intent['serial'] = self.control_serial
            now = time.monotonic()
            self.rapid_flip = (now - self.selection_changed_at) < 1.2
            self.selection_changed_at = now
            self.controls.put(intent)
        self.update_wifi_status()
        self.wake_playback.set()

    def accept_instruction(self, desired, acknowledged=None):
        should_refresh_wifi = False
        with self.selection_lock:
            if acknowledged is not None:
                self.control_ack = max(self.control_ack, acknowledged)
            if self.control_ack < self.control_serial:
                return
            session = desired.get('session')
            sequence = desired.get('sequence', -1)
            if session == self.instruction_session and sequence < self.instruction_sequence:
                return
            prev_media = self.media_count
            prev_mode = self.desired_mode
            self.instruction_session = session
            self.instruction_sequence = sequence
            self.desired_mode = str(desired.get('mode') or '')
            if 'mediaCount' in desired and desired.get('mediaCount') is not None:
                self.media_count = int(desired['mediaCount'])
            feedback = desired.get('feedback')
            if feedback is None:
                # Support a receiver-first upgrade from the original server.
                match = re.match(r'CH\s+(\d+)\s*\n(.*)', desired.get('overlay', ''), re.S)
                feedback = {'power': desired['mode'] != 'standby',
                            'channel': int(match[1]) if match else 1,
                            'title': match[2] if match else 'Loading...'}
                desired = {**desired, 'feedback': feedback}
            if any(feedback.get(key) != self.display.feedback.get(key) for key in ('channel', 'power')):
                now = time.monotonic()
                self.rapid_flip = (now - self.selection_changed_at) < 1.2
                self.selection_changed_at = now
                self.wifi_dismissed_at = time.time()
            self.desired = desired
            prev_power = bool(self.display.feedback.get('power'))
            new_power = bool(feedback.get('power'))
            loading = desired['mode'] in ('loading', 'empty') or (
                desired['mode'] == 'play' and self.playing_revision != desired['revision'])
            if not new_power or not loading:
                splash = ''
            elif feedback.get('splash') == 'fresh':
                splash = 'fresh'
            elif not prev_power:
                splash = 'boot'
            else:
                splash = None
            self.display.update(feedback, loading, splash=splash)
            self.wake_playback.set()
            should_refresh_wifi = (self.media_count, self.desired_mode) != (prev_media, prev_mode)
        if should_refresh_wifi:
            self.update_wifi_status()

    def send_ir(self, frame):
        result = self.api('/api/device/ir', frame)
        if result.get('instruction'):
            self.accept_instruction(result['instruction'])

    def control_worker(self):
        while not self.stopping.is_set():
            try: intent = self.controls.get(timeout=.2)
            except queue.Empty: continue
            batch = [intent]
            while True:
                try: batch.append(self.controls.get_nowait())
                except queue.Empty: break
            for index, intent in enumerate(batch):
                if intent['action'] == 'tune' and index + 1 < len(batch) and batch[index + 1]['action'] == 'tune':
                    continue
                try:
                    payload = {key: value for key, value in intent.items() if key != 'serial'}
                    result = self.api('/api/device/control', payload)
                    if result.get('instruction'):
                        self.accept_instruction(result['instruction'], intent['serial'])
                    else:
                        with self.selection_lock: self.control_ack = max(self.control_ack, intent['serial'])
                except Exception as error:
                    with self.selection_lock: self.control_ack = max(self.control_ack, intent['serial'])
                    print('Button action failed: ' + str(error), flush=True)
    def _clear_guide(self, stop_stream=True):
        if not self.in_guide:
            return
        if self._guide_mode == 'stream':
            if self.guide_stream is not None:
                self.guide_stream.deactivate()
            if stop_stream:
                self.player.command(['stop'])
        else:
            self.player.command(['script-message', 'channelbox-guide', ''])
        self.in_guide = False
        self._guide_mode = None

    def request_system_power(self, action):
        if action not in ('poweroff', 'reboot') or self._power_action_pending:
            return
        self._power_action_pending = True
        splash = 'shutdown' if action == 'poweroff' else 'reboot'
        log(f'System {action} requested via physical control')
        self.display.set_system_splash(splash)
        self.wake_playback.set()
        try:
            self.player.command(['stop'])
            self.player.command(['script-message', 'channelbox-overlay-refresh'])
        except Exception:
            pass
        try:
            subprocess.run(['sudo', '-n', POWER_HELPER, action], timeout=10, check=False)
        except Exception as error:
            log('Power helper failed: ' + str(error))

    def apply(self, desired):
        self.play_id = desired.get('playId')
        if self.player.ensure():
            self.revision = self.overlay_revision = None
            if self.guide_stream is not None:
                self.guide_stream.deactivate()
            self.in_guide = False
            self._guide_mode = None
            self._volume = 100
            self._subtitles = False
            self._last_overlay_state = (-1, -1, False, '')
            self._loading_active = False
            self.player_generation += 1
        system_action = desired.get('systemAction')
        if system_action in ('poweroff', 'reboot'):
            splash = 'shutdown' if system_action == 'poweroff' else 'reboot'
            if self.display.splash != splash:
                self.display.set_system_splash(splash)
                try:
                    self._clear_guide(stop_stream=False)
                    self.player.command(['stop'])
                except Exception:
                    pass
                self.player.command(['script-message', 'channelbox-overlay-refresh'])
            return
        with self.display.lock:
            overlay_state = (self.display.generation, self.display.dial_generation, self.display.loading, self.display.splash)
        if overlay_state != self._last_overlay_state:
            dial_changed = overlay_state[1:] != self._last_overlay_state[1:]
            if dial_changed and overlay_state[2]:
                self._clear_guide(stop_stream=True)
                if self._loading_active:
                    self.player.command(['stop'])
                    self._loading_active = False
                elif self.playing_revision is not None:
                    self.player.command(['set_property', 'pause', True])
            self.player.command(['script-message', 'channelbox-overlay-refresh'])
            self._last_overlay_state = overlay_state
        if self.desired is not None and desired.get('revision') != self.desired.get('revision'): return
        with self.selection_lock:
            if self.control_ack < self.control_serial: return
        self.connected = True
        settle = 0.45 if self.rapid_flip else 0.22
        if desired['mode'] == 'play' and self.revision != desired['revision'] and time.monotonic() - self.selection_changed_at < settle:
            return
        if self.revision != desired['revision']:
            if desired['mode'] == 'play':
                media = desired.get('mediaPath','')
                parsed = urllib.parse.urlsplit(media)
                if '\0' in media or not (media.startswith('/') or parsed.scheme=='http' and parsed.hostname=='127.0.0.1'):
                    raise ValueError('Expected a local file or local SMB helper URL')
                if 'feedback' in desired:
                    self.display.update(desired['feedback'], True)
                self._clear_guide(stop_stream=False)
                self.player.command(['stop'])
                if self._volume != 100:
                    self.player.command(['set_property', 'volume', 100])
                    self._volume = 100
                self.player.command(['script-message','channelbox-overlay-refresh'])
                with self.display.lock:
                    self._last_overlay_state = (self.display.generation, self.display.dial_generation, self.display.loading, self.display.splash)
                self.rapid_flip = False
                self._loading_active = True
                options = f"start={max(0,float(desired.get('position',0))):.3f}"
                command = ['loadfile',media,'replace']
                if getattr(self.player,'modern',False): command.append(-1)
                self.player.command(command+[options])
                self.player.command(['set_property', 'pause', False])
                self.loaded_at = self.progress_at = time.monotonic()
                self.last_position = None
                self.playing_revision = None
                self.seek_issued = False
            elif desired['mode'] == 'guide':
                guide = desired.get('guidePath','')
                if not guide.startswith('/') or '\0' in guide: raise ValueError('Invalid local guide file')
                music_path = desired.get('guideMusicPath')
                music_started_at = float(desired.get('guideMusicStartedAt') or 0)
                music_duration = float(desired.get('guideMusicDuration') or 0)
                if music_path:
                    if not isinstance(music_path, str) or '\0' in music_path or (os.name != 'nt' and not music_path.startswith('/')) or not Path(music_path).is_file():
                        music_path = None
                if self.guide_stream is not None:
                    self._loading_active = False
                    self.playing_revision = None
                    try:
                        url = self.guide_stream.activate(guide, music_path=music_path, music_started_at=music_started_at, music_duration=music_duration)
                    except TypeError:
                        try:
                            url = self.guide_stream.activate(guide, music_path=music_path)
                        except TypeError:
                            url = self.guide_stream.activate(guide)
                    audio_url = self.guide_stream.music_url() if music_path and hasattr(self.guide_stream, 'music_url') else None
                    audio_opt = f'audio-file={audio_url},aid=auto' if audio_url else 'aid=no'
                    opts = ('demuxer=rawvideo,demuxer-rawvideo-w=1280,demuxer-rawvideo-h=720,'
                            f'demuxer-rawvideo-mp-format=yuv420p,demuxer-rawvideo-fps=20,cache=yes,cache-secs=0.3,{audio_opt}')
                    command = ['loadfile', url, 'replace']
                    if getattr(self.player, 'modern', False): command.append(-1)
                    self.player.command(command + [opts])
                    self.player.command(['set_property', 'pause', False])
                    self.in_guide = True
                    self._guide_mode = 'stream'
                    self.display.update(desired['feedback'], False)
                else:
                    self._loading_active = False
                    if music_path:
                        offset = max(0.0, time.time() - music_started_at / 1000.0) % music_duration if (music_started_at > 0 and music_duration > 0.5) else 0.0
                        opt = f'loop-file=inf,vid=no,start={offset:.3f}' if offset > 0.5 else 'loop-file=inf,vid=no'
                        cmd = ['loadfile', music_path, 'replace']
                        if getattr(self.player, 'modern', False): cmd.append(-1)
                        self.player.command(cmd + [opt])
                    else:
                        self.player.command(['stop'])
                    self.player.command(['set_property', 'pause', False])
                    self.player.command(['script-message','channelbox-guide',guide])
                    self.in_guide = True
                    self._guide_mode = 'lua'
                    self.display.update(desired['feedback'],False)
            elif desired['mode'] == 'standby':
                self._loading_active = False
                self._clear_guide(stop_stream=False)
                self.player.command(['stop'])
                if self._volume != 100:
                    self.player.command(['set_property', 'volume', 100])
                    self._volume = 100
            else:
                self._clear_guide(stop_stream=True)
                # Retain the video surface under the persistent tuning layer.
                self.player.command(['set_property', 'pause', True])
                self.player.command(['script-message','channelbox-overlay-refresh'])
            self.revision = desired['revision']
        if desired.get('mode') == 'guide' and self.in_guide:
            raw_vol = desired.get('guideMusicVolume')
            if raw_vol is None:
                target_vol = 100
            else:
                try:
                    target_vol = max(0, min(100, int(round(float(raw_vol)))))
                except (TypeError, ValueError):
                    target_vol = 100
            if target_vol != self._volume:
                self.player.command(['set_property', 'volume', target_vol])
                self._volume = target_vol
        want_subs = bool(desired.get('subtitles', False))
        if want_subs != self._subtitles:
            self.player.command(['set_property', 'sid', 'auto' if want_subs else 'no'])
            self._subtitles = want_subs
        if desired['mode'] == 'play' and self.playing_revision != desired['revision']:
            position = optional_property(self.player, 'time-pos')
            loaded_path = optional_property(self.player, 'path')
            expected_path = desired.get('mediaPath')
            if isinstance(position, (int, float)) and loaded_path == expected_path:
                target=max(0,float(desired.get('position',0)))
                if not self.seek_issued and abs(position-target)>8.0:
                    self.seek_issued = True
                    self.player.command(['seek',target,'absolute+keyframes'])
                seeking = optional_property(self.player, 'seeking', False)
                core_idle = optional_property(self.player, 'core-idle', False)
                vo_configured = optional_property(self.player, 'vo-configured')
                if not seeking and not core_idle and vo_configured is not False:
                    self._loading_active = False
                    self.playing_revision = desired['revision']
                    with self.selection_lock:
                        if self.desired and self.desired['revision'] == desired['revision'] and self.control_ack == self.control_serial:
                            self.display.update(self.desired['feedback'], False)
                            self.player.command(['script-message', 'channelbox-overlay-refresh'])
                            with self.display.lock:
                                self._last_overlay_state = (self.display.generation, self.display.dial_generation, self.display.loading, self.display.splash)
        if 'feedback' not in desired and desired.get('overlayRevision') != self.overlay_revision:
            if desired.get('overlay'): self.player.command(['show-text', desired['overlay'], 2500])
            self.overlay_revision = desired.get('overlayRevision')
        if desired['mode'] == 'play' and time.monotonic() - self.loaded_at > 12 and time.monotonic() >= self.next_health_check:
            self.next_health_check = time.monotonic() + 1
            if optional_property(self.player, 'idle-active', False): raise RuntimeError('Playback ended unexpectedly; reconnecting.')
            if optional_property(self.player, 'vo-configured') is False: raise RuntimeError('Video output did not configure; restarting the player.')
            position = optional_property(self.player, 'time-pos')
            if isinstance(position, (int, float)):
                if self.last_position is None or abs(position - self.last_position) > .05:
                    self.last_position = position; self.progress_at = time.monotonic()
                elif time.monotonic() - self.progress_at > 45: raise RuntimeError('Video stalled; restarting the player.')
            elif time.monotonic() - self.loaded_at > 45:
                raise RuntimeError('Video has not started after 45 seconds; reconnecting.')
    def setup_buttons(self):
        if not self.config.get('buttons', False): return
        from gpiozero import Button
        # GPIO 3 (physical pin 5) wakes the Pi from halt; GPIO 17 (pin 11) kept for legacy wiring.
        for pin in (3, 17):
            try:
                power_button = Button(pin, pull_up=True, bounce_time=.035, hold_time=4, hold_repeat=False)
                held = [False]
                def on_press(flag=held):
                    flag[0] = False
                def on_hold(flag=held):
                    flag[0] = True
                    self.request_system_power('poweroff')
                def on_release(flag=held):
                    was_held = flag[0]
                    flag[0] = False
                    if not was_held:
                        self.control('power')
                power_button.when_pressed = on_press
                power_button.when_held = on_hold
                power_button.when_released = on_release
                self.buttons.append(power_button)
            except Exception as error:
                log(f'Power button setup skipped on GPIO {pin}: {error}')
        for pin, action in ((22, 'down'), (27, 'up')):
            try:
                button = Button(pin, pull_up=True, bounce_time=.035)
                button.when_pressed = lambda chosen=action: self.control(chosen)
                self.buttons.append(button)
            except Exception as error:
                log(f'Button setup skipped on GPIO {pin}: {error}')
    def playback_worker(self):
        timeout_since = None
        while not self.stopping.is_set():
            self.wake_playback.clear()
            desired = self.desired
            if desired:
                try:
                    self.apply(desired)
                    timeout_since = None
                    if self.desired and desired['revision'] == self.desired['revision']:
                        self.error = ''; self.error_revision = desired['revision']
                except TimeoutError:
                    # A busy SD card or decoder can delay IPC without killing
                    # the player. Retain its surface and give it time to recover.
                    if timeout_since is None: timeout_since = time.monotonic()
                    if time.monotonic() - timeout_since >= 15:
                        self.error = 'mpv has not responded for 15 seconds; restarting the player.'
                        self.error_revision = desired['revision']
                        log(self.error)
                        self.player.close(); self.revision = None; timeout_since = None
                    self.stopping.wait(.5)
                except Exception as error:
                    timeout_since = None
                    if self.desired and desired['revision'] == self.desired['revision']:
                        self.error = re.sub(r'https?://\S+', '[server]', str(error))[:1400]
                        self.error_revision = desired['revision']; log(self.error)
                    self.player.close(); self.revision = None
                    self.stopping.wait(1)
            fast_poll = bool(
                (desired and desired.get('mode') == 'play' and self.playing_revision != desired.get('revision'))
                or self.display.loading
                or self.control_ack < self.control_serial
            )
            self.wake_playback.wait(.05 if fast_poll else .5)
    def report_worker(self):
        next_report = 0
        next_dial_refresh = 0
        while not self.stopping.is_set():
            self.update_wifi_status()
            now = time.monotonic()
            if now >= next_report:
                cache_key = (self.player_generation, self.playing_revision)
                if cache_key != self._decoder_cache[:2]:
                    if self.playing_revision is not None and (self.desired or {}).get('mode') == 'play':
                        try:
                            codec = optional_property(self.player, 'video-codec', '?')
                            hwdec = optional_property(self.player, 'hwdec-current', '?')
                        except (OSError, RuntimeError):
                            codec, hwdec = '?', '?'
                        decoder = f'{codec} / {hwdec}'
                        if codec != '?' and hwdec != '?':
                            self._decoder_cache = (self.player_generation, self.playing_revision, decoder)
                            log(f'Playback active: {decoder}')
                    elif (self.desired or {}).get('mode') != 'play':
                        self._decoder_cache = (self.player_generation, self.playing_revision, 'Idle')
                cpu_temp_c, wifi_dbm = read_system_health()
                try:
                    self.api('/api/device/report', {
                        'playId': (self.desired or {}).get('playId'), 'connected': self.connected,
                        'error': self.error if self.error_revision == (self.desired or {}).get('revision') else '',
                        'ir': self.ir.status(), 'version': CLIENT_VERSION,
                        'decoder': self._decoder_cache[2],
                        'cpuTempC': cpu_temp_c,
                        'wifiSignalDbm': wifi_dbm,
                    })
                except (OSError, ValueError, RuntimeError):
                    pass
                next_report = time.monotonic() + 3
            if now >= next_dial_refresh:
                try:
                    dial = self.api('/api/device/dial')
                    with self.display.lock:
                        self.display.channels = {item['channel']: item for item in dial['channels']}
                except (OSError, ValueError, KeyError):
                    pass
                next_dial_refresh = time.monotonic() + 15
            self.stopping.wait(1)

    def poll_instruction(self):
        try:
            if self.boot_id and not self.boot_registered:
                self.api('/api/device/boot', {'bootId': self.boot_id}); self.boot_registered = True
            if self.connected and self.instruction_session is not None and self.instruction_sequence >= 0:
                path = f'/api/device/state?session={urllib.parse.quote(str(self.instruction_session))}&since={self.instruction_sequence}&wait=4000'
                desired = self.api(path, timeout=7)
            else:
                desired = self.api('/api/device/state')
            self.ir.configure(desired.get('ir', {}))
            self.accept_instruction(desired); self.connected = True; self.connection_error = ''
        except Exception as error:
            self.connection_error = re.sub(r'https?://\S+', '[server]', str(error))[:1400]
            # An API delay does not invalidate the file already loaded in mpv.
            self.connected = False

    def run(self):
        self.setup_buttons()
        self.ir.start()
        web = ThreadingHTTPServer(('0.0.0.0', self.port), handler_for(self))
        threading.Thread(target=web.serve_forever, daemon=True).start()
        for target in (self.control_worker, self.playback_worker, self.report_worker):
            threading.Thread(target=target, daemon=True).start()
        log(f'ChannelBox {CLIENT_VERSION} receiver ready. Phone controls: http://{socket.gethostname()}.local:{self.port}')
        previous_error = None
        try:
            while not self.stopping.is_set():
                self.poll_instruction()
                message = self.error or self.connection_error
                if message != previous_error:
                    if message: log(message)
                    previous_error = message
                self.stopping.wait(.02 if self.connected else .5)
        finally:
            self.wake_playback.set()
            if self.guide_stream is not None: self.guide_stream.close()
            web.shutdown(); web.server_close(); self.player.close(); self.ir.close()
            for button in self.buttons: button.close()

def tuning_osd(feedback):
    def safe(text): return str(text).replace('\\', '/').replace('{','(').replace('}',')').replace('\n',' ')
    digits = feedback.get('digits')
    if digits:
        digits_str = str(digits)
        slots = 2 if digits_str[0] in '3456789' else 3
        number = safe(digits_str) + '_' * max(0, slots - len(digits_str))
    else:
        number = f"{int(feedback.get('channel',1)):03d}"
    title = '\\N'.join(textwrap.wrap(safe(feedback.get('title') or 'Loading...'), 56)[:2])
    return (r'{\an9\pos(1240,28)\fs84\bord4\shad2\c&HAAFFCC&}' + number + '\n' +
            r'{\an7\pos(36,36)\clip(24,20,1000,150)\fs30\bord3\shad2\c&HFFFFFF&}' + title)

def handler_for(agent):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.0'
        def log_message(self, *args): pass
        def send_bytes(self, status, data, content_type='application/json'):
            self.send_response(status); self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(data))); self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff'); self.end_headers(); self.wfile.write(data)
        def allowed(self):
            try: hostname = urllib.parse.urlsplit('http://' + self.headers.get('Host', '')).hostname
            except ValueError: return False
            if hostname is None: return False
            host = hostname.lower()
            if host in agent.hosts: return True
            if time.monotonic() - getattr(agent, '_hosts_checked_at', 0.0) >= 2.0:
                agent._hosts_checked_at = time.monotonic()
                agent.hosts = local_hosts(agent.base)
            return host in agent.hosts
        def do_GET(self): self.safe_dispatch()
        def do_POST(self): self.safe_dispatch()
        def safe_dispatch(self):
            try:self.dispatch()
            except (BrokenPipeError,ConnectionResetError):self.close_connection=True
        def dispatch(self):
            if not self.allowed(): self.send_bytes(421, b'{"error":"Use the Pi hostname or LAN IP."}'); return
            path = urllib.parse.urlsplit(self.path).path
            if path == '/agent/status' and self.command == 'GET':
                self.send_bytes(200, json.dumps({'version': CLIENT_VERSION, 'server': agent.base, 'connected': agent.connected, 'displayReady':agent.display_ready, 'error': agent.error or getattr(agent,'connection_error',''), 'buttons': bool(agent.config.get('buttons')), 'standalone':True}).encode()); return
            if path not in ('/', '/remote', '/app.js', '/storage.js', '/style.css') and not (path.startswith('/api/') and not path.startswith('/api/device/')):
                self.send_bytes(404, b'{"error":"Not found."}'); return
            if self.command == 'POST':
                origin = self.headers.get('Origin')
                if origin and origin != 'http://' + self.headers.get('Host', ''):
                    self.send_bytes(403, b'{"error":"Origin rejected."}'); return
            limit = MAX_UPLOAD_BODY if path == '/api/guide-music' else MAX_BODY
            try: length = int(self.headers.get('Content-Length', '0'))
            except ValueError: length = limit + 1
            if length < 0 or length > limit:
                self.send_bytes(413, b'{"error":"Request too large."}'); return
            payload = self.rfile.read(length) if self.command == 'POST' else None
            headers = {'Accept': self.headers.get('Accept', '*/*'), 'X-ChannelBox-Phone':'1'}
            if self.headers.get('Cookie'): headers['Cookie'] = self.headers['Cookie']
            if self.headers.get('X-ChannelBox-Filename'): headers['X-ChannelBox-Filename'] = self.headers['X-ChannelBox-Filename']
            if payload is not None:
                headers['Content-Type'] = self.headers.get('Content-Type', 'application/json')
                headers['Origin'] = agent.base
            try:
                request = urllib.request.Request(agent.base + self.path, data=payload, headers=headers, method=self.command)
                try: upstream = OPENER.open(request, timeout=30 if path in ('/api/guide-music', '/api/tailscale/connect', '/api/tailscale/disconnect') else (25 if path in ('/api/update/check', '/api/update/install') else 15))
                except urllib.error.HTTPError as error: upstream = error
                with upstream:
                    body = upstream.read(32 * 1024 * 1024 + 1)
                    if len(body) > 32 * 1024 * 1024: raise ValueError('Server response too large')
                    self.send_response(upstream.status)
                    self.send_header('Cache-Control', 'no-store')
                    for key in ('Content-Type', 'Set-Cookie', 'Content-Security-Policy', 'Referrer-Policy', 'X-Content-Type-Options'):
                        if upstream.headers.get(key): self.send_header(key, upstream.headers[key])
                    self.send_header('Content-Length', str(len(body))); self.send_header('Cache-Control', 'no-store')
                    self.end_headers(); self.wfile.write(body)
            except (BrokenPipeError,ConnectionResetError):
                self.close_connection=True
            except (OSError, urllib.error.URLError, ValueError):
                message = ('<!doctype html><meta name="viewport" content="width=device-width"><h1>ChannelBox server unavailable</h1><p>Check the channelbox service on this Pi.</p><p>Server: '
                           + html.escape(agent.base) + '</p><p><a href="/agent/status">Receiver status</a></p>')
                self.send_bytes(502, message.encode(), 'text/html; charset=utf-8')
    return Handler

def main():
    parser = argparse.ArgumentParser(); parser.add_argument('--config', default='/etc/channelbox-client/config.json')
    parser.add_argument('--version', action='version', version=CLIENT_VERSION)
    args = parser.parse_args()
    config = json.loads(Path(args.config).read_text())
    agent = Agent(config)
    for sig in (signal.SIGINT, signal.SIGTERM): signal.signal(sig, lambda *_: (agent.stopping.set(), agent.wake_playback.set()))
    agent.run()

if __name__ == '__main__': main()
