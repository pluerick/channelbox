import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

MODULE = Path(__file__).resolve().parents[1] / 'pi/wifi-setup.py'
spec = importlib.util.spec_from_file_location('channelbox_wifi_setup', MODULE)
wifi_setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wifi_setup)


class WifiSetupTests(unittest.TestCase):
    def test_ap_ssid_follows_unique_device_hostname(self):
        self.assertEqual(wifi_setup.ap_ssid_for_hostname('channelbox-6a55'), 'ChannelBox-6A55')
        self.assertEqual(wifi_setup.ap_ssid_for_hostname('CHANNELBOX-0f1b'), 'ChannelBox-0F1B')
        self.assertEqual(wifi_setup.ap_ssid_for_hostname('channelbox'), 'ChannelBox-Setup')
        self.assertEqual(wifi_setup.ap_ssid_for_hostname('raspberrypi'), 'ChannelBox-Setup')

    def test_parse_wifi_scan_handles_escaped_colons_and_deduplicates(self):
        sample = '\n'.join([
            ':35:WPA2',
            r'My\:Home\:Net:42:WPA2',
            r'My\:Home\:Net:78:WPA2',
            'GuestWifi:60:--',
            'WeakNet:18:WPA3',
        ])
        parsed = wifi_setup.parse_wifi_scan(sample)
        self.assertEqual(parsed, [
            {'ssid': 'My:Home:Net', 'signal': 78, 'security': 'WPA2'},
            {'ssid': 'GuestWifi', 'signal': 60, 'security': ''},
            {'ssid': 'WeakNet', 'signal': 18, 'security': 'WPA3'},
        ])

    def test_build_nmconnection_validates_credentials_and_formats_wpa2_and_open(self):
        wpa = wifi_setup.build_nmconnection('HomeNet', 'supersecret', conn_uuid='11111111-1111-1111-1111-111111111111')
        self.assertIn('ssid=HomeNet', wpa)
        self.assertIn('[wifi-security]', wpa)
        self.assertIn('psk=supersecret', wpa)

        open_net = wifi_setup.build_nmconnection('CafeWifi', '', conn_uuid='22222222-2222-2222-2222-222222222222')
        self.assertIn('ssid=CafeWifi', open_net)
        self.assertNotIn('[wifi-security]', open_net)

        with self.assertRaises(ValueError):
            wifi_setup.validate_wifi_credentials('', '12345678')
        with self.assertRaises(ValueError):
            wifi_setup.validate_wifi_credentials('HomeNet', 'short')
        with self.assertRaises(ValueError):
            wifi_setup.validate_wifi_credentials('Bad\nSSID', '12345678')

    def test_setup_and_handoff_pages_include_local_hostname_and_error(self):
        status = {'apSsid': 'ChannelBox-6A55', 'localUrl': 'http://channelbox-6a55.local:8778', 'error': 'Bad password'}
        networks = [{'ssid': 'LivingRoom', 'signal': 88, 'security': 'WPA2'}]
        page = wifi_setup.render_setup_page(status, networks)
        self.assertIn('ChannelBox-6A55', page)
        self.assertIn('Bad password', page)
        self.assertIn('LivingRoom', page)
        self.assertIn('http://channelbox-6a55.local:8778', page)

        handoff = wifi_setup.render_handoff_page('LivingRoom', 'channelbox-6a55')
        self.assertIn('LivingRoom', handoff)
        self.assertIn('http://channelbox-6a55.local:8778', handoff)
        self.assertIn('http://channelbox-6a55.local:8778/remote', handoff)

    def test_connect_success_and_failure_fallback_state_transitions(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            status_file = tmp / 'status.json'
            captive_conf = tmp / 'captive.conf'
            profile = tmp / 'channelbox-wifi.nmconnection'
            calls = []
            wlan_ip = ['192.168.1.44']

            def runner(args, **kwargs):
                calls.append(args)
                if args[:4] == ['ip', '-4', '-o', 'addr'] and len(args) > 6 and args[6] == 'wlan0':
                    ip = wlan_ip[0]
                    return SimpleNamespace(returncode=0, stdout=f'3: wlan0 inet {ip}/24\n' if ip else '', stderr='')
                if args[:4] == ['nmcli', '-t', '-f', 'SSID,SIGNAL,SECURITY']:
                    return SimpleNamespace(returncode=0, stdout='HomeNet:85:WPA2\n', stderr='')
                return SimpleNamespace(returncode=0, stdout='', stderr='')

            mgr = wifi_setup.WifiSetupManager(status_file, captive_conf, profile, runner=runner)
            with patch.object(wifi_setup, 'current_hostname', return_value='channelbox-6a55'), \
                 patch.object(mgr, 'start_http'), \
                 patch.object(wifi_setup.time, 'sleep'), \
                 patch.object(wifi_setup, 'CONNECT_WAIT', 0.2):
                ok = mgr.connect_to_wifi('HomeNet', 'secretpass123')
                self.assertTrue(ok)
                saved_status = json.loads(status_file.read_text(encoding='utf-8'))
                self.assertEqual(saved_status['mode'], 'connected')
                self.assertTrue(saved_status['fromSetup'])
                self.assertEqual(saved_status['ssid'], 'HomeNet')
                self.assertEqual(saved_status['ipUrl'], 'http://192.168.1.44:8778')
                self.assertEqual(saved_status['localUrl'], 'http://channelbox-6a55.local:8778')

                # Failed connect deletes bad profile and returns to AP mode with error
                wlan_ip[0] = None
                ok2 = mgr.connect_to_wifi('HomeNet', 'wrongpass123')
                self.assertFalse(ok2)
                self.assertFalse(profile.exists())
                ap_status = json.loads(status_file.read_text(encoding='utf-8'))
                self.assertEqual(ap_status['mode'], 'ap')
                self.assertIn('HomeNet', ap_status['error'])
                self.assertEqual(ap_status['apSsid'], 'ChannelBox-6A55')
                self.assertTrue(captive_conf.exists())

                self.assertIn(['rfkill', 'unblock', 'wifi'], calls)
                self.assertIn(['nmcli', 'radio', 'wifi', 'on'], calls)
                add_calls = [c for c in calls if c[:3] == ['nmcli', 'connection', 'add']]
                self.assertTrue(add_calls)
                self.assertIn('802-11-wireless.channel', add_calls[-1])
                self.assertIn('6', add_calls[-1])
                self.assertIn('ipv6.method', add_calls[-1])
                self.assertIn('disabled', add_calls[-1])

    def test_connect_recovers_when_nmcli_reload_times_out(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            status_file = tmp / 'status.json'
            captive_conf = tmp / 'captive.conf'
            profile = tmp / 'channelbox-wifi.nmconnection'

            def runner(args, **kwargs):
                if args == ['nmcli', 'connection', 'reload']:
                    raise subprocess.TimeoutExpired(args, 25)
                if args[:4] == ['ip', '-4', '-o', 'addr'] and len(args) > 6 and args[6] == 'wlan0':
                    return SimpleNamespace(returncode=0, stdout='3: wlan0 inet 192.168.0.153/24\n', stderr='')
                return SimpleNamespace(returncode=0, stdout='', stderr='')

            mgr = wifi_setup.WifiSetupManager(status_file, captive_conf, profile, runner=runner)
            with patch.object(wifi_setup, 'current_hostname', return_value='channelbox-d066'), \
                 patch.object(wifi_setup.time, 'sleep'):
                ok = mgr.connect_to_wifi('HomeNet', 'secretpass123')
            self.assertTrue(ok)
            saved_status = json.loads(status_file.read_text(encoding='utf-8'))
            self.assertEqual(saved_status['mode'], 'connected')
            self.assertEqual(saved_status['ip'], '192.168.0.153')

    def test_hotspot_cancels_on_usb_media_and_times_out_after_five_minutes(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            status_file = tmp / 'status.json'
            captive_conf = tmp / 'captive.conf'
            profile = tmp / 'channelbox-wifi.nmconnection'
            calls = []
            usb_state = [(False, False)]

            def runner(args, **kwargs):
                calls.append(args)
                return SimpleNamespace(returncode=0, stdout='', stderr='')

            mgr = wifi_setup.WifiSetupManager(status_file, captive_conf, profile, runner=runner)
            with patch.object(wifi_setup, 'current_hostname', return_value='channelbox-d066'), \
                 patch.object(mgr, 'start_http'), \
                 patch.object(mgr, 'usb_media_status', side_effect=lambda: usb_state[0]), \
                 patch.object(wifi_setup.time, 'monotonic', side_effect=[100.0, 110.0, 410.0]):
                mgr.start_ap(rescan=False)
                self.assertEqual(mgr.mode, 'ap')

                # Plugging in USB media while in AP cancels hotspot immediately
                usb_state[0] = (True, False)
                mgr.step(startup=False)
                self.assertEqual(mgr.mode, 'usb')
                self.assertIn(['nmcli', 'connection', 'down', wifi_setup.AP_CON_NAME], calls)
                self.assertIn(['nmcli', 'radio', 'wifi', 'off'], calls)

                # Reset back to AP at t=110.0, then advance past AP_TIMEOUT (300s) -> t=410.0
                usb_state[0] = (False, False)
                mgr.start_ap(rescan=False)
                mgr.step(startup=False)
                self.assertEqual(mgr.mode, 'timeout')

                # Plugging in USB even after timeout switches cleanly to USB playback mode
                usb_state[0] = (True, False)
                mgr.step(startup=False)
                self.assertEqual(mgr.mode, 'usb')

    def test_startup_skips_hotspot_when_usb_media_is_already_plugged_in(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            mgr = wifi_setup.WifiSetupManager(
                tmp / 'status.json', tmp / 'captive.conf', tmp / 'wifi.nmconnection',
                runner=lambda args, **kwargs: SimpleNamespace(returncode=0, stdout='', stderr=''),
            )
            with patch.object(mgr, 'usb_media_status', return_value=(True, False)), \
                 patch.object(mgr, 'start_ap') as mock_ap:
                mgr.stopping.set()
                # Verify run() with immediate USB ready enters usb mode without starting AP
                mgr.stopping.clear()
                orig_wait = mgr.stopping.wait
                def stop_soon(t):
                    mgr.stopping.set()
                    return True
                with patch.object(mgr.stopping, 'wait', side_effect=stop_soon):
                    mgr.run()
                self.assertEqual(mgr.mode, 'usb')
                mock_ap.assert_not_called()


if __name__ == '__main__':
    unittest.main()
