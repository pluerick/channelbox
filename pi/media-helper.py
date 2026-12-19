#!/usr/bin/python3 -I
"""Mount only real USB filesystem volumes, read-only, for ChannelBox browsing."""
import json
import os
from pathlib import Path
import re
import subprocess

BASE = Path('/media/channelbox')
FILESYSTEMS = {'ext2', 'ext3', 'ext4', 'vfat', 'exfat', 'ntfs', 'ntfs3', 'xfs', 'btrfs'}

def usb_volumes(devices, usb=False, usb_parents=None):
    if usb_parents is None:
        usb_parents = set()
        def collect(items, parent_usb=False):
            for dev in items:
                is_usb = parent_usb or dev.get('tran') == 'usb'
                if is_usb:
                    for key in ('name', 'path'):
                        val = dev.get(key)
                        if val:
                            usb_parents.add(val)
                            usb_parents.add(Path(val).name)
                collect(dev.get('children', []), is_usb)
        collect(devices, usb)
    for device in devices:
        pk = device.get('pkname')
        connected = usb or device.get('tran') == 'usb' or bool(
            pk and (pk in usb_parents or Path(pk).name in usb_parents)
        )
        if connected:
            for key in ('name', 'path'):
                val = device.get(key)
                if val:
                    usb_parents.add(val)
                    usb_parents.add(Path(val).name)
        if connected and device.get('type') in ('part', 'disk', 'crypt', 'lvm') and device.get('fstype'):
            yield device
        yield from usb_volumes(device.get('children', []), connected, usb_parents)

def cleanup_stale_mounts(run=subprocess.run, base=BASE, mounts_path=Path('/proc/mounts'), exists=None):
    device_exists = exists or (lambda dev: Path(dev).exists())
    base_prefix = Path(base).as_posix().rstrip('/') + '/'
    unmounted = []
    try:
        lines = Path(mounts_path).read_text(encoding='utf-8').splitlines()
    except OSError:
        return unmounted
    for line in lines:
        parts = line.split()
        if len(parts) < 2:
            continue
        dev, mountpoint = parts[0], parts[1].replace('\\040', ' ')
        if not mountpoint.startswith(base_prefix):
            continue
        if re.fullmatch(r'/dev/(?:sd[a-z]+[0-9]*|nvme[0-9]+n[0-9]+p?[0-9]*)', dev) and not device_exists(dev):
            try:
                run(['/usr/bin/umount', '-l', mountpoint], capture_output=True, text=True, check=False)
                unmounted.append(mountpoint)
            except OSError:
                pass
    return unmounted

def scan(run=subprocess.run, base=BASE, mounts_path=Path('/proc/mounts'), device_exists=None):
    cleanup_stale_mounts(run=run, base=base, mounts_path=mounts_path, exists=device_exists)
    result = run(['/usr/bin/lsblk', '--json', '--paths', '--output',
                  'NAME,PKNAME,PATH,TYPE,TRAN,FSTYPE,LABEL,UUID,MOUNTPOINTS'], capture_output=True, text=True, check=True)
    roots, warnings = [], []
    for volume in usb_volumes(json.loads(result.stdout).get('blockdevices', [])):
        device = volume['path']
        label = volume.get('label') or volume.get('uuid') or Path(device).name
        mounts = [p for p in volume.get('mountpoints', []) if p]
        if mounts:
            roots.append({'path': mounts[0], 'label': label, 'kind': 'usb'})
            continue
        if volume['fstype'] not in FILESYSTEMS:
            warnings.append(f'{label}: unsupported filesystem {volume["fstype"]}')
            continue
        if not re.fullmatch(r'/dev/(?:sd[a-z]+[0-9]*|nvme[0-9]+n[0-9]+p?[0-9]*)', device):
            warnings.append(f'{label}: device path was not accepted')
            continue
        ident = re.sub('[^A-Za-z0-9._-]', '_', volume.get('uuid') or Path(device).name)
        target = base / ident
        # An untrusted volume label never becomes a mount path or shell text.
        base.mkdir(mode=0o755, parents=True, exist_ok=True)
        if base.is_symlink() or target.is_symlink() or target.resolve().parent != base.resolve():
            raise RuntimeError('Unsafe USB mount directory')
        target.mkdir(mode=0o755, exist_ok=True)
        options = 'ro,nodev,nosuid,noexec'
        if volume['fstype'] in ('vfat', 'exfat', 'ntfs', 'ntfs3'):
            options += ',umask=022'
        try:
            run(['/usr/bin/mount', '-o', options, device, str(target)], capture_output=True, text=True, check=True)
            roots.append({'path': str(target), 'label': label, 'kind': 'usb', 'readOnly': True})
        except subprocess.CalledProcessError:
            warnings.append(f'{label}: could not mount this USB drive read-only')
    return {'roots': roots, 'warnings': warnings}

if __name__ == '__main__':
    if os.geteuid() != 0:
        raise SystemExit('USB discovery must run through the installed sudo helper')
    print(json.dumps(scan()))
