import test from 'node:test';
import assert from 'node:assert/strict';
import { Player } from '../src/player.mjs';
import { ROOT } from '../src/server.mjs';
import { Controller } from '../src/controller.mjs';

test('mpv uses JSON argv for arbitrary filenames and updates to live position after loading', async () => {
  const player = new Player(ROOT), commands = [];
  player.backend = 'mpv'; player.modern = true;
  player.connect = async () => { player.connected = true; };
  player.command = async command => { commands.push(command); };
  const file = 'C:\\Media Folder\\A "quote", [special] file.mkv';
  await player.play(file, 32.5, () => 34.8);
  assert.deepEqual(commands[0], ['loadfile', file, 'replace', -1, 'start=32.500']);
  player.message({ event: 'file-loaded' });
  assert.deepEqual(commands.at(-1), ['seek', 34.8, 'absolute+exact']);
  await player.standby(); assert.equal(player.livePosition, null);
});
test('older mpv releases receive the pre-0.38 loadfile argument layout', async () => {
  const player = new Player(ROOT), commands = [];
  player.backend = 'mpv'; player.modern = false; player.connect = async () => {};
  player.command = async c => commands.push(c);
  await player.play('/mnt/media/test.mkv', 10, () => 10);
  assert.deepEqual(commands[0], ['loadfile', '/mnt/media/test.mkv', 'replace', 'start=10.000']);
});

test('native player opens while media resolves and discards superseded loads',async()=>{
  const player=new Player(ROOT),commands=[];player.backend='mpv';player.modern=true;
  let finishConnect,connections=0;
  player.openConnection=()=>{connections++;return new Promise(resolve=>{finishConnect=resolve;});};
  player.command=async command=>commands.push(command);
  player.beginTune({power:true,kind:'video',channel:1,title:'First'});
  const first=player.play('old.mkv',10,()=>10);
  player.beginTune({power:true,kind:'video',channel:2,title:'Second'});
  const second=player.play('new.mkv',20,()=>20);
  assert.equal(connections,1);finishConnect();await Promise.all([first,second]);
  assert.deepEqual(commands.filter(c=>c[0]==='loadfile'),[['loadfile','new.mkv','replace',-1,'start=20.000']]);
  player.close();
});

test('native TV Guide draws locally without a video stream or encoder',async()=>{
  const player=new Player(ROOT),commands=[];player.backend='mpv';player.modern=true;
  let prepared=0;player.guidePath='/run/channelbox-core/guide.json';player.prepareGuide=()=>prepared++;
  player.connect=async()=>{};player.command=async command=>commands.push(command);
  await player.playGuide();player.message({event:'file-loaded'});
  assert.equal(prepared,1);assert.deepEqual(commands,[['stop'],['script-message','channelbox-guide',player.guidePath]]);
  assert.ok(!commands.some(c=>c[0]==='loadfile'||c[0]==='seek'));

  commands.length=0;let guideOffset=42.5;
  player.guideMusicInfo=()=>({path:'/var/lib/channelbox/guide-music.mp3',startedAt:1000,duration:120,offset:guideOffset});
  await player.playGuide();
  assert.deepEqual(commands[0],['loadfile','/var/lib/channelbox/guide-music.mp3','replace',-1,'loop-file=inf,vid=no']);
  assert.deepEqual(commands[1],['set_property','pause',false]);
  assert.deepEqual(commands[2],['script-message','channelbox-guide',player.guidePath]);
  player.message({event:'file-loaded'});
  assert.deepEqual(commands.at(-1),['seek',42.5,'absolute+exact']);
  assert.equal(player.livePosition,null,'only the initial load seeks to virtual clock so loop-file wraps cleanly to zero');

  player.connected=true;
  commands.length=0;
  player.guideMusicInfo=()=>({path:'/var/lib/channelbox/guide-music.mp3',startedAt:1000,duration:120,offset:0,volume:35});
  await player.playGuide();
  assert.ok(commands.some(c=>c[0]==='set_property'&&c[1]==='volume'&&c[2]===35));
  await player.setGuideMusicVolume(0);
  assert.deepEqual(commands.at(-1),['set_property','volume',0]);
  await player.play('show.mp4',10,()=>10);
  assert.ok(commands.some(c=>c[0]==='set_property'&&c[1]==='volume'&&c[2]===100),'normal TV channels restore volume to 100');
  player.close();
});

test('a hung mpv command kills the stale player, rejects every pending command, and allows fresh playback', async () => {
  const player = new Player(ROOT); player.backend = 'mpv'; player.modern = true; player.commandTimeout = 15;
  let killed = 0;
  const stale = { destroyed: false, write() {}, destroy() { this.destroyed = true; } };
  player.socket = stale; player.process = { kill() { killed++; } }; player.connected = true;
  await Promise.all([
    assert.rejects(player.command(['get_property', 'time-pos']), /timed out/),
    assert.rejects(player.command(['show-text', 'hello']), /timed out/)
  ]);
  assert.equal(stale.destroyed, true); assert.equal(killed, 1); assert.equal(player.connected, false);
  assert.equal(player.pending.size, 0); assert.equal(player.socket, null); assert.equal(player.process, null);
  const received = [];
  player.connect = async () => {
    player.connected = true;
    player.socket = { destroyed: false, destroy() {}, write(line, callback) {
      const request = JSON.parse(line); received.push(request.command);
      queueMicrotask(() => { callback?.(); player.message({ request_id: request.request_id, error: 'success' }); });
    } };
  };
  await player.play('movie.mkv', 75.5, () => 75.5);
  assert.deepEqual(received[0], ['loadfile', 'movie.mkv', 'replace', -1, 'start=75.500']);
  assert.equal(player.connected, true); assert.equal(player.error, ''); player.close();
});

test('closing a player rejects in-flight commands and cancels connection establishment', async () => {
  const player = new Player(ROOT); player.backend = 'mpv';
  const socket = { destroyed: false, write() {}, destroy() { this.destroyed = true; } };
  player.socket = socket; player.connected = true;
  const pending = assert.rejects(player.command(['stop']), /connection closed/);
  const connection = player.connection;
  player.close(); await pending;
  assert.equal(socket.destroyed, true); assert.ok(player.connection > connection); assert.equal(player.pending.size, 0);
});

test('the playback watchdog detects idle playback and a responsive player with a frozen video position', async () => {
  const player = new Player(ROOT); player.backend = 'mpv'; player.connected = true;
  player.lastLaunch = Date.now() - 60000;
  player.command = async () => true;
  await assert.rejects(player.check(), /stopped before/);
  player.lastHealth = 0; player.lastPosition = 12; player.lastProgress = Date.now() - 46000;
  player.command = async command => command[1] === 'idle-active' ? false : 12;
  await assert.rejects(player.check(), /stalled/);
  player.lastHealth = 0; player.command = async command => command[1] === 'idle-active' ? false : 13;
  await player.check(); assert.equal(player.lastPosition, 13);
});

test('a playback health failure reconnects the source and resumes at the current channel position', async () => {
  let position = 30, reconnected = 0, cleared = 0, played;
  const media = { id: 'a', sourceId: 's', title: 'Movie' };
  const library = { items: [media], approved: () => true, reconnect: async item => { assert.equal(item, media); reconnected++; }, playbackPath: async () => 'new-stream' };
  const scheduler = { data: { pool: [media] }, peek: () => ({ id: 'a', key: '1/0/a', channel: 1, position }) };
  const player = { connected: true, error: '', check: async () => { throw new Error('Video playback stalled.'); },
    reset() { cleared++; this.connected = false; }, play: async (...args) => { played = args; player.connected = true; }, overlay: async () => {} };
  const controller = new Controller(scheduler, library, player, () => {}, { power: true }); controller.lastKey = '1/0/a';
  await controller.tick(); assert.match(controller.error, /stalled/); assert.equal(reconnected, 1); assert.equal(cleared, 1);
  assert.equal(played, undefined); assert.equal(controller.busy, false);
  position = 41; controller.retryAt = 0;
  await controller.tick();
  assert.equal(played[0], 'new-stream'); assert.equal(played[1], 41); assert.equal(played[2](), 41); assert.equal(controller.error, '');
});
