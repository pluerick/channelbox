"""Unit tests for pi/tailscale-helper.py."""
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

MODULE = Path(__file__).resolve().parents[1] / 'pi/tailscale-helper.py'
spec = importlib.util.spec_from_file_location('tailscale_helper', MODULE)
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)

RAW_PREFIX = 'tskey' + '-'
FAKE_PREFIX = 'tskey' + '-auth-'


class TailscaleHelperTests(unittest.TestCase):
    def test_validate_auth_key(self):
        self.assertEqual(helper.validate_auth_key(''), '')
        sample = FAKE_PREFIX + 'abc123'
        self.assertEqual(helper.validate_auth_key(f'  {sample}  '), sample)
        for bad in ('abc123', RAW_PREFIX + 'bad key', RAW_PREFIX + 'line\nbreak', RAW_PREFIX + 'x' * 300):
            with self.assertRaises(ValueError):
                helper.validate_auth_key(bad)

    def test_parse_status_variants(self):
        running = helper.parse_status(
            json.dumps({
                'BackendState': 'Running',
                'AuthURL': 'https://login.tailscale.com/a/ignored',
                'CurrentTailnet': {'Name': 'example.ts.net'},
                'Self': {
                    'HostName': 'channelbox-6a55',
                    'DNSName': 'channelbox-6a55.example.ts.net.',
                    'TailscaleIPs': ['fd7a::1', '100.64.10.20'],
                },
            }),
            installed=True,
            version='1.106.6',
        )
        self.assertTrue(running['connected'])
        self.assertEqual(running['ip'], '100.64.10.20')
        self.assertEqual(running['dnsName'], 'channelbox-6a55.example.ts.net')
        self.assertEqual(running['tailnet'], 'example.ts.net')
        self.assertEqual(running['authUrl'], '')
        self.assertEqual(running['version'], '1.106.6')

        needs_login = helper.parse_status(
            {'BackendState': 'NeedsLogin', 'AuthURL': ''},
            installed=True,
            fallback_auth_url='https://login.tailscale.com/a/test123',
        )
        self.assertFalse(needs_login['connected'])
        self.assertEqual(needs_login['authUrl'], 'https://login.tailscale.com/a/test123')

    def test_status_when_not_installed_or_stopped(self):
        missing = helper.get_status(which=lambda _name: None)
        self.assertFalse(missing['installed'])
        self.assertEqual(missing['state'], 'not_installed')

        def fake_stopped(cmd, **_kwargs):
            if cmd[1:] == ['version']:
                return SimpleNamespace(returncode=0, stdout='1.106.6\n', stderr='')
            return SimpleNamespace(returncode=1, stdout='', stderr='Tailscale is stopped.')

        stopped = helper.get_status(runner=fake_stopped, which=lambda _name: '/usr/bin/tailscale')
        self.assertTrue(stopped['installed'])
        self.assertEqual(stopped['state'], 'stopped')
        self.assertEqual(stopped['version'], '1.106.6')

    def test_connect_with_auth_key_uses_temp_file_and_cleans_up(self):
        calls = []
        seen_key_files = []

        def fake_run(cmd, **_kwargs):
            calls.append(cmd)
            if 'up' in cmd:
                key_arg = [a for a in cmd if a.startswith('--auth-key=file:')][0]
                key_path = Path(key_arg.split(':', 1)[1])
                seen_key_files.append((key_path, key_path.read_text(encoding='utf-8').strip()))
                return SimpleNamespace(returncode=0, stdout='', stderr='')
            if cmd[1:] == ['version']:
                return SimpleNamespace(returncode=0, stdout='1.106.6\n', stderr='')
            if cmd[1:] == ['status', '--json']:
                return SimpleNamespace(
                    returncode=0,
                    stdout=json.dumps({
                        'BackendState': 'Running',
                        'Self': {'HostName': 'channelbox-test', 'TailscaleIPs': ['100.77.88.99']},
                    }),
                    stderr='',
                )
            return SimpleNamespace(returncode=0, stdout='', stderr='')

        fake_key = FAKE_PREFIX + 'sample-999'
        with tempfile.TemporaryDirectory() as tmp:
            result = helper.connect(
                auth_key=fake_key,
                runner=fake_run,
                which=lambda _name: '/usr/bin/tailscale',
                runtime_dir=Path(tmp),
                hostname_fn=lambda: 'ChannelBox_Test!',
            )
            self.assertTrue(result['connected'])
            self.assertEqual(result['ip'], '100.77.88.99')
            self.assertEqual(len(seen_key_files), 1)
            key_path, key_val = seen_key_files[0]
            self.assertEqual(key_val, fake_key)
            self.assertFalse(key_path.exists())
            up_cmd = [c for c in calls if 'up' in c][0]
            self.assertIn('--accept-dns=false', up_cmd)
            self.assertIn('--hostname=channelbox-test', up_cmd)

    def test_connect_with_auth_key_redacts_secret_on_error_and_deletes_file(self):
        secret = FAKE_PREFIX + 'placeholder'

        def fake_run(cmd, **_kwargs):
            if 'up' in cmd:
                return SimpleNamespace(returncode=1, stdout='', stderr=f'invalid key: {secret}')
            return SimpleNamespace(returncode=0, stdout='', stderr='')

        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(RuntimeError) as ctx:
                helper.connect(
                    auth_key=secret,
                    runner=fake_run,
                    which=lambda _name: '/usr/bin/tailscale',
                    runtime_dir=Path(tmp),
                    hostname_fn=lambda: 'channelbox-1234',
                )
            self.assertNotIn(secret, str(ctx.exception))
            self.assertIn('[redacted]', str(ctx.exception))
            self.assertEqual(list(Path(tmp).glob('authkey-*.tmp')), [])

    def test_connect_browser_returns_auth_url(self):
        spawned = []

        def fake_popen(cmd, **kwargs):
            spawned.append(cmd)
            kwargs['stdout'].write('To authenticate, visit:\n\thttps://login.tailscale.com/a/g12345\n')
            kwargs['stdout'].flush()
            return SimpleNamespace(pid=42)

        def fake_run(cmd, **_kwargs):
            if cmd[1:] == ['version']:
                return SimpleNamespace(returncode=0, stdout='1.106.6\n', stderr='')
            if cmd[1:] == ['status', '--json']:
                return SimpleNamespace(
                    returncode=0,
                    stdout=json.dumps({'BackendState': 'NeedsLogin', 'AuthURL': ''}),
                    stderr='',
                )
            return SimpleNamespace(returncode=0, stdout='', stderr='')

        with tempfile.TemporaryDirectory() as tmp:
            result = helper.connect(
                auth_key='',
                runner=fake_run,
                popen=fake_popen,
                which=lambda _name: '/usr/bin/tailscale',
                runtime_dir=Path(tmp),
                hostname_fn=lambda: 'channelbox-6a55',
                sleep_fn=lambda _s: None,
            )
            self.assertFalse(result['connected'])
            self.assertEqual(result['authUrl'], 'https://login.tailscale.com/a/g12345')
            self.assertEqual(spawned[0], ['/usr/bin/tailscale', 'up', '--accept-dns=false', '--hostname=channelbox-6a55'])

    def test_disconnect_logs_out_and_removes_log(self):
        calls = []

        def fake_run(cmd, **_kwargs):
            calls.append(cmd)
            if cmd[1:] == ['version']:
                return SimpleNamespace(returncode=0, stdout='1.106.6\n', stderr='')
            if cmd[1:] == ['status', '--json']:
                return SimpleNamespace(returncode=1, stdout='', stderr='Logged out.')
            return SimpleNamespace(returncode=0, stdout='', stderr='')

        with tempfile.TemporaryDirectory() as tmp:
            log_file = Path(tmp) / 'up.log'
            log_file.write_text('https://login.tailscale.com/a/old\n', encoding='utf-8')
            result = helper.disconnect(
                runner=fake_run,
                which=lambda _name: '/usr/bin/tailscale',
                runtime_dir=Path(tmp),
            )
            self.assertFalse(log_file.exists())
            self.assertEqual(result['state'], 'stopped')
            self.assertTrue(any(c[1:] == ['logout'] for c in calls))


if __name__ == '__main__':
    unittest.main()
