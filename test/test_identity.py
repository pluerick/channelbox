import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'pi/ensure-identity.sh'


def find_bash():
    for candidate in (r'C:\Program Files\Git\bin\bash.exe', shutil.which('bash')):
        if candidate and Path(candidate).exists():
            # Avoid Windows WSL shim if no distro is installed.
            if candidate.lower().endswith(r'\system32\bash.exe'):
                continue
            return candidate
    return None


class IdentityTests(unittest.TestCase):
    @unittest.skipUnless(find_bash() is not None, 'Git Bash or POSIX bash unavailable')
    def test_unique_hostname_assignment_preservation_and_clone_detection(self):
        bash = find_bash()
        py_dir = str(Path(sys.executable).resolve().parent)
        env = os.environ.copy()
        env['PATH'] = py_dir + os.pathsep + env.get('PATH', '')

        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            # Provide python3 shim inside tmp for Git Bash if needed
            if not shutil.which('python3', path=env['PATH']):
                py_shim = tmp / 'python3'
                py_shim.write_text(f'#!/usr/bin/env bash\nexec "{Path(sys.executable).as_posix()}" "$@"\n', encoding='utf-8', newline='\n')
                py_shim.chmod(0o755)
                env['PATH'] = str(tmp) + os.pathsep + env['PATH']

            def run_identity(serial_val, host_val, state_exists=False, recorded_serial=None, firstboot=False):
                serial_f = tmp / 'serial'
                hostname_f = tmp / 'hostname'
                hosts_f = tmp / 'hosts'
                board_f = tmp / 'board-serial'
                firstboot_f = tmp / '.firstboot'
                state_f = tmp / 'state.json'

                serial_f.write_text(serial_val + '\x00\n', encoding='utf-8')
                hostname_f.write_text(host_val + '\n', encoding='utf-8')
                hosts_f.write_text(f'127.0.0.1\tlocalhost\n127.0.1.1\t{host_val}\n', encoding='utf-8')
                if recorded_serial is not None:
                    board_f.write_text(recorded_serial + '\n', encoding='utf-8')
                elif board_f.exists():
                    board_f.unlink()
                if firstboot:
                    firstboot_f.write_text('', encoding='utf-8')
                elif firstboot_f.exists():
                    firstboot_f.unlink()
                if state_exists:
                    state_f.write_text('{"pairingCode":"ABC"}', encoding='utf-8')
                elif state_f.exists():
                    state_f.unlink()

                res = subprocess.run([
                    bash, str(SCRIPT), '--dry-run',
                    '--serial-file', str(serial_f),
                    '--hostname-file', str(hostname_f),
                    '--hosts-file', str(hosts_f),
                    '--board-serial-file', str(board_f),
                    '--firstboot-file', str(firstboot_f),
                    '--state-file', str(state_f),
                ], capture_output=True, text=True, env=env, timeout=10)
                self.assertEqual(res.returncode, 0, res.stderr)
                return hostname_f.read_text(encoding='utf-8').strip(), hosts_f.read_text(encoding='utf-8'), board_f.read_text(encoding='utf-8').strip()

            # Fresh SD card (generic raspberrypi hostname, no state.json) gets channelbox-XXXX
            h1, hosts1, b1 = run_identity('0000000057ee6a55', 'raspberrypi', state_exists=False)
            self.assertEqual(h1, 'channelbox-6a55')
            self.assertIn('127.0.1.1\tchannelbox-6a55', hosts1)
            self.assertEqual(b1, '0000000057ee6a55')

            # Existing configured Pi (channelbox + state.json present) preserves its hostname
            h2, _, b2 = run_identity('0000000057ee6a55', 'channelbox', state_exists=True)
            self.assertEqual(h2, 'channelbox')
            self.assertEqual(b2, '0000000057ee6a55')

            # Cloned SD card moved to new Pi hardware renames automatically
            h3, hosts3, b3 = run_identity('10000000aabbccdd', 'channelbox-6a55', state_exists=True, recorded_serial='0000000057ee6a55', firstboot=True)
            self.assertEqual(h3, 'channelbox-ccdd')
            self.assertIn('127.0.1.1\tchannelbox-ccdd', hosts3)
            self.assertEqual(b3, '10000000aabbccdd')

    def test_firstboot_ownership_repair_and_trixie_prepare_image_cleanup(self):
        identity_src = SCRIPT.read_text(encoding='utf-8')
        self.assertIn('chown --reference="$data_dir"', identity_src)
        self.assertIn('chown --reference="$client_dir"', identity_src)
        self.assertIn('growpart', identity_src)
        self.assertIn('resize2fs', identity_src)

        prep_src = (SCRIPT.parent / 'prepare-image.sh').read_text(encoding='utf-8')
        self.assertIn('/etc/netplan/*.yaml', prep_src)
        self.assertIn('/boot/firmware/network-config', prep_src)
        self.assertIn('99-channelbox-no-network.cfg', prep_src)
        self.assertIn('apt-get clean', prep_src)
        self.assertIn('journalctl --vacuum-size=4M', prep_src)

        bash = find_bash()
        if bash:
            shrink = SCRIPT.parent / 'shrink-image.sh'
            self.assertTrue(shrink.is_file())
            res = subprocess.run([bash, '-n', str(shrink)], capture_output=True, text=True, timeout=10)
            self.assertEqual(res.returncode, 0, res.stderr)


if __name__ == '__main__':
    unittest.main()
