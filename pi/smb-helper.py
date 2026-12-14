#!/usr/bin/python3 -I
"""Mount ChannelBox SMB shares read-only via kernel CIFS without exposing credentials."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

BASE = Path('/media/channelbox-smb')
CRED_DIR = Path('/run/channelbox-smb')
MAX_INPUT = 65536


def validate_id(value):
    text = str(value or '')
    if not re.fullmatch(r'[a-f0-9]{1,64}', text, re.I):
        raise ValueError('Invalid SMB source id')
    return text.lower()


def validate_host(value):
    text = str(value or '').strip()
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._:-]{0,252}', text):
        raise ValueError('Invalid SMB host')
    return text


def validate_port(value):
    port = 445 if value in (None, '') else int(value)
    if not 1 <= port <= 65535:
        raise ValueError('Invalid SMB port')
    return port


def validate_share(value):
    text = str(value or '')
    if not text or len(text) > 128 or any(ord(ch) < 32 for ch in text):
        raise ValueError('Invalid SMB share name')
    if '/' in text or '\\' in text or '..' in text:
        raise ValueError('Invalid SMB share name')
    return text


def validate_cred(value):
    text = '' if value is None else str(value)
    if any(ch in text for ch in ('\r', '\n', '\0')):
        raise ValueError('Invalid SMB credential')
    return text


def _unescape_mount_path(value):
    return re.sub(r'\\([0-7]{3})', lambda m: chr(int(m.group(1), 8)), value)


def mounted_cifs(target, mounts_file='/proc/mounts'):
    expected = str(target)
    try:
        lines = Path(mounts_file).read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
        return False
    for line in lines:
        parts = line.split(' ')
        if len(parts) >= 3 and parts[2] == 'cifs' and _unescape_mount_path(parts[1]) == expected:
            return True
    return False


def _redact(text, secrets):
    cleaned = str(text or '')
    for secret in secrets:
        if secret:
            cleaned = cleaned.replace(secret, '[redacted]')
    return cleaned.strip()[-800:]


def _ensure_safe_target(base, ident):
    base.mkdir(mode=0o755, parents=True, exist_ok=True)
    target = base / ident
    if base.is_symlink() or target.is_symlink() or target.resolve().parent != base.resolve():
        raise RuntimeError('Unsafe SMB mount directory')
    return target


def mount_share(req, run=subprocess.run, base=BASE, cred_dir=CRED_DIR, mounts_file='/proc/mounts'):
    ident = validate_id(req.get('id'))
    host = validate_host(req.get('host'))
    port = validate_port(req.get('port'))
    share = validate_share(req.get('share'))
    username = validate_cred(req.get('username'))
    domain = validate_cred(req.get('domain'))
    password = validate_cred(req.get('password'))

    target = _ensure_safe_target(base, ident)
    if mounted_cifs(target, mounts_file=mounts_file):
        probe = run(['/usr/bin/stat', str(target)], timeout=3, capture_output=True, text=True)
        if probe.returncode == 0:
            return {'ok': True, 'mount': str(target), 'reused': True}
        run(['/usr/bin/umount', '-l', str(target)], timeout=5, capture_output=True, text=True)

    target.mkdir(mode=0o755, exist_ok=True)
    uid = int(req.get('uid') if req.get('uid') is not None else (os.environ.get('SUDO_UID') or 0))
    gid = int(req.get('gid') if req.get('gid') is not None else (os.environ.get('SUDO_GID') or 0))
    options = (
        f'ro,nodev,nosuid,noexec,port={port},uid={uid},gid={gid},'
        'file_mode=0444,dir_mode=0555,noserverino,cache=loose,rsize=524288,'
        'actimeo=60,soft,echo_interval=15'
    )

    cred_path = None
    try:
        if username == '' and password == '':
            options += ',guest'
        else:
            cred_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.chmod(cred_dir, 0o700)
            fd, raw_path = tempfile.mkstemp(prefix=f'{ident}-', suffix='.cred', dir=str(cred_dir))
            cred_path = Path(raw_path)
            os.chmod(cred_path, 0o600)
            lines = [f'username={username}', f'password={password}']
            if domain:
                lines.append(f'domain={domain}')
            with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                handle.write('\n'.join(lines) + '\n')
            options += f',credentials={cred_path}'

        result = run(
            ['/usr/bin/mount', '-t', 'cifs', f'//{host}/{share}', str(target), '-o', options],
            timeout=15, capture_output=True, text=True,
        )
        if result.returncode != 0:
            detail = _redact(result.stderr or result.stdout, [password, username, domain])
            raise RuntimeError(f'CIFS mount failed: {detail or result.returncode}')
        return {'ok': True, 'mount': str(target), 'reused': False}
    finally:
        if cred_path is not None:
            try:
                cred_path.unlink()
            except FileNotFoundError:
                pass


def unmount_share(req, run=subprocess.run, base=BASE, mounts_file='/proc/mounts'):
    ident = validate_id(req.get('id'))
    target = _ensure_safe_target(base, ident)
    if mounted_cifs(target, mounts_file=mounts_file):
        res = run(['/usr/bin/umount', str(target)], timeout=5, capture_output=True, text=True)
        if res.returncode != 0:
            run(['/usr/bin/umount', '-l', str(target)], timeout=5, capture_output=True, text=True)
    try:
        target.rmdir()
    except OSError:
        pass
    return {'ok': True}


def unmount_all(run=subprocess.run, base=BASE, mounts_file='/proc/mounts'):
    prefix = str(base) + '/'
    try:
        lines = Path(mounts_file).read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
        lines = []
    for line in lines:
        parts = line.split(' ')
        if len(parts) >= 3 and parts[2] == 'cifs':
            mp = _unescape_mount_path(parts[1])
            if mp.startswith(prefix):
                res = run(['/usr/bin/umount', mp], timeout=5, capture_output=True, text=True)
                if res.returncode != 0:
                    run(['/usr/bin/umount', '-l', mp], timeout=5, capture_output=True, text=True)
    return {'ok': True}


def main():
    if os.geteuid() != 0:
        raise SystemExit('SMB helper must run through the installed sudo rule')
    raw = sys.stdin.read(MAX_INPUT + 1)
    if len(raw) > MAX_INPUT:
        print(json.dumps({'ok': False, 'error': 'Request too large'}))
        raise SystemExit(1)
    try:
        req = json.loads(raw or '{}')
        action = req.get('action')
        if action == 'mount':
            out = mount_share(req)
        elif action == 'unmount':
            out = unmount_share(req)
        elif action == 'unmount_all':
            out = unmount_all()
        else:
            raise ValueError('Unsupported SMB action')
        print(json.dumps(out))
    except Exception as error:
        print(json.dumps({'ok': False, 'error': str(error)[:800]}))
        raise SystemExit(1)


if __name__ == '__main__':
    main()
