"""Tests for the restricted Linux CIFS SMB mount helper."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest

MODULE = Path(__file__).resolve().parents[1] / 'pi/smb-helper.py'
spec = importlib.util.spec_from_file_location('channelbox_smb_helper', MODULE)
smb_helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smb_helper)


class SmbHelperTests(unittest.TestCase):
    def test_validation_rejects_unsafe_inputs(self):
        for bad_id in ('', '../x', 'xyz123', 'a' * 65):
            with self.assertRaises(ValueError):
                smb_helper.validate_id(bad_id)
        for bad_host in ('', '-bad', 'host/share', 'host with space'):
            with self.assertRaises(ValueError):
                smb_helper.validate_host(bad_host)
        for bad_port in (0, -1, 65536, 'abc'):
            with self.assertRaises(ValueError):
                smb_helper.validate_port(bad_port)
        for bad_share in ('', 'a/b', 'a\\b', 'a..b', 'bad\nshare'):
            with self.assertRaises(ValueError):
                smb_helper.validate_share(bad_share)
        for bad_cred in ('line1\nline2', 'a\rb', 'a\0b'):
            with self.assertRaises(ValueError):
                smb_helper.validate_cred(bad_cred)

    def test_mount_writes_temp_credentials_deletes_them_and_reuses_healthy_mounts(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            base = root / 'mnt'
            cred_dir = root / 'cred'
            mounts_file = root / 'mounts'
            mounts_file.write_text('', encoding='utf-8')
            calls = []
            cred_contents = []

            def fake_run(cmd, **kwargs):
                calls.append(cmd)
                if cmd[:2] == ['/usr/bin/mount', '-t']:
                    opts = cmd[-1]
                    cred_opt = next(part for part in opts.split(',') if part.startswith('credentials='))
                    cred_path = Path(cred_opt.split('=', 1)[1])
                    cred_contents.append(cred_path.read_text(encoding='utf-8'))
                    return SimpleNamespace(returncode=0, stdout='', stderr='')
                if cmd[0] == '/usr/bin/stat':
                    return SimpleNamespace(returncode=0, stdout='', stderr='')
                return SimpleNamespace(returncode=0, stdout='', stderr='')

            req = {
                'action': 'mount',
                'id': 'abcdef0123456789',
                'host': '192.168.0.201',
                'port': 445,
                'share': 'Media',
                'username': 'channelbox',
                'domain': 'WORKGROUP',
                'password': 'secret-pw',
                'uid': 1000,
                'gid': 1000,
            }
            res = smb_helper.mount_share(req, run=fake_run, base=base, cred_dir=cred_dir, mounts_file=str(mounts_file))
            self.assertEqual(res, {'ok': True, 'mount': str(base / 'abcdef0123456789'), 'reused': False})
            self.assertEqual(list(cred_dir.glob('*')), [])
            self.assertIn('password=secret-pw', cred_contents[0])
            self.assertIn('domain=WORKGROUP', cred_contents[0])
            mount_cmd = calls[0]
            self.assertEqual(mount_cmd[:5], ['/usr/bin/mount', '-t', 'cifs', '//192.168.0.201/Media', str(base / 'abcdef0123456789')])
            self.assertTrue(mount_cmd[-1].startswith('ro,nodev,nosuid,noexec,'))
            self.assertIn('rsize=524288', mount_cmd[-1])

            mounts_file.write_text(f"//192.168.0.201/Media {base / 'abcdef0123456789'} cifs ro 0 0\n", encoding='utf-8')
            reused = smb_helper.mount_share(req, run=fake_run, base=base, cred_dir=cred_dir, mounts_file=str(mounts_file))
            self.assertTrue(reused['reused'])
            self.assertEqual(calls[-1][0], '/usr/bin/stat')

            smb_helper.unmount_share({'id': 'abcdef0123456789'}, run=fake_run, base=base, mounts_file=str(mounts_file))
            self.assertEqual(calls[-1], ['/usr/bin/umount', str(base / 'abcdef0123456789')])

    def test_guest_mount_uses_guest_option_without_credentials_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            base = root / 'mnt'
            cred_dir = root / 'cred'
            mounts_file = root / 'mounts'
            mounts_file.write_text('', encoding='utf-8')
            calls = []

            def fake_run(cmd, **kwargs):
                calls.append(cmd)
                return SimpleNamespace(returncode=0, stdout='', stderr='')

            req = {'action': 'mount', 'id': '0123abcd', 'host': 'nas.local', 'share': 'Public', 'uid': 1000, 'gid': 1000}
            res = smb_helper.mount_share(req, run=fake_run, base=base, cred_dir=cred_dir, mounts_file=str(mounts_file))
            self.assertTrue(res['ok'])
            self.assertIn(',guest', calls[0][-1])
            self.assertNotIn('credentials=', calls[0][-1])
            self.assertFalse(cred_dir.exists())


if __name__ == '__main__':
    unittest.main()
