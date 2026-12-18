#!/usr/bin/env python3
"""Privileged helper to schedule a detached safe OS poweroff or reboot."""
import json
import subprocess
import sys

VALID_ACTIONS = ('poweroff', 'reboot')


def schedule_power_action(action, runner=None):
    if action not in VALID_ACTIONS:
        raise ValueError(f'Unsupported power action: {action}')
    run = runner or subprocess.run
    shell_cmd = f'sleep 1.5 && /bin/systemctl {action}'
    try:
        proc = run(
            ['systemd-run', '--no-block', '--quiet', '--unit=channelbox-power-action', '/bin/sh', '-c', shell_cmd],
            capture_output=True,
            text=True,
            check=False,
        )
        if getattr(proc, 'returncode', 1) == 0:
            return {'ok': True, 'action': action, 'method': 'systemd-run'}
    except OSError:
        pass

    subprocess.Popen(
        ['/bin/sh', '-c', shell_cmd],
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return {'ok': True, 'action': action, 'method': 'detached'}


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1 or args[0] not in VALID_ACTIONS:
        sys.stderr.write('Usage: power-helper.py <poweroff|reboot>\n')
        return 2
    result = schedule_power_action(args[0])
    print(json.dumps(result), flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
