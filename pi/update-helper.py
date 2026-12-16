#!/usr/bin/env python3
"""Detached self-updater for standalone ChannelBox installations."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request

REPO_ARCHIVE_URL = 'https://github.com/pluerick/channelbox/archive/main.tar.gz'
STATUS_PATH = Path('/run/channelbox-update/status.json')
SERVICE_FILE = Path('/etc/systemd/system/channelbox.service')
UNIT_NAME = 'channelbox-updater'
SAFE_USER_RE = re.compile(r'^[a-z_][a-z0-9_-]*$')


def _prefer_ipv4():
    orig = socket.getaddrinfo
    def ipv4_first(host, port, family=0, type=0, proto=0, flags=0):
        rows = orig(host, port, family, type, proto, flags)
        return sorted(rows, key=lambda r: 0 if r[0] == socket.AF_INET else 1)
    socket.getaddrinfo = ipv4_first


def read_status(status_path=STATUS_PATH):
    try:
        data = json.loads(Path(status_path).read_text(encoding='utf-8'))
        if isinstance(data, dict) and data.get('state'):
            return data
    except (OSError, ValueError):
        pass
    return {'state': 'idle'}


def write_status(state, message='', status_path=STATUS_PATH, **extra):
    payload = {
        'state': str(state),
        'message': str(message or ''),
        'updatedAt': time.time(),
        **extra,
    }
    path = Path(status_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o755)
    except OSError:
        pass
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(payload), encoding='utf-8')
    try:
        os.chmod(tmp, 0o644)
    except OSError:
        pass
    tmp.replace(path)
    return payload


def detect_service_user(service_path=SERVICE_FILE):
    path = Path(service_path)
    try:
        for line in path.read_text(encoding='utf-8').splitlines():
            stripped = line.strip()
            if stripped.startswith('User='):
                user = stripped.split('=', 1)[1].strip()
                if user and user != 'root' and SAFE_USER_RE.fullmatch(user):
                    return user
    except OSError:
        pass
    raise RuntimeError('Could not determine non-root ChannelBox service user.')


def safe_extract_tar(archive_path, dest_dir):
    dest = Path(dest_dir).resolve()
    with tarfile.open(archive_path, 'r:gz') as tf:
        for member in tf.getmembers():
            member_path = (dest / member.name).resolve()
            if member_path != dest and dest not in member_path.parents:
                raise RuntimeError(f'Unsafe archive path: {member.name}')
            if member.issym() or member.islnk():
                link_target = (member_path.parent / member.linkname).resolve()
                if link_target != dest and dest not in link_target.parents:
                    raise RuntimeError(f'Unsafe archive symlink: {member.name}')
        tf.extractall(dest)


def start_update(
    status_path=STATUS_PATH,
    runner=subprocess.run,
    script_path=__file__,
):
    if os.geteuid() != 0:
        raise RuntimeError('Updater must run via sudo.')
    current = read_status(status_path)
    if current.get('state') in ('starting', 'running') and (time.time() - float(current.get('updatedAt') or 0)) < 600:
        return {'ok': True, 'alreadyRunning': True}

    write_status('starting', 'Starting ChannelBox update…', status_path=status_path)
    try:
        runner([
            'systemd-run',
            f'--unit={UNIT_NAME}',
            '--collect',
            '--no-block',
            '--property=Environment=PYTHONUNBUFFERED=1',
            sys.executable or '/usr/bin/python3',
            str(Path(script_path).resolve()),
            '--run',
            '--status-path',
            str(status_path),
        ], capture_output=True, text=True, check=True, timeout=15)
    except Exception as exc:
        detail = getattr(exc, 'stderr', None) or str(exc)
        write_status('error', f'Failed to launch updater: {detail}', status_path=status_path)
        raise RuntimeError(f'Could not launch updater: {detail}') from exc
    return {'ok': True, 'started': True}


def run_update(
    status_path=STATUS_PATH,
    service_path=SERVICE_FILE,
    archive_url=REPO_ARCHIVE_URL,
    runner=subprocess.run,
    opener=urllib.request.urlopen,
):
    tmp_dir = Path(tempfile.mkdtemp(prefix='channelbox-selfupdate-', dir='/var/tmp' if Path('/var/tmp').exists() else None))
    try:
        user = detect_service_user(service_path)
        write_status('running', 'Downloading latest release from GitHub…', status_path=status_path)
        archive_file = tmp_dir / 'main.tar.gz'
        req = urllib.request.Request(archive_url, headers={'User-Agent': 'ChannelBox-Updater/1.0'})
        with opener(req, timeout=60) as resp:
            archive_file.write_bytes(resp.read())

        write_status('running', 'Extracting update files…', status_path=status_path)
        extract_dir = tmp_dir / 'src'
        extract_dir.mkdir(parents=True, exist_ok=True)
        safe_extract_tar(archive_file, extract_dir)
        installers = list(extract_dir.glob('*/pi/install-standalone.sh'))
        if not installers:
            raise RuntimeError('Downloaded archive did not contain pi/install-standalone.sh.')

        write_status('running', 'Installing packages & restarting ChannelBox…', status_path=status_path)
        env = os.environ.copy()
        env['CHANNELBOX_SERVICE_USER'] = user
        env['DEBIAN_FRONTEND'] = 'noninteractive'
        res = runner(
            ['bash', str(installers[0])],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            env=env,
            timeout=600,
        )
        if res.returncode != 0:
            tail = (res.stderr or res.stdout or f'Exit code {res.returncode}').strip()[-600:]
            raise RuntimeError(tail)
        write_status('done', 'Update installed successfully.', status_path=status_path)
        return True
    except Exception as exc:
        write_status('error', str(exc)[:600], status_path=status_path)
        return False
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--status', action='store_true')
    group.add_argument('--start', action='store_true')
    group.add_argument('--run', action='store_true')
    parser.add_argument('--status-path', default=str(STATUS_PATH))
    args = parser.parse_args()

    if args.status:
        print(json.dumps(read_status(args.status_path)))
    elif args.start:
        print(json.dumps(start_update(args.status_path)))
    elif args.run:
        _prefer_ipv4()
        ok = run_update(args.status_path)
        sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
