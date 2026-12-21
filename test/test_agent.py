import importlib.util
import sys
import io
import json
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from email.message import Message

MODULE=Path(__file__).resolve().parents[1]/'pi/agent.py'
sys.path.insert(0,str(MODULE.parent))
spec=importlib.util.spec_from_file_location('channelbox_agent',MODULE)
agent=importlib.util.module_from_spec(spec);spec.loader.exec_module(agent)

class Upstream:
    status=200
    def __init__(self,body=b'{"ok":true}',content='application/json'):
        self.body=body;self.headers=Message();self.headers['Content-Type']=content;self.headers['Set-Cookie']='channelbox=phone-cookie; HttpOnly'
    def __enter__(self):return self
    def __exit__(self,*args):self.close()
    def read(self,n):return self.body[:n]
    def read1(self,n):data,self.body=self.body[:n],self.body[n:];return data
    def close(self):pass

class ReceiverTests(unittest.TestCase):
    def test_player_start_waits_for_ipc_and_reads_the_running_version_without_a_second_process(self):
        for version,modern in [('mpv v0.40.0',True),('mpv 0.37.0',False)]:
            with tempfile.TemporaryDirectory() as directory:
                player=agent.Mpv({},directory)
                child=Mock(stdout=io.StringIO(''),stderr=io.StringIO(''));child.poll.return_value=None
                with patch.object(agent.subprocess,'run',side_effect=AssertionError('extra mpv process')),\
                     patch.object(agent.subprocess,'Popen',return_value=child) as launch,\
                     patch.object(Path,'exists',return_value=True),\
                     patch.object(agent.time,'sleep'),\
                     patch.object(player,'command',side_effect=[TimeoutError('starting'),version]) as command:
                    self.assertTrue(player.ensure());self.assertEqual(player.modern,modern)
                    self.assertFalse(player.ensure());self.assertEqual(launch.call_count,1)
                    self.assertEqual(command.call_count,2)
                    self.assertEqual(command.call_args.args[0],['get_property','mpv-version'])
                    launched_args=launch.call_args.args[0]
                    launched_env=launch.call_args.kwargs.get('env',{})
                    self.assertEqual(launch.call_args.kwargs.get('stdout'),agent.subprocess.PIPE)
                    self.assertEqual(launch.call_args.kwargs.get('stderr'),agent.subprocess.STDOUT)
                    self.assertEqual(launched_env.get('MALLOC_ARENA_MAX'),'2')
                    self.assertEqual(launched_env.get('MALLOC_TRIM_THRESHOLD_'),'131072')
                    self.assertIn('--force-rgba-osd-rendering=yes',launched_args)
                    self.assertIn('--term-status-msg=',launched_args)
                    self.assertNotIn('--terminal=no',launched_args)
                    self.assertIn('--demuxer-max-bytes=6MiB',launched_args)
                    self.assertIn('--scale=bilinear',launched_args)
                    self.assertIn('--drm-mode=1920x1080@60',launched_args)
                    self.assertIn('--drm-draw-plane=overlay',launched_args)
                    self.assertIn('--drm-drmprime-video-plane=primary',launched_args)
                    self.assertIn('--gpu-dumb-mode=yes',launched_args)
                    self.assertIn('--opengl-pbo=yes',launched_args)
                    self.assertIn('--hr-seek=no',launched_args)
                    self.assertIn('--sid=no',launched_args)
                    self.assertIn('--cache-pause-initial=yes',launched_args)
                    self.assertIn('--cache-pause-wait=0.35',launched_args)
                    self.assertIn('--demuxer-lavf-o=analyzeduration=500000,probesize=524288',launched_args)
                    player.close()

    def test_a_local_api_timeout_keeps_the_loaded_video_and_reconnection_does_not_reload_it(self):
        commands=[]
        player=SimpleNamespace(ensure=lambda:False,command=lambda value:commands.append(value))
        with patch.object(agent,'local_hosts',return_value={'pi.local'}):
            receiver=agent.Agent({'server':'http://127.0.0.1:8779','token':'x'},player)
        desired={'revision':'playing','sequence':1,'session':'same-server','mode':'play','mediaPath':'/Media/film.mp4',
                 'position':12,'feedback':{'power':True,'channel':29,'title':'Film'}}
        receiver.accept_instruction(desired);receiver.selection_changed_at-=1;receiver.apply(desired)
        receiver.boot_registered=True
        with patch.object(receiver,'api',side_effect=TimeoutError('local API is busy')):receiver.poll_instruction()
        self.assertFalse(receiver.connected);self.assertEqual(receiver.revision,'playing')
        self.assertIn('busy',receiver.connection_error)
        with patch.object(receiver,'api',return_value=desired),patch.object(receiver.ir,'configure'):
            receiver.poll_instruction();receiver.apply(desired)
        self.assertTrue(receiver.connected);self.assertEqual(receiver.connection_error,'')
        self.assertEqual(sum(value[0]=='loadfile' for value in commands),1)

    def test_a_brief_player_timeout_retains_the_process_but_a_persistent_timeout_recovers(self):
        for persistent in (False,True):
            player=SimpleNamespace(close=Mock())
            with patch.object(agent,'local_hosts',return_value={'pi.local'}):
                receiver=agent.Agent({'server':'http://127.0.0.1:8779','token':'x'},player)
            receiver.desired={'revision':'playing'};receiver.revision='playing'
            attempts=[]
            def apply(desired):
                attempts.append(1)
                if len(attempts)<(3 if persistent else 2):raise TimeoutError('busy')
                receiver.stopping.set()
            with patch.object(receiver,'apply',side_effect=apply),\
                 patch.object(receiver.stopping,'wait',return_value=False),\
                 patch.object(agent.time,'monotonic',side_effect=[0,8,16]):
                receiver.playback_worker()
            self.assertEqual(player.close.call_count,1 if persistent else 0)
            self.assertEqual(receiver.revision,None if persistent else 'playing')

    def handler(self,path='/',method='GET',origin=None,peer='192.168.0.55',body=b''):
        state=SimpleNamespace(base='http://127.0.0.1:8779',token='device-secret',hosts={'pi.local'},connected=True,display_ready=True,error='',config={},stopping=SimpleNamespace(is_set=lambda:False))
        handler=agent.handler_for(state).__new__(agent.handler_for(state))
        handler.path=path;handler.command=method;handler.client_address=(peer,1234)
        handler.headers=Message();handler.headers['Host']='pi.local:8778';handler.headers['Content-Length']=str(len(body))
        if origin:handler.headers['Origin']=origin
        handler.rfile=io.BytesIO(body);handler.wfile=io.BytesIO();handler.status=None;handler.result_headers={}
        handler.send_response=lambda status:setattr(handler,'status',status)
        handler.send_header=lambda key,value:handler.result_headers.__setitem__(key,value)
        handler.end_headers=lambda:None
        return handler
    def test_phone_ui_proxy_preserves_cookie_and_does_not_grant_the_device_key(self):
        handler=self.handler('/api/status');handler.headers['Cookie']='channelbox=phone-cookie'
        calls=[]
        def open_request(req,timeout):calls.append(req);return Upstream()
        with patch.object(agent.OPENER,'open',side_effect=open_request):handler.dispatch()
        self.assertEqual(handler.status,200);self.assertEqual(calls[0].get_header('Cookie'),'channelbox=phone-cookie')
        self.assertIsNone(calls[0].get_header('Authorization'));self.assertIn('Set-Cookie',handler.result_headers)
        self.assertEqual(handler.result_headers.get('Cache-Control'),'no-store')
    def test_a_phone_disconnect_is_quiet_and_does_not_attempt_a_second_response(self):
        for failure in (BrokenPipeError,ConnectionResetError):
            handler=self.handler('/api/status');responses=[]
            def fail():raise failure('phone disconnected')
            handler.end_headers=fail;handler.send_response=responses.append
            with patch.object(agent.OPENER,'open',return_value=Upstream()):handler.do_GET()
            self.assertEqual(responses,[200]);self.assertTrue(handler.close_connection)
    def test_matching_phone_origin_is_rewritten_only_for_the_upstream_server(self):
        handler=self.handler('/api/control','POST','http://pi.local:8778',body=b'{"action":"power"}')
        calls=[]
        with patch.object(agent.OPENER,'open',side_effect=lambda req,timeout:(calls.append(req) or Upstream())):handler.dispatch()
        self.assertEqual(handler.status,200);self.assertEqual(calls[0].get_header('Origin'),'http://127.0.0.1:8779')
        self.assertEqual(calls[0].data,b'{"action":"power"}')
    def test_foreign_origin_and_host_are_rejected_without_forwarding(self):
        for hostile in ('origin','host'):
            handler=self.handler('/api/control','POST','http://evil.example' if hostile=='origin' else None)
            if hostile=='host':handler.headers.replace_header('Host','evil.example:8778')
            with patch.object(agent.OPENER,'open') as upstream:handler.dispatch();upstream.assert_not_called()
            self.assertIn(handler.status,(403,421))
    def test_transcoded_stream_proxy_is_no_longer_exposed(self):
        handler=self.handler('/stream/12345678-1234-1234-1234-123456789abc')
        with patch.object(agent.OPENER,'open') as upstream:
            handler.dispatch();upstream.assert_not_called()
        self.assertEqual(handler.status,404)
    def test_proxy_does_not_expose_device_apis_or_large_requests(self):
        for path in ('/api/device/state','/private/config.json'):
            handler=self.handler(path);handler.dispatch();self.assertEqual(handler.status,404)
        handler=self.handler('/api/login','POST');handler.headers.replace_header('Content-Length',str(agent.MAX_BODY+1))
        handler.dispatch();self.assertEqual(handler.status,413)
    def test_server_url_rejects_credentials_and_unexpected_paths(self):
        self.assertEqual(agent.server_url('http://127.0.0.1:8779/'),'http://127.0.0.1:8779')
        for bad in ('file:///secret','http://user:password@host/','http://host/path','http://host/?token=x','http://192.168.0.100:8779'):
            with self.assertRaises(ValueError):agent.server_url(bad)
    def test_retirement_status_requires_a_running_display_not_just_a_local_api_connection(self):
        with patch.object(agent,'local_hosts',return_value={'pi.local'}):
            receiver=agent.Agent({'server':'http://127.0.0.1:8779','token':'x'})
        receiver.connected=True
        self.assertFalse(receiver.display_ready)
        receiver.player.process=SimpleNamespace(poll=lambda:None);receiver.revision='loaded'
        self.assertTrue(receiver.display_ready)
        receiver.error='Cannot open HDMI';self.assertFalse(receiver.display_ready)
        handler=self.handler('/agent/status');handler.dispatch()
        self.assertTrue(json.loads(handler.wfile.getvalue())['displayReady'])
    def test_tuning_overlay_places_padded_number_on_right_and_escaped_metadata_on_left(self):
        osd=agent.tuning_osd({'channel':29,'title':r'Show {unsafe} \ title'})
        self.assertIn('029',osd);self.assertIn(r'\an9',osd);self.assertIn(r'\an7',osd)
        self.assertNotIn('{unsafe}',osd);self.assertIn('(unsafe)',osd)
        self.assertIn('Loading...',agent.tuning_osd({'channel':42,'title':''}))
        self.assertIn('02_',agent.tuning_osd({'channel':1,'digits':'02'}))
        self.assertIn('4_',agent.tuning_osd({'channel':1,'digits':'4'}))
        self.assertNotIn('4__',agent.tuning_osd({'channel':1,'digits':'4'}))
    def test_physical_presses_are_queued_without_waiting_for_server_or_video(self):
        with patch.object(agent,'local_hosts',return_value={'pi.local'}):
            receiver=agent.Agent({'server':'http://127.0.0.1:8779','token':'x'})
        with patch.object(receiver,'api') as api:
            for action in ['up','up','down']:receiver.control(action)
            api.assert_not_called()
        self.assertEqual([receiver.controls.get_nowait()['action'] for _ in range(3)],['up','up','down'])

    def test_rapid_presses_update_the_local_layer_before_a_blocked_server_returns(self):
        started = threading.Event()
        release = threading.Event()
        with tempfile.TemporaryDirectory() as directory:
            player = SimpleNamespace(overlay_path=Path(directory) / 'display.json')
            with patch.object(agent, 'local_hosts', return_value={'pi.local'}):
                receiver = agent.Agent({'server':'http://127.0.0.1:8779','token':'x'}, player)
            def instruction(channel, sequence):
                return {'session':'server-one','sequence':sequence,'revision':str(sequence),
                        'mode':'loading','feedback':{'power':True,'channel':channel,'title':'Show '+str(channel)}}
            receiver.display.channels = {n:{'title':'Show '+str(n)} for n in range(1,201)}
            receiver.accept_instruction(instruction(1, 1))
            calls = []
            def send(path, data):
                calls.append(data)
                if len(calls) == 1:
                    started.set()
                    self.assertTrue(release.wait(2))
                else:
                    receiver.stopping.set()
                return {'instruction':instruction(data['channel'],len(calls)+1)}
            receiver.api = send
            receiver.control('up')
            worker = threading.Thread(target=receiver.control_worker, daemon=True)
            worker.start()
            try:
                self.assertTrue(started.wait(1))
                for _ in range(27): receiver.control('up')
                receiver.accept_instruction(instruction(2, 2))
                displayed = json.loads(player.overlay_path.read_text())
                self.assertIn('029', displayed['ass'])
                self.assertIn('Show 29', displayed['ass'])
                self.assertTrue(displayed['loading'])
                release.set()
                worker.join(2)
                self.assertFalse(worker.is_alive())
                self.assertEqual([call['channel'] for call in calls], [2,29])
                receiver.accept_instruction(instruction(2,2))
                self.assertEqual(receiver.display.feedback['channel'],29)
            finally:
                release.set()
                receiver.stopping.set()
                worker.join(2)

    def test_an_unfinished_load_keeps_the_surface_and_only_the_settled_channel_loads(self):
        commands = []
        player = SimpleNamespace(ensure=lambda:False, command=lambda command:commands.append(command))
        with patch.object(agent,'local_hosts',return_value={'pi.local'}):
            receiver = agent.Agent({'server':'http://127.0.0.1:8779','token':'x'},player)
        desired = {'revision':'pending','mode':'loading','playId':None,'feedback':{'power':True,'channel':29}}
        receiver.accept_instruction(desired)
        receiver.apply(desired)
        self.assertNotIn(['stop'], commands)
        desired = {**desired,'revision':'ready','mode':'play','mediaPath':'/home/rplue/Media/test.mkv','position':12,'playId':'12345678-1234-1234-1234-123456789abc'}
        receiver.accept_instruction(desired)
        receiver.apply(desired)
        self.assertFalse(any(command[0]=='loadfile' for command in commands))
        receiver.selection_changed_at -= 1
        receiver.apply(desired)
        self.assertEqual(sum(command[0]=='loadfile' for command in commands),1)
    def test_loading_properties_can_be_unavailable_without_reloading_or_closing_the_player(self):
        class Player:
            def __init__(self): self.commands=[]; self.ready=False
            def ensure(self): return False
            def command(self,command):
                self.commands.append(command)
                if command==['get_property','path']:
                    return '/home/rplue/Media/test.mkv'
                if command==['get_property','time-pos']:
                    if not self.ready: raise RuntimeError('mpv: property unavailable')
                    return 1.25
        player=Player()
        with patch.object(agent,'local_hosts',return_value={'pi.local'}):
            receiver=agent.Agent({'server':'http://127.0.0.1:8779','token':'x'},player)
        desired={'revision':'loading','playId':'12345678-1234-1234-1234-123456789abc','mode':'play','mediaPath':'/home/rplue/Media/test.mkv','position':12,'feedback':{'power':True,'channel':29}}
        receiver.apply(desired);receiver.apply(desired)
        self.assertIsNone(receiver.playing_revision)
        self.assertEqual(sum(command[0]=='loadfile'for command in player.commands),1)
        player.ready=True;receiver.apply(desired);self.assertEqual(receiver.playing_revision,'loading')
    def test_channel_switch_clears_previous_frame_and_waits_for_seek_and_core_idle(self):
        class Player:
            def __init__(self,overlay_path):
                self.commands=[]; self.seeking=True; self.core_idle=True; self.overlay_path=overlay_path
            def ensure(self): return False
            def command(self,command):
                self.commands.append(command)
                if command==['get_property','path']: return '/home/rplue/Media/next.mkv'
                if command==['get_property','time-pos']: return 12.0
                if command==['get_property','seeking']: return self.seeking
                if command==['get_property','core-idle']: return self.core_idle
        with tempfile.TemporaryDirectory() as directory:
            player=Player(Path(directory)/'display.json')
            with patch.object(agent,'local_hosts',return_value={'pi.local'}):
                receiver=agent.Agent({'server':'http://127.0.0.1:8779','token':'x'},player)
            desired={'revision':'next','playId':'p1','mode':'play','mediaPath':'/home/rplue/Media/next.mkv','position':12,'feedback':{'power':True,'channel':5,'title':'Next'}}
            receiver.accept_instruction(desired); receiver.selection_changed_at -= 1
            receiver.apply(desired)
            stop_idx=player.commands.index(['stop'])
            refresh_idx=player.commands.index(['script-message','channelbox-overlay-refresh'])
            load_idx=next(i for i,c in enumerate(player.commands) if c[0]=='loadfile')
            self.assertLess(stop_idx,load_idx)
            self.assertLess(refresh_idx,load_idx)
            self.assertIsNone(receiver.playing_revision)
            self.assertTrue(json.loads(player.overlay_path.read_text())['loading'])
            player.seeking=False
            receiver.apply(desired)
            self.assertIsNone(receiver.playing_revision)
            player.core_idle=False
            receiver.apply(desired)
            self.assertEqual(receiver.playing_revision,'next')
            self.assertFalse(json.loads(player.overlay_path.read_text())['loading'])
    def test_optional_property_does_not_mask_transport_or_other_player_errors(self):
        player=SimpleNamespace(command=lambda command:(_ for _ in ()).throw(RuntimeError('mpv disconnected')))
        with self.assertRaisesRegex(RuntimeError,'disconnected'):agent.optional_property(player,'time-pos')
    def test_fast_load_does_not_seek_twice_but_a_slow_load_catches_up_to_the_live_clock(self):
        for position,should_seek in ((12.2,False),(2,True)):
            commands=[]
            def command(value):
                commands.append(value)
                if value==['get_property','time-pos']:return position
                if value==['get_property','path']:return '/home/rplue/Media/test.mkv'
            player=SimpleNamespace(ensure=lambda:False,command=command)
            with patch.object(agent,'local_hosts',return_value={'pi.local'}):
                receiver=agent.Agent({'server':'http://127.0.0.1:8779','token':'x'},player)
            receiver.apply({'revision':'one','mode':'play','mediaPath':'/home/rplue/Media/test.mkv','position':12,'feedback':{'power':True,'channel':1}})
            self.assertEqual(any(c[0]=='seek' for c in commands),should_seek)
            if should_seek:
                self.assertTrue(any(c[0]=='seek' and c[2]=='absolute+keyframes' for c in commands))
    def test_health_queries_are_limited_to_once_per_second_while_controls_can_keep_polling(self):
        commands=[]
        player=SimpleNamespace(ensure=lambda:False,command=lambda value:(commands.append(value) or (2 if value[-1]=='time-pos' else (True if value[-1]=='vo-configured' else False))))
        with patch.object(agent,'local_hosts',return_value={'pi.local'}):
            receiver=agent.Agent({'server':'http://127.0.0.1:8779','token':'x'},player)
        receiver.revision=receiver.playing_revision='one';receiver.loaded_at=0
        with patch.object(agent.time,'monotonic',return_value=100):
            for _ in range(20):receiver.apply({'revision':'one','mode':'play'})
        self.assertEqual(commands.count(['get_property','time-pos']),1)
    def test_buttons_are_optional_and_stream_revisions_do_not_reload_repeatedly(self):
        class Player:
            def __init__(self):self.commands=[];self.restarted=False
            def ensure(self):restarted,self.restarted=self.restarted,False;return restarted
            def command(self,command):self.commands.append(command)
        player=Player()
        with patch.object(agent,'local_hosts',return_value={'pi.local'}),patch.object(agent,'GuideStreamServer',None):
            receiver=agent.Agent({'server':'http://127.0.0.1:8779','token':'x','buttons':False},player)
        receiver.setup_buttons();self.assertEqual(receiver.buttons,[])
        desired={'revision':'one','playId':'12345678-1234-1234-1234-123456789abc','mode':'play','mediaPath':'/home/rplue/Media/test.mkv','position':12,'overlayRevision':1,'overlay':'Channel 1'}
        receiver.apply(desired);receiver.apply(desired)
        self.assertEqual(sum(c[0]=='loadfile' for c in player.commands),1)
        self.assertTrue(any(c[0]=='loadfile' and c[1]=='/home/rplue/Media/test.mkv' for c in player.commands));self.assertNotIn('device-secret',str(player.commands))
        player.restarted=True;receiver.apply(desired)
        self.assertEqual(sum(c[0]=='loadfile' for c in player.commands),2)
        self.assertFalse(any(c[:2]==['script-message','channelbox-guide'] for c in player.commands))
        receiver.apply({**desired,'revision':'guide','playId':None,'mode':'guide','guidePath':'/run/guide.json','feedback':{'power':True,'channel':42}})
        self.assertEqual(player.commands[-1],['script-message','channelbox-guide','/run/guide.json'])
        receiver.apply({**desired,'revision':'two','playId':None,'mode':'standby'})
        self.assertEqual(player.commands[-2:], [['script-message','channelbox-guide',''], ['stop']])

    def test_rapid_channel_flips_refresh_overlay_immediately_and_coalesce_loadfile(self):
        commands = []
        player = SimpleNamespace(ensure=lambda: False, command=lambda cmd: commands.append(cmd))
        with patch.object(agent, 'local_hosts', return_value={'pi.local'}):
            receiver = agent.Agent({'server': 'http://127.0.0.1:8779', 'token': 'x'}, player)
        now = [10.0]
        with patch.object(agent.time, 'monotonic', side_effect=lambda: now[0]):
            desired1 = {'session': 's', 'sequence': 1, 'revision': 'r1', 'mode': 'play',
                        'mediaPath': '/Media/ch1.mp4', 'position': 5,
                        'feedback': {'power': True, 'channel': 1, 'title': 'Show 1'}}
            receiver.accept_instruction(desired1)
            receiver.playing_revision = 'r1'
            receiver.revision = 'r1'
            receiver._last_overlay_state = (receiver.display.generation, receiver.display.loading, receiver.display.splash)

            now[0] = 10.2
            receiver.control('up')
            self.assertTrue(receiver.wake_playback.is_set())
            self.assertTrue(receiver.rapid_flip)
            # Even before control_ack arrives, apply() pauses active playback and refreshes overlay immediately.
            receiver.apply(desired1)
            self.assertIn(['set_property', 'pause', True], commands)
            self.assertIn(['script-message', 'channelbox-overlay-refresh'], commands)
            self.assertEqual(sum(c[0] == 'loadfile' for c in commands), 0)

            # Second rapid flip stays held for 0.45s settle window without firing intermediate loadfile.
            now[0] = 10.4
            desired2 = {'session': 's', 'sequence': 2, 'revision': 'r2', 'mode': 'play',
                        'mediaPath': '/Media/ch3.mp4', 'position': 9,
                        'feedback': {'power': True, 'channel': 3, 'title': 'Show 3'}}
            receiver.accept_instruction(desired2, acknowledged=1)
            now[0] = 10.6
            receiver.apply(desired2)
            self.assertEqual(sum(c[0] == 'loadfile' for c in commands), 0)

            now[0] = 10.90
            receiver.apply(desired2)
            self.assertEqual(sum(c[0] == 'loadfile' for c in commands), 1)
            self.assertTrue(any(c[0] == 'loadfile' and c[1] == '/Media/ch3.mp4' for c in commands))
            self.assertTrue(receiver._loading_active)

            # A flip while loadfile is in flight immediately cancels the stale loadfile with stop + overlay refresh.
            commands.clear()
            now[0] = 11.1
            receiver.control('up')
            receiver.apply(desired2)
            self.assertEqual(commands[:2], [['stop'], ['script-message', 'channelbox-overlay-refresh']])
            self.assertFalse(receiver._loading_active)

    def test_loading_clear_pushes_immediate_overlay_refresh(self):
        class Player:
            def __init__(self): self.commands = []
            def ensure(self): return False
            def command(self, cmd):
                self.commands.append(cmd)
                if cmd == ['get_property', 'path']: return '/Media/show.mp4'
                if cmd == ['get_property', 'time-pos']: return 12.0
                if cmd == ['get_property', 'seeking']: return False
                if cmd == ['get_property', 'core-idle']: return False
        player = Player()
        with patch.object(agent, 'local_hosts', return_value={'pi.local'}):
            receiver = agent.Agent({'server': 'http://127.0.0.1:8779', 'token': 'x'}, player)
        desired = {'revision': 'r1', 'mode': 'play', 'mediaPath': '/Media/show.mp4', 'position': 12,
                   'feedback': {'power': True, 'channel': 4, 'title': 'Show'}}
        receiver.accept_instruction(desired)
        receiver.selection_changed_at -= 1
        receiver.apply(desired)
        self.assertEqual(receiver.playing_revision, 'r1')
        self.assertFalse(receiver.display.loading)
        self.assertEqual(player.commands[-1], ['script-message', 'channelbox-overlay-refresh'])

    def test_guide_transitions_clear_guide_on_empty_loading_and_play_modes(self):
        commands = []
        player = SimpleNamespace(ensure=lambda: False, command=lambda cmd: commands.append(cmd))
        with patch.object(agent, 'local_hosts', return_value={'pi.local'}), patch.object(agent, 'GuideStreamServer', None):
            receiver = agent.Agent({'server': 'http://127.0.0.1:8779', 'token': 'x'}, player)
        guide_req = {'revision': 'g1', 'mode': 'guide', 'guidePath': '/run/guide.json',
                     'feedback': {'power': True, 'channel': 42, 'title': 'TV Guide'}}
        receiver.apply(guide_req)
        self.assertTrue(receiver.in_guide)
        stop_idx = commands.index(['stop'])
        unpause_idx = commands.index(['set_property', 'pause', False])
        guide_idx = commands.index(['script-message', 'channelbox-guide', '/run/guide.json'])
        self.assertLess(stop_idx, unpause_idx)
        self.assertLess(unpause_idx, guide_idx)

        commands.clear()
        empty_req = {'revision': 'e1', 'mode': 'empty', 'playId': None,
                     'feedback': {'power': True, 'channel': 43, 'title': 'Empty'}}
        receiver.apply(empty_req)
        self.assertFalse(receiver.in_guide)
        self.assertIn(['script-message', 'channelbox-guide', ''], commands)

        commands.clear()
        guide_req2 = {'revision': 'g2', 'mode': 'guide', 'guidePath': '/run/guide.json',
                      'feedback': {'power': True, 'channel': 42, 'title': 'TV Guide'}}
        receiver.apply(guide_req2)
        self.assertTrue(receiver.in_guide)
        commands.clear()
        play_req = {'revision': 'p1', 'mode': 'play', 'mediaPath': '/Media/show.mkv', 'position': 5,
                    'feedback': {'power': True, 'channel': 44, 'title': 'Show'}}
        receiver.apply(play_req)
        self.assertFalse(receiver.in_guide)
        clear_idx = commands.index(['script-message', 'channelbox-guide', ''])
        load_idx = next(i for i, cmd in enumerate(commands) if cmd[0] == 'loadfile')
        self.assertLess(clear_idx, load_idx)

    def test_guide_stream_mode_activates_rawvideo_and_deactivates_on_exit(self):
        class FakeGuideStream:
            def __init__(self):
                self.activated = []
                self.deactivated = 0
                self.closed = 0
            def activate(self, path, music_path=None):
                self.activated.append((path, music_path))
                self._music = music_path
                return 'http://127.0.0.1:19999/secret/guide.raw?gen=1'
            def music_url(self):
                return 'http://127.0.0.1:19999/secret/guide.mp3?gen=1' if getattr(self, '_music', None) else None
            def deactivate(self):
                self.deactivated += 1
            def close(self):
                self.closed += 1

        commands = []
        player = SimpleNamespace(ensure=lambda: False, modern=True, command=lambda cmd: commands.append(cmd))
        stream = FakeGuideStream()
        with patch.object(agent, 'local_hosts', return_value={'pi.local'}):
            receiver = agent.Agent({'server': 'http://127.0.0.1:8779', 'token': 'x'}, player, guide_stream=stream)

        guide_req = {'revision': 'g1', 'mode': 'guide', 'guidePath': '/run/channelbox-core/guide.json',
                     'feedback': {'power': True, 'channel': 42, 'title': 'TV GUIDE'}}
        receiver.apply(guide_req)
        self.assertEqual(stream.activated, [('/run/channelbox-core/guide.json', None)])
        self.assertTrue(receiver.in_guide)
        self.assertEqual(receiver._guide_mode, 'stream')
        load_cmds = [c for c in commands if c[0] == 'loadfile']
        self.assertEqual(len(load_cmds), 1)
        self.assertEqual(load_cmds[0][1], 'http://127.0.0.1:19999/secret/guide.raw?gen=1')
        self.assertIn('demuxer=rawvideo', load_cmds[0][-1])
        self.assertIn('demuxer-rawvideo-mp-format=yuv420p', load_cmds[0][-1])
        self.assertIn('demuxer-rawvideo-fps=20', load_cmds[0][-1])
        self.assertIn('cache=yes,cache-secs=0.3', load_cmds[0][-1])
        self.assertIn(['set_property', 'pause', False], commands)

        # Exit guide to video playback -> deactivates stream and loads video
        commands.clear()
        play_req = {'revision': 'p1', 'mode': 'play', 'mediaPath': '/Media/show.mkv', 'position': 5,
                    'feedback': {'power': True, 'channel': 1, 'title': 'Show 1'}}
        receiver.apply(play_req)
        self.assertEqual(stream.deactivated, 1)
        self.assertFalse(receiver.in_guide)
        self.assertIsNone(receiver._guide_mode)
        self.assertTrue(any(c[0] == 'loadfile' and c[1] == '/Media/show.mkv' for c in commands))

        # Enter guide again, then exit to empty & rapid-flip -> stops stream cleanly
        commands.clear()
        receiver.apply({**guide_req, 'revision': 'g2'})
        self.assertTrue(receiver.in_guide)
        commands.clear()
        receiver.apply({'revision': 'e1', 'mode': 'empty', 'playId': None,
                        'feedback': {'power': True, 'channel': 43, 'title': 'Empty'}})
        self.assertEqual(stream.deactivated, 2)
        self.assertIn(['stop'], commands)
        self.assertFalse(receiver.in_guide)

        # Rapid flip while in stream guide stops rawvideo immediately before loadfile
        commands.clear()
        receiver.apply({**guide_req, 'revision': 'g3'})
        self.assertTrue(receiver.in_guide)
        receiver._last_overlay_state = (receiver.display.generation, receiver.display.loading, receiver.display.splash)
        commands.clear()
        receiver.control('up')
        receiver.apply({**guide_req, 'revision': 'g3'})
        self.assertEqual(stream.deactivated, 3)
        self.assertEqual(commands[:2], [['stop'], ['script-message', 'channelbox-overlay-refresh']])
        self.assertFalse(receiver.in_guide)

    def test_power_on_preview_sets_splash_screen_and_gpio_hold_resets_lineup(self):
        with tempfile.TemporaryDirectory() as directory:
            overlay_path = Path(directory) / 'display.json'
            display = agent.TuningDisplay(overlay_path)
            display.channels = {7: {'title': 'Cheers'}}
            display.feedback = {'power': False, 'channel': 7, 'title': 'Cheers'}
            intent = display.preview('power')
            self.assertEqual(intent, {'action': 'power'})
            payload = json.loads(overlay_path.read_text())
            self.assertTrue(payload['power'])
            self.assertTrue(payload['loading'])
            self.assertEqual(payload['splash'], 'boot')
            self.assertEqual(payload['channel'], 7)

            display.preview('up')
            self.assertEqual(json.loads(overlay_path.read_text())['splash'], '')

            display.preview('new-lineup')
            payload = json.loads(overlay_path.read_text())
            self.assertEqual(payload['splash'], 'fresh')
            self.assertEqual(payload['channel'], 1)

        created = []
        class FakeButton:
            def __init__(self, pin, **kwargs):
                self.pin = pin; self.kwargs = kwargs
                self.when_pressed = None; self.when_held = None; self.when_released = None
                created.append(self)
        player = SimpleNamespace(overlay_path=Path(tempfile.gettempdir()) / 'cb-test-power.json', ensure=lambda: False, command=lambda cmd: None)
        with patch.object(agent, 'local_hosts', return_value={'pi.local'}):
            receiver = agent.Agent({'server': 'http://127.0.0.1:8779', 'token': 'x', 'buttons': True}, player)
        fake_gpiozero = SimpleNamespace(Button=FakeButton)
        with patch.dict(sys.modules, {'gpiozero': fake_gpiozero}):
            receiver.setup_buttons()
        power_pins = {b.pin: b for b in created if b.pin in (3, 17)}
        self.assertEqual(set(power_pins.keys()), {3, 17})
        for power_btn in power_pins.values():
            self.assertEqual(power_btn.kwargs.get('hold_time'), 4)
            self.assertFalse(power_btn.kwargs.get('hold_repeat'))

        # Short press on GPIO 3 toggles standby/power once without triggering shutdown
        power_pins[3].when_pressed()
        power_pins[3].when_released()
        self.assertEqual(receiver.controls.get_nowait()['action'], 'power')

        # Holding GPIO 3 (or GPIO 17) for 4s triggers safe shutdown and suppresses release power toggle
        with patch.object(agent.subprocess, 'run') as power_run:
            power_pins[3].when_pressed()
            power_pins[3].when_held()
            power_pins[3].when_released()
            self.assertTrue(receiver.controls.empty())
            self.assertEqual(receiver.display.splash, 'shutdown')
            power_run.assert_called_once()
            self.assertIn('poweroff', power_run.call_args.args[0])
        try: player.overlay_path.unlink()
        except OSError: pass

        handler = self.handler('/remote')
        with patch.object(agent.OPENER, 'open', return_value=Upstream(b'<html></html>', 'text/html')):
            handler.dispatch()
        self.assertEqual(handler.status, 200)

    def test_wifi_status_overlay_dismisses_on_control_and_handler_refreshes_hosts(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            status_path = tmp / 'wifi-status.json'
            status_path.write_text(json.dumps({
                'mode': 'connected', 'fromSetup': True, 'connectedAt': 1000.0,
                'ssid': 'HomeWifi', 'ipUrl': 'http://192.168.1.50:8778', 'localUrl': 'http://channelbox-1234.local:8778',
            }), encoding='utf-8')
            player = SimpleNamespace(overlay_path=tmp / 'display.json', ensure=lambda: False, command=lambda cmd: None)
            with patch.object(agent, 'local_hosts', return_value={'pi.local'}):
                receiver = agent.Agent({'server': 'http://127.0.0.1:8779', 'token': 'x'}, player, wifi_status_path=status_path)
            receiver.accept_instruction({'session': 's', 'sequence': 1, 'revision': 'r1', 'mode': 'standby',
                                         'pairingCode': 'PAIR1234', 'feedback': {'power': False, 'channel': 1}})
            with patch.object(agent.time, 'time', return_value=1005.0):
                receiver.update_wifi_status()
            displayed = json.loads(player.overlay_path.read_text())
            self.assertEqual(displayed['wifi']['mode'], 'connected')
            self.assertEqual(displayed['wifi']['ssid'], 'HomeWifi')
            self.assertNotIn('pairingCode', displayed['wifi'])
            self.assertIn('channelbox-1234.local', displayed['networkHint'])

            receiver.control('power')
            displayed_after = json.loads(player.overlay_path.read_text())
            self.assertEqual(displayed_after['wifi'], {})

        with patch.object(agent, 'local_hosts', side_effect=[{'pi.local'}, {'pi.local', '192.168.1.50'}]):
            receiver2 = agent.Agent({'server': 'http://127.0.0.1:8779', 'token': 'x'})
            handler = agent.handler_for(receiver2).__new__(agent.handler_for(receiver2))
            handler.headers = Message(); handler.headers['Host'] = '192.168.1.50:8778'
            with patch.object(agent.time, 'monotonic', return_value=10.0):
                self.assertTrue(handler.allowed())

    def test_guide_music_streams_via_audio_file_option_and_proxy_allows_mp3_upload_size(self):
        class MusicGuideStream:
            def __init__(self):
                self.activated = []
            def activate(self, path, music_path=None):
                self.activated.append((path, music_path))
                self._has = bool(music_path)
                return 'http://127.0.0.1:19999/s/guide.raw?gen=1'
            def music_url(self):
                return 'http://127.0.0.1:19999/s/guide.mp3?gen=1' if self._has else None

        with tempfile.TemporaryDirectory() as directory:
            mp3 = Path(directory) / 'guide-music.mp3'
            mp3.write_bytes(b'ID3\x03\x00\x00\x00\x00\x00\x00\xff\xfb\x90\x64' + b'\x00' * 32)
            commands = []
            player = SimpleNamespace(ensure=lambda: False, modern=True, command=lambda cmd: commands.append(cmd))
            stream = MusicGuideStream()
            with patch.object(agent, 'local_hosts', return_value={'pi.local'}):
                receiver = agent.Agent({'server': 'http://127.0.0.1:8779', 'token': 'x'}, player, guide_stream=stream)
            receiver.apply({
                'revision': 'gm1', 'mode': 'guide',
                'guidePath': '/run/channelbox-core/guide.json',
                'guideMusicPath': str(mp3),
                'feedback': {'power': True, 'channel': 42, 'title': 'TV GUIDE'},
            })
            load_cmd = next(c for c in commands if c[0] == 'loadfile')
            self.assertIn('audio-file=http://127.0.0.1:19999/s/guide.mp3?gen=1,aid=auto', load_cmd[-1])

        upload = self.handler('/api/guide-music', 'POST', 'http://pi.local:8778', body=b'ID3' + b'\x00' * 16)
        upload.headers.replace_header('Content-Length', str(agent.MAX_BODY + 1024))
        upload.headers['X-ChannelBox-Filename'] = 'theme.mp3'
        calls = []
        def open_upload(req, timeout):
            calls.append((req, timeout))
            return Upstream(b'{"ok":true}')
        upload.rfile = io.BytesIO(b'ID3' + b'\x00' * (agent.MAX_BODY + 1024 - 3))
        with patch.object(agent.OPENER, 'open', side_effect=open_upload):
            upload.dispatch()
        self.assertEqual(upload.status, 200)
        self.assertEqual(calls[0][1], 30)
        self.assertEqual(calls[0][0].get_header('X-channelbox-filename'), 'theme.mp3')

    def test_empty_media_displays_pairing_screen_until_guide_or_media_added(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            wifi_file = tmp / 'wifi.json'
            wifi_file.write_text(json.dumps({
                'mode': 'connected',
                'ssid': 'HomeNet',
                'localUrl': 'http://channelbox-d066.local:8778',
                'ipUrl': 'http://192.168.0.153:8778',
                'fromSetup': False,
                'connectedAt': 100.0,
            }), encoding='utf-8')
            player = SimpleNamespace(overlay_path=tmp / 'display.json', ensure=lambda: False, command=lambda cmd: None)
            with patch.object(agent, 'local_hosts', return_value={'channelbox-d066.local'}):
                receiver = agent.Agent({'server': 'http://127.0.0.1:8779', 'token': 'x'}, player, guide_stream=False, wifi_status_path=wifi_file)

            receiver.accept_instruction({
                'session': 's1', 'sequence': 1, 'revision': 'r1',
                'mode': 'standby', 'mediaCount': 0,
                'feedback': {'power': False, 'channel': 1, 'title': 'Standby'},
            })
            state1 = json.loads(player.overlay_path.read_text())
            self.assertEqual(state1['wifi']['mode'], 'media')
            self.assertNotIn('pairingCode', state1['wifi'])
            self.assertEqual(state1['wifi']['ipUrl'], 'http://192.168.0.153:8778')
            self.assertEqual(state1['wifi']['localUrl'], 'http://channelbox-d066.local:8778')

            receiver.accept_instruction({
                'session': 's1', 'sequence': 2, 'revision': 'r2',
                'mode': 'empty', 'mediaCount': 0,
                'feedback': {'power': True, 'channel': 1, 'title': 'Add media'},
            })
            receiver.control('power')
            state2 = json.loads(player.overlay_path.read_text())
            self.assertEqual(state2['wifi']['mode'], 'media')
            self.assertNotIn('pairingCode', state2['wifi'])

            receiver.accept_instruction({
                'session': 's1', 'sequence': 3, 'revision': 'r3',
                'mode': 'guide', 'mediaCount': 0, 'pairingCode': '0A09CF513A55',
                'guidePath': '/run/channelbox-core/guide.json',
                'feedback': {'power': True, 'channel': 42, 'title': 'TV GUIDE'},
            }, acknowledged=receiver.control_serial)
            state3 = json.loads(player.overlay_path.read_text())
            self.assertEqual(state3['wifi'], {})

            receiver.accept_instruction({
                'session': 's1', 'sequence': 4, 'revision': 'r4',
                'mode': 'play', 'mediaCount': 3, 'pairingCode': '0A09CF513A55',
                'mediaPath': '/media/show.mp4',
                'feedback': {'power': True, 'channel': 1, 'title': 'Show'},
            }, acknowledged=receiver.control_serial)
            state4 = json.loads(player.overlay_path.read_text())
            self.assertEqual(state4['wifi'], {})

            receiver.accept_instruction({
                'session': 's1', 'sequence': 5, 'revision': 'r5',
                'mode': 'empty', 'mediaCount': 0, 'pairingCode': '0A09CF513A55',
                'feedback': {'power': True, 'channel': 1, 'title': 'Add media'},
            }, acknowledged=receiver.control_serial)
            wifi_file.write_text(json.dumps({'mode': 'timeout', 'localUrl': 'http://channelbox-d066.local:8778'}), encoding='utf-8')
            receiver.update_wifi_status()
            state5 = json.loads(player.overlay_path.read_text())
            self.assertEqual(state5['wifi']['mode'], 'timeout')

            wifi_file.write_text(json.dumps({'mode': 'usb'}), encoding='utf-8')
            receiver.update_wifi_status()
            state6 = json.loads(player.overlay_path.read_text())
            self.assertEqual(state6['wifi'], {})

    def test_wifi_status_refresh_during_load_does_not_stop_inflight_loadfile(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            player = SimpleNamespace(overlay_path=tmp / 'display.json', ensure=lambda: False, command=Mock())
            with patch.object(agent, 'local_hosts', return_value={'pi.local'}):
                receiver = agent.Agent({'server': 'http://127.0.0.1:8779', 'token': 'x'}, player, guide_stream=False)
            desired = {
                'revision': 'r1', 'playId': 'p1', 'mode': 'play', 'mediaCount': 1,
                'mediaPath': '/media/show.mp4', 'position': 5,
                'feedback': {'power': True, 'channel': 1, 'title': 'Show'},
            }
            receiver.accept_instruction(desired)
            receiver.selection_changed_at -= 1
            def side_effect(cmd):
                if cmd == ['get_property', 'path']:
                    return None
                return None
            player.command.side_effect = side_effect
            receiver.apply(desired)
            self.assertTrue(receiver._loading_active)
            stop_count = player.command.call_args_list.count(unittest.mock.call(['stop']))

            self.assertTrue(receiver.display.set_wifi({}, 'http://192.168.0.153:8778'))
            receiver.apply(desired)
            self.assertEqual(player.command.call_args_list.count(unittest.mock.call(['stop'])), stop_count)
            self.assertIn(unittest.mock.call(['script-message', 'channelbox-overlay-refresh']), player.command.call_args_list)
            self.assertTrue(receiver._loading_active)

    def test_wifi_backdrop_is_suppressed_while_video_is_playing(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            wifi_file = tmp / 'wifi.json'
            player = SimpleNamespace(overlay_path=tmp / 'display.json', ensure=lambda: False, command=lambda cmd: None)
            with patch.object(agent, 'local_hosts', return_value={'channelbox-d066.local'}):
                receiver = agent.Agent({'server': 'http://127.0.0.1:8779', 'token': 'x'}, player, guide_stream=False, wifi_status_path=wifi_file)
            receiver.accept_instruction({
                'session': 's1', 'sequence': 1, 'revision': 'r1',
                'mode': 'play', 'mediaCount': 5, 'pairingCode': '0A09CF513A55',
                'mediaPath': '/media/movie.mp4',
                'feedback': {'power': True, 'channel': 1, 'title': 'Movie'},
            })
            for payload in (
                {'mode': 'ap', 'apSsid': 'ChannelBox-D066'},
                {'mode': 'timeout'},
                {'mode': 'connected', 'ssid': 'HomeNet', 'fromSetup': True, 'connectedAt': agent.time.time()},
            ):
                wifi_file.write_text(json.dumps(payload), encoding='utf-8')
                receiver.update_wifi_status()
                self.assertEqual(receiver.display.wifi, {}, payload)

    def test_loading_waits_for_vo_configured_and_health_check_restarts_audio_only_playback(self):
        class Player:
            def __init__(self, overlay_path):
                self.overlay_path = overlay_path
                self.vo_configured = False
                self.commands = []
            def ensure(self): return False
            def command(self, cmd):
                self.commands.append(cmd)
                if cmd == ['get_property', 'path']: return '/media/movie.mp4'
                if cmd == ['get_property', 'time-pos']: return 5.0
                if cmd == ['get_property', 'seeking']: return False
                if cmd == ['get_property', 'core-idle']: return False
                if cmd == ['get_property', 'vo-configured']: return self.vo_configured
                if cmd == ['get_property', 'idle-active']: return False
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            player = Player(tmp / 'display.json')
            with patch.object(agent, 'local_hosts', return_value={'pi.local'}):
                receiver = agent.Agent({'server': 'http://127.0.0.1:8779', 'token': 'x'}, player, guide_stream=False)
            desired = {
                'revision': 'r1', 'playId': 'p1', 'mode': 'play', 'mediaCount': 1,
                'mediaPath': '/media/movie.mp4', 'position': 5,
                'feedback': {'power': True, 'channel': 1, 'title': 'Movie'},
            }
            receiver.accept_instruction(desired)
            receiver.selection_changed_at -= 1
            receiver.apply(desired)
            self.assertIsNone(receiver.playing_revision)
            self.assertTrue(json.loads(player.overlay_path.read_text())['loading'])

            receiver.loaded_at = agent.time.monotonic() - 15
            receiver.next_health_check = 0
            with self.assertRaisesRegex(RuntimeError, 'Video output did not configure'):
                receiver.apply(desired)

            player.vo_configured = True
            receiver.loaded_at = agent.time.monotonic()
            receiver.apply(desired)
            self.assertEqual(receiver.playing_revision, 'r1')
            self.assertFalse(json.loads(player.overlay_path.read_text())['loading'])

    def test_guide_music_volume_adjusts_live_and_resets_for_normal_channels(self):
        class MusicGuideStream:
            def activate(self, guide, music_path=None, music_started_at=0, music_duration=0):
                return 'http://127.0.0.1:19999/s/guide.raw?gen=1'
            def deactivate(self):
                pass
            def music_url(self):
                return 'http://127.0.0.1:19999/s/guide.mp3?gen=1'

        with tempfile.TemporaryDirectory() as directory:
            mp3 = Path(directory) / 'guide-music.mp3'
            mp3.write_bytes(b'ID3\x03\x00\x00\x00\x00\x00\x00\xff\xfb\x90\x64' + b'\x00' * 32)
            commands = []
            player = SimpleNamespace(ensure=lambda: False, modern=True, command=lambda cmd: commands.append(cmd))
            with patch.object(agent, 'local_hosts', return_value={'pi.local'}):
                receiver = agent.Agent({'server': 'http://127.0.0.1:8779', 'token': 'x'}, player, guide_stream=MusicGuideStream())

            guide_cmd = {
                'revision': 'gm-vol', 'mode': 'guide',
                'guidePath': '/run/channelbox-core/guide.json',
                'guideMusicPath': str(mp3),
                'guideMusicVolume': 35,
                'feedback': {'power': True, 'channel': 42, 'title': 'TV GUIDE'},
            }
            receiver.accept_instruction({**guide_cmd, 'session': 's1', 'sequence': 1})
            receiver.apply(guide_cmd)
            self.assertIn(['set_property', 'volume', 35], commands)

            # Live volume change (including 0% mute) must not reload the guide stream
            load_count = sum(1 for c in commands if c[0] == 'loadfile')
            guide_muted = {**guide_cmd, 'guideMusicVolume': 0}
            receiver.accept_instruction({**guide_muted, 'session': 's1', 'sequence': 2})
            receiver.apply(guide_muted)
            self.assertEqual(sum(1 for c in commands if c[0] == 'loadfile'), load_count)
            self.assertIn(['set_property', 'volume', 0], commands)

            # Switching back to a normal channel restores volume to 100
            play_cmd = {
                'session': 's1', 'sequence': 3, 'revision': 'ch1', 'mode': 'play',
                'mediaPath': '/Media/show.mp4', 'position': 10,
                'feedback': {'power': True, 'channel': 1, 'title': 'Show'},
            }
            receiver.accept_instruction(play_cmd)
            receiver.selection_changed_at -= 1
            receiver.apply(play_cmd)
            self.assertIn(['set_property', 'volume', 100], commands)

    def test_subtitles_toggle_live_system_action_splash_and_health_parsing(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            commands = []
            player = SimpleNamespace(overlay_path=tmp / 'display.json', ensure=lambda: False, command=lambda cmd: commands.append(cmd))
            with patch.object(agent, 'local_hosts', return_value={'pi.local'}):
                receiver = agent.Agent({'server': 'http://127.0.0.1:8779', 'token': 'x'}, player, guide_stream=False)

            play_cmd = {
                'session': 's1', 'sequence': 1, 'revision': 'p1', 'mode': 'play',
                'mediaPath': '/Media/show.mp4', 'position': 5, 'subtitles': False,
                'feedback': {'power': True, 'channel': 1, 'title': 'Show'},
            }
            receiver.accept_instruction(play_cmd)
            receiver.selection_changed_at -= 1
            receiver.apply(play_cmd)
            load_count = sum(1 for c in commands if c[0] == 'loadfile')

            # Toggle subtitles ON -> sends set_property sid auto without reloading
            receiver.accept_instruction({**play_cmd, 'sequence': 2, 'subtitles': True})
            receiver.apply(receiver.desired)
            self.assertEqual(sum(1 for c in commands if c[0] == 'loadfile'), load_count)
            self.assertIn(['set_property', 'sid', 'auto'], commands)

            # Toggle subtitles OFF -> sends set_property sid no
            receiver.accept_instruction({**play_cmd, 'sequence': 3, 'subtitles': False})
            receiver.apply(receiver.desired)
            self.assertIn(['set_property', 'sid', 'no'], commands)

            # systemAction renders shutdown splash
            receiver.accept_instruction({**play_cmd, 'sequence': 4, 'systemAction': 'poweroff'})
            receiver.apply(receiver.desired)
            self.assertEqual(receiver.display.splash, 'shutdown')
            self.assertEqual(json.loads(player.overlay_path.read_text())['splash'], 'shutdown')

        # Health reader parses Linux sysfs/proc strings cleanly
        temp_file = tmp_path = None
        with tempfile.TemporaryDirectory() as directory:
            temp_file = Path(directory) / 'temp'
            wireless_file = Path(directory) / 'wireless'
            temp_file.write_text('51234\n', encoding='utf-8')
            wireless_file.write_text(
                'Inter-| sta-|   Quality        |   Discarded packets\n'
                ' face | tus | link level noise |  nwid  crypt   frag\n'
                ' wlan0: 0000   52.  -58.  -256.        0      0      0\n',
                encoding='utf-8',
            )
            orig_read = Path.read_text
            def fake_read(self, *args, **kwargs):
                s = str(self).replace('\\', '/')
                if s.endswith('thermal_zone0/temp'):
                    return temp_file.read_text(*args, **kwargs)
                if s.endswith('proc/net/wireless'):
                    return wireless_file.read_text(*args, **kwargs)
                return orig_read(self, *args, **kwargs)
            with patch.object(Path, 'read_text', fake_read):
                cpu_c, rssi = agent.read_system_health()
            self.assertEqual(cpu_c, 51.2)
            self.assertEqual(rssi, -58)

    def test_local_hosts_includes_lan_and_tailscale_ips(self):
        probed = []
        class FakeSock:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def connect(self, addr):
                probed.append(addr[0])
                self._ip = '100.64.2.3' if addr[0] == '100.100.100.100' else '192.168.0.48'
            def getsockname(self): return (self._ip, 12345)
        with patch.object(agent.socket, 'socket', return_value=FakeSock()), \
             patch.object(agent.socket, 'gethostname', return_value='channelbox-6a55'):
            hosts = agent.local_hosts('http://127.0.0.1:8779')
        self.assertIn('192.0.2.1', probed)
        self.assertIn('100.100.100.100', probed)
        self.assertIn('192.168.0.48', hosts)
        self.assertIn('100.64.2.3', hosts)
        self.assertIn('channelbox-6a55.local', hosts)

if __name__=='__main__':unittest.main()
