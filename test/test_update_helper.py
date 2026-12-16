import importlib.util
import io
import json
from pathlib import Path
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

MODULE = Path(__file__).resolve().parents[1] / 'pi/update-helper.py'
spec = importlib.util.spec_from_file_location('channelbox_update_helper', MODULE)
update_helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(update_helper)


class UpdateHelperTests(unittest.TestCase):
    def test_detect_service_user_rejects_root_and_accepts_normal_user(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            svc = tmp / 'channelbox.service'
            svc.write_text('[Service]\nUser=channelbox\nGroup=channelbox\n', encoding='utf-8')
            self.assertEqual(update_helper.detect_service_user(svc), 'channelbox')

            svc.write_text('[Service]\nUser=root\n', encoding='utf-8')
            with self.assertRaises(RuntimeError):
                update_helper.detect_service_user(svc)

    def test_start_update_launches_detached_systemd_unit_and_records_status(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            status_path = tmp / 'status.json'
            calls = []

            def fake_run(args, **kwargs):
                calls.append(args)
                return SimpleNamespace(returncode=0, stdout='', stderr='')

            with patch.object(update_helper.os, 'geteuid', create=True, return_value=0):
                res = update_helper.start_update(status_path=status_path, runner=fake_run, script_path=MODULE)
                self.assertTrue(res['started'])
                self.assertEqual(calls[0][0], 'systemd-run')
                self.assertIn('--no-block', calls[0])
                saved = json.loads(status_path.read_text(encoding='utf-8'))
                self.assertEqual(saved['state'], 'starting')

                # Calling again while still starting/running avoids spawning a second unit
                res2 = update_helper.start_update(status_path=status_path, runner=fake_run, script_path=MODULE)
                self.assertTrue(res2['alreadyRunning'])
                self.assertEqual(len(calls), 1)

    def test_run_update_downloads_extracts_and_runs_installer_as_service_user(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            status_path = tmp / 'status.json'
            svc = tmp / 'channelbox.service'
            svc.write_text('[Service]\nUser=channelbox\n', encoding='utf-8')

            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode='w:gz') as tf:
                installer_bytes = b'#!/usr/bin/env bash\necho OK\n'
                info = tarfile.TarInfo('channelbox-main/pi/install-standalone.sh')
                info.size = len(installer_bytes)
                tf.addfile(info, io.BytesIO(installer_bytes))
            archive_bytes = buf.getvalue()

            class FakeResp:
                def read(self):
                    return archive_bytes
                def __enter__(self):
                    return self
                def __exit__(self, *a):
                    pass

            seen_env = {}

            def fake_run(args, **kwargs):
                seen_env.update(kwargs.get('env') or {})
                return SimpleNamespace(returncode=0, stdout='ok', stderr='')

            ok = update_helper.run_update(
                status_path=status_path,
                service_path=svc,
                runner=fake_run,
                opener=lambda req, timeout=60: FakeResp(),
            )
            self.assertTrue(ok)
            self.assertEqual(seen_env.get('CHANNELBOX_SERVICE_USER'), 'channelbox')
            self.assertEqual(json.loads(status_path.read_text(encoding='utf-8'))['state'], 'done')


if __name__ == '__main__':
    unittest.main()
