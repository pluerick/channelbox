import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

MODULE = Path(__file__).resolve().parents[1] / 'pi/power-helper.py'
spec = importlib.util.spec_from_file_location('channelbox_power_helper', MODULE)
power_helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(power_helper)


class PowerHelperTests(unittest.TestCase):
    def test_schedule_power_action_prefers_systemd_run_and_validates_action(self):
        calls = []

        def fake_run(cmd, **kwargs):
            calls.append((cmd, kwargs))
            return SimpleNamespace(returncode=0)

        res = power_helper.schedule_power_action('poweroff', runner=fake_run)
        self.assertEqual(res['ok'], True)
        self.assertEqual(res['action'], 'poweroff')
        self.assertEqual(res['method'], 'systemd-run')
        self.assertIn('/bin/systemctl poweroff', ' '.join(calls[0][0]))

        with patch.object(power_helper.subprocess, 'Popen') as popen_mock:
            res_fb = power_helper.schedule_power_action('reboot', runner=lambda *a, **k: SimpleNamespace(returncode=1))
            self.assertEqual(res_fb['method'], 'detached')
            popen_mock.assert_called_once()
            self.assertIn('/bin/systemctl reboot', ' '.join(popen_mock.call_args.args[0]))

        with self.assertRaises(ValueError):
            power_helper.schedule_power_action('halt')

    def test_cli_rejects_invalid_or_missing_arguments(self):
        self.assertEqual(power_helper.main([]), 2)
        self.assertEqual(power_helper.main(['invalid']), 2)
        with patch.object(power_helper, 'schedule_power_action', return_value={'ok': True, 'action': 'poweroff'}) as mock_sched:
            self.assertEqual(power_helper.main(['poweroff']), 0)
            mock_sched.assert_called_once_with('poweroff')


if __name__ == '__main__':
    unittest.main()
