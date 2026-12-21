#!/usr/bin/env python3
"""Privileged helper for managing optional Tailscale remote access on ChannelBox."""
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import time

RUNTIME_DIR = Path('/run/channelbox-tailscale')
AUTH_URL_RE = re.compile(r'https://login\.tailscale\.com/\S+')
MAX_STDIN_BYTES = 16 * 1024
MAX_AUTH_KEY_LEN = 256


def _redact(text, secret=''):
    value = str(text or '')
    if secret:
        value = value.replace(secret, '[redacted]')
    return value.strip()[:1000]


def validate_auth_key(value):
    key = str(value or '').strip()
    if not key:
        return ''
    if len(key) > MAX_AUTH_KEY_LEN or any(ord(ch) <= 32 or ord(ch) == 127 for ch in key) or not key.startswith('tskey-'):
        raise ValueError('Enter a valid Tailscale auth key starting with tskey-.')
    return key


def safe_hostname(hostname_fn=socket.gethostname):
    raw = str(hostname_fn() or '').strip().lower()
    cleaned = re.sub(r'[^a-z0-9-]', '-', raw).strip('-')
    return cleaned or 'channelbox'


def _ensure_runtime_dir(runtime_dir):
    path = Path(runtime_dir)
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


def _read_fallback_auth_url(runtime_dir):
    log_path = Path(runtime_dir) / 'up.log'
    try:
        text = log_path.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return ''
    match = AUTH_URL_RE.search(text)
    return match.group(0) if match else ''


def parse_status(raw_json, installed=True, version='', fallback_auth_url=''):
    data = json.loads(raw_json) if isinstance(raw_json, str) else dict(raw_json or {})
    state = str(data.get('BackendState') or 'Unknown')
    self_node = data.get('Self') or {}
    ips = [
        ip for ip in (self_node.get('TailscaleIPs') or [])
        if isinstance(ip, str) and ':' not in ip
    ]
    ip = ips[0] if ips else ''
    hostname = str(self_node.get('HostName') or '')
    dns_name = str(self_node.get('DNSName') or '').rstrip('.')
    tailnet = str((data.get('CurrentTailnet') or {}).get('Name') or '')
    auth_url = str(data.get('AuthURL') or fallback_auth_url or '')
    connected = bool(state == 'Running' and ip)
    return {
        'ok': True,
        'supported': True,
        'installed': bool(installed),
        'state': state,
        'connected': connected,
        'ip': ip,
        'hostname': hostname,
        'dnsName': dns_name,
        'tailnet': tailnet,
        'authUrl': '' if connected else auth_url,
        'version': str(version or ''),
    }


def _tailscale_version(tailscale_bin, runner):
    try:
        proc = runner([tailscale_bin, 'version'], capture_output=True, text=True, check=False, timeout=4)
        if getattr(proc, 'returncode', 1) == 0:
            lines = (getattr(proc, 'stdout', '') or '').splitlines()
            return lines[0].strip() if lines else ''
    except (OSError, subprocess.SubprocessError):
        pass
    return ''


def _not_installed_status():
    return {
        'ok': True,
        'supported': True,
        'installed': False,
        'state': 'not_installed',
        'connected': False,
        'ip': '',
        'hostname': '',
        'dnsName': '',
        'tailnet': '',
        'authUrl': '',
        'version': '',
    }


def _stopped_status(version=''):
    return {
        'ok': True,
        'supported': True,
        'installed': True,
        'state': 'stopped',
        'connected': False,
        'ip': '',
        'hostname': '',
        'dnsName': '',
        'tailnet': '',
        'authUrl': '',
        'version': str(version or ''),
    }


def get_status(runner=subprocess.run, which=shutil.which, runtime_dir=RUNTIME_DIR):
    tailscale_bin = which('tailscale')
    if not tailscale_bin:
        return _not_installed_status()
    version = _tailscale_version(tailscale_bin, runner)
    try:
        proc = runner(
            [tailscale_bin, 'status', '--json'],
            capture_output=True,
            text=True,
            check=False,
            timeout=6,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f'Could not check Tailscale status: {exc}') from exc

    stdout = getattr(proc, 'stdout', '') or ''
    stderr = getattr(proc, 'stderr', '') or ''
    rc = getattr(proc, 'returncode', 1)
    if rc != 0:
        combined = f'{stderr}\n{stdout}'.lower()
        if any(token in combined for token in ('stopped', 'failed to connect', 'no such file', 'connection refused', 'logged out')):
            return _stopped_status(version)
        if not stdout.strip():
            raise RuntimeError(_redact(stderr or f'tailscale status exited with code {rc}'))

    fallback_url = ''
    try:
        parsed = json.loads(stdout)
    except ValueError as exc:
        lower = f'{stderr}\n{stdout}'.lower()
        if any(token in lower for token in ('stopped', 'failed to connect', 'logged out')):
            return _stopped_status(version)
        raise RuntimeError('Tailscale returned invalid status output.') from exc

    if str(parsed.get('BackendState') or '') == 'NeedsLogin' and not parsed.get('AuthURL'):
        fallback_url = _read_fallback_auth_url(runtime_dir)
    return parse_status(parsed, installed=True, version=version, fallback_auth_url=fallback_url)


def _stop_pending_up(runner):
    try:
        runner(['pkill', '-f', '^tailscale up '], capture_output=True, text=True, check=False, timeout=5)
    except (OSError, subprocess.SubprocessError):
        pass


def connect(
    auth_key='',
    runner=subprocess.run,
    popen=subprocess.Popen,
    which=shutil.which,
    runtime_dir=RUNTIME_DIR,
    hostname_fn=socket.gethostname,
    sleep_fn=time.sleep,
):
    tailscale_bin = which('tailscale')
    if not tailscale_bin:
        raise RuntimeError('Tailscale is not installed. Run the ChannelBox installer or update first.')

    key = validate_auth_key(auth_key)
    try:
        runner(['systemctl', 'start', 'tailscaled'], capture_output=True, text=True, check=False, timeout=10)
    except (OSError, subprocess.SubprocessError):
        pass

    host = safe_hostname(hostname_fn)
    rt_dir = _ensure_runtime_dir(runtime_dir)
    _stop_pending_up(runner)

    if key:
        key_path = rt_dir / f'authkey-{os.getpid()}.tmp'
        try:
            fd = os.open(str(key_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                handle.write(key + '\n')
            proc = runner(
                [
                    tailscale_bin,
                    'up',
                    '--accept-dns=false',
                    f'--hostname={host}',
                    f'--auth-key=file:{key_path}',
                    '--timeout=25s',
                ],
                capture_output=True,
                text=True,
                check=False,
                timeout=28,
            )
            if getattr(proc, 'returncode', 1) != 0:
                detail = _redact(getattr(proc, 'stderr', '') or getattr(proc, 'stdout', ''), key)
                raise RuntimeError(detail or 'Tailscale sign-in with auth key failed.')
        finally:
            try:
                key_path.unlink()
            except OSError:
                pass
        return get_status(runner=runner, which=which, runtime_dir=rt_dir)

    log_path = rt_dir / 'up.log'
    try:
        log_path.unlink()
    except OSError:
        pass

    log_fd = os.open(str(log_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        log_handle = os.fdopen(log_fd, 'w', encoding='utf-8')
    except Exception:
        os.close(log_fd)
        raise
    try:
        popen(
            [tailscale_bin, 'up', '--accept-dns=false', f'--hostname={host}'],
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
        )
    finally:
        log_handle.close()

    last = _stopped_status()
    for _ in range(16):
        sleep_fn(0.5)
        try:
            last = get_status(runner=runner, which=which, runtime_dir=rt_dir)
        except RuntimeError:
            continue
        if last.get('connected') or last.get('authUrl'):
            return last
    return last


def disconnect(runner=subprocess.run, which=shutil.which, runtime_dir=RUNTIME_DIR):
    tailscale_bin = which('tailscale')
    if not tailscale_bin:
        return _not_installed_status()

    _stop_pending_up(runner)
    try:
        (Path(runtime_dir) / 'up.log').unlink()
    except OSError:
        pass

    try:
        proc = runner([tailscale_bin, 'logout'], capture_output=True, text=True, check=False, timeout=15)
        if getattr(proc, 'returncode', 1) != 0:
            runner([tailscale_bin, 'down'], capture_output=True, text=True, check=False, timeout=10)
    except (OSError, subprocess.SubprocessError):
        try:
            runner([tailscale_bin, 'down'], capture_output=True, text=True, check=False, timeout=10)
        except (OSError, subprocess.SubprocessError):
            pass

    return get_status(runner=runner, which=which, runtime_dir=runtime_dir)


def main():
    auth_key = ''
    try:
        raw = sys.stdin.buffer.read(MAX_STDIN_BYTES + 1)
        if len(raw) > MAX_STDIN_BYTES:
            raise ValueError('Request payload is too large.')
        payload = json.loads(raw.decode('utf-8') or '{}')
        if not isinstance(payload, dict):
            raise ValueError('Request payload must be a JSON object.')
        action = payload.get('action')
        if action == 'status':
            result = get_status()
        elif action == 'connect':
            auth_key = str(payload.get('authKey') or '').strip()
            result = connect(auth_key=auth_key)
        elif action == 'disconnect':
            result = disconnect()
        else:
            raise ValueError(f'Unsupported Tailscale action: {action}')
        print(json.dumps(result), flush=True)
        return 0
    except Exception as exc:
        print(json.dumps({'ok': False, 'error': _redact(str(exc), auth_key)}), flush=True)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
