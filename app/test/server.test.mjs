import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { Readable } from 'node:stream';
import { createApp, ROOT, VERSION, compareVersions } from '../src/server.mjs';
import { DIGIT_TIMEOUT_MS } from '../src/controller.mjs';
import {Scheduler} from '../src/scheduler.mjs';

// Exercise the actual HTTP handler without a TCP client. The managed runner
// blocks outgoing sockets, including loopback; browser testing covers transport.
function request(app, endpoint, { method = 'GET', data, headers = {}, remote = '127.0.0.1' } = {}) {
  return new Promise(resolve => {
    const req = Readable.from(data === undefined ? [] : [Buffer.from(JSON.stringify(data))]);
    Object.assign(req, { method, url: endpoint, socket: { remoteAddress: remote },
      headers: { host: 'localhost:8778', ...(data === undefined ? {} : { 'content-type': 'application/json' }),
        ...Object.fromEntries(Object.entries(headers).map(([k, v]) => [k.toLowerCase(), v])) } });
    const responseHeaders = new Map(); let status = 200;
    const res = {
      headersSent: false,
      setHeader(k, v) { responseHeaders.set(k.toLowerCase(), v); },
      writeHead(code, values = {}) { status = code; this.headersSent = true; for (const [k, v] of Object.entries(values)) this.setHeader(k, v); },
      end(value = '') { resolve({ status, headers: { get: k => responseHeaders.get(k.toLowerCase()) },
        json: async () => JSON.parse(String(value)), text: async () => String(value) }); }
    };
    app.server.emit('request', req, res);
  });
}
async function fixture(t, options = {}) {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'channelbox-test-'));
  const app = createApp({ root: ROOT, dataDir: dir, simulate: true, ...options });
  t.after(async () => { await app.close(); await fs.rm(dir, { recursive: true, force: true }); });
  const get = endpoint => request(app, endpoint);
  const post = async (endpoint, data, extra = {}) => request(app, endpoint, { method: 'POST', data, headers: extra });
  function seed() {
    app.library.sources.push({ id: 'test-source', path: dir, approved: true });
    app.library.items.push({ id: 'a', sourceId: 'test-source', path: path.join(dir, 'A.mkv'), title: 'A', duration: 900,codec:'h264', approval: null },
      { id: 'b', sourceId: 'test-source', path: path.join(dir, 'B.mkv'), title: 'B', duration: 1000,codec:'h264', approval: null });
    app.controller.syncPool();
  }
  return { app, dir, get, post, seed };
}

test('approved H.264 files fill the selected channel and guide while later probes are still blocked',async t=>{
  let release,entered;
  const blocked=new Promise(resolve=>release=resolve),started=new Promise(resolve=>entered=resolve);
  const network={list:async()=>['First.mp4','Second.mp4'].map(Path=>({Path,Size:10,ModTime:'2026-12-12T00:00:00Z'})),
    playbackURL:async(source,file)=>file,disconnect:async()=>{},close:async()=>release()};
  const {app,post,get}=await fixture(t,{remote:true,network});
  app.library.sources.push({id:'share',type:'smb',path:'smb://example/Media',approved:true,enabled:true});
  app.library.probeMedia=async file=>{if(file==='Second.mp4'){entered();await blocked;}return {codec:'h264',duration:1800};};
  await post('/api/control',{action:'power'});await post('/api/control',{action:'tune',channel:29});
  const identity={seed:app.scheduler.data.seed,selected:29};
  await post('/api/scan',{});await started;
  assert.equal(app.snapshot().approvedCount,1);assert.equal(app.library.status.running,true);
  const deadline=Date.now()+2500;
  while(!app.scheduler.data.pool.length&&Date.now()<deadline)await new Promise(resolve=>setTimeout(resolve,20));
  assert.equal(app.library.status.running,true,'the test must observe an unfinished scan');
  assert.equal(app.scheduler.data.pool.length,1,'approved files must be published before scan completion');
  assert.equal(app.scheduler.peek().kind,'video');assert.equal(app.scheduler.data.selected,identity.selected);
  assert.equal(app.scheduler.data.seed,identity.seed);
  const guide=await(await get('/api/guide')).json();
  assert.equal(guide.channels.find(row=>row.channel===29).kind,'video');
  assert.equal(guide.channels.find(row=>row.channel===42).kind,'guide');
  release();
});

test('startup recovers a cached approved catalog whose saved schedule still has an empty pool',async t=>{
  const dir=await fs.mkdtemp(path.join(os.tmpdir(),'channelbox-partial-catalog-'));
  const empty=new Scheduler();empty.setPool([]);empty.tune(44);
  const items=Array.from({length:934},(_,i)=>({id:'cached-'+i,sourceId:'s',codec:'h264',duration:1800,metadataVersion:1,
    path:`/TV/Show ${i%30}/Show ${i%30}.S01E${i+1}.mp4`}));
  await fs.writeFile(path.join(dir,'state.json'),JSON.stringify({power:true,schedule:empty.data,
    library:{sources:[{id:'s',path:'/TV',approved:true,enabled:true}],items}}));
  const app=createApp({root:ROOT,dataDir:dir,remote:true});
  t.after(async()=>{await app.close();assert.ok(dir.startsWith(os.tmpdir()));await fs.rm(dir,{recursive:true,force:true});});
  const state=app.snapshot();
  assert.equal(state.approvedCount,934);assert.equal(app.scheduler.data.pool.length,934);
  assert.equal(state.selected,44);assert.equal(state.current.kind,'video');
  assert.equal(state.channels.filter(row=>row.kind==='video').length,199);
  assert.equal(state.channels[41].kind,'guide');assert.equal(app.scheduler.data.seed,empty.data.seed);
});

test('folder and individual approval controls work during a scan while source removal remains blocked',async t=>{
  const {app,post,seed}=await fixture(t,{remote:true});seed();
  const source=app.library.sources[0];source.approved=false;
  app.library.items[1].approval=false;app.controller.syncPool();
  app.library.status.running=true;
  assert.equal((await post('/api/source',{id:source.id,approved:true})).status,200);
  assert.equal(app.snapshot().approvedCount,1);assert.equal(app.scheduler.data.pool.length,1);
  assert.equal(app.library.items[1].approval,false,'folder approval must retain explicit exclusions');
  assert.equal((await post('/api/approval',{id:app.library.items[0].id,approval:false})).status,200);
  assert.equal(app.snapshot().approvedCount,0);
  assert.equal((await post('/api/approval',{id:app.library.items[1].id,approval:true})).status,200);
  assert.equal(app.snapshot().approvedCount,1);
  assert.equal((await post('/api/source',{id:source.id,remove:true})).status,409);
  assert.equal(app.library.sources.length,1);app.library.status.running=false;
});
test('server serves the remote, rejects foreign origins and prevents path traversal', async t => {
  const { get, post } = await fixture(t);
  assert.equal((await get('/')).status, 200);
  assert.equal((await get('/src/server.mjs')).status, 404);
  assert.equal((await post('/api/control', { action: 'power' }, { Origin: 'https://example.com' })).status, 403);
  assert.equal((await get('/api/health')).status, 200);
  const health=await get('/api/health');assert.equal((await health.json()).version,VERSION);
  assert.equal(health.headers.get('x-channelbox-version'),VERSION);
});

test('guide exports complete program intervals and readable names from the existing index',async t=>{
  const {app,seed,get}=await fixture(t,{remote:true});seed();
  for(const item of app.library.items){item.duration=7200;item.metadata={source:'none',title:''};}
  app.controller.syncPool();
  const response=await get('/api/guide');assert.equal(response.status,200);
  const guide=await response.json();
  assert.deepEqual(guide.scroll,app.scheduler.guideScroll());
  const rows=guide.channels.filter(channel=>channel.kind==='video');
  assert.equal(rows.length,199);
  for(const row of rows){
    assert.ok(row.programs.length>0);
    for(const program of row.programs){
      assert.ok(['A','B'].includes(program.title));assert.ok(program.endsAt>program.startsAt);
      assert.equal(program.path,undefined);assert.equal(program.sourceId,undefined);
    }
  }
});

test('real rescans with new files, changed probes and an offline share preserve the active remote stream and channel',async t=>{
  let offline=false,duration=3600;
  const entries=['A','B','C'].map(name=>({Path:`Movies/${name}.mkv`,Size:100,ModTime:'2026-12-10T00:00:00Z'}));
  const network={list:async()=>{if(offline)throw Error('Share offline');return entries;},
    playbackURL:async(source,file)=>'/test/'+file,close:async()=>{}};
  const {app,post,get}=await fixture(t,{remote:true,network});
  app.library.sources.push({id:'share',type:'smb',path:'smb://nas/Media',approved:true});
  app.library.probeMedia=async()=>({duration,codec:'h264'});
  const rescan=async()=>{
    assert.equal((await post('/api/scan',{})).status,202);
    const deadline=Date.now()+5000;
    while(app.library.status.running&&Date.now()<deadline)await new Promise(resolve=>setTimeout(resolve,20));
    assert.equal(app.library.status.running,false);
    await app.controller.tick();
  };
  await rescan();await post('/api/control',{action:'power'});await post('/api/control',{action:'tune',channel:2});
  await app.controller.tick();
  const current=app.scheduler.peek(),seed=app.scheduler.data.seed,clock=app.scheduler.guideScroll();
  const playId=app.player.instruction().playId;assert.ok(playId);
  entries.push({Path:'Movies/New Film.mkv',Size:200,ModTime:'2026-12-10T00:00:00Z'});
  await rescan();
  duration+=.25;
  for(const entry of entries)entry.ModTime='2026-12-11T00:00:00Z';
  await rescan();offline=true;await rescan();
  const state=await(await get('/api/status')).json();
  assert.equal(state.selected,2);assert.equal(state.current.key,current.key);
  assert.equal(state.current.duration,current.duration);assert.equal(state.approvedCount,4);
  assert.equal(app.scheduler.data.seed,seed);assert.deepEqual(app.scheduler.guideScroll(),clock);
  assert.equal(app.player.instruction().playId,playId);
});

test('a new empty lineup refreshes the renderer clock even when all guide rows stay the same',async t=>{
  const {app}=await fixture(t,{remote:true});
  app.player.prepareGuide();
  const original=JSON.parse(await fs.readFile(app.player.guidePath,'utf8'));
  app.scheduler.now=()=>original.scroll.startedAt+10000;
  app.controller.action('new-lineup');app.player.prepareGuide();
  const updated=JSON.parse(await fs.readFile(app.player.guidePath,'utf8'));
  assert.deepEqual(updated.channels,original.channels);
  assert.equal(updated.scroll.startedAt,original.scroll.startedAt+10000);
});

test('development identifies its PC environment and only accepts local restart and stop commands',async t=>{
  const prior=process.env.CHANNELBOX_DEV;process.env.CHANNELBOX_DEV='1';
  let f;try{f=await fixture(t,{remote:false});}finally{if(prior===undefined)delete process.env.CHANNELBOX_DEV;else process.env.CHANNELBOX_DEV=prior;}
  assert.equal((await (await f.get('/api/health')).json()).mode,'windows-dev');assert.equal(f.app.snapshot().environment,'development');
  let stops=0;f.app.server.on('requested-stop',()=>stops++);
  assert.equal((await request(f.app,'/api/dev/stop',{remote:'192.168.0.50',method:'POST',data:{},headers:{Authorization:`Bearer ${f.app.secret}`}})).status,404);
  assert.equal((await f.post('/api/dev/stop',{})).status,200);await new Promise(resolve=>setImmediate(resolve));assert.equal(stops,1);
  let restarts=0;f.app.server.on('requested-restart',()=>restarts++);
  assert.equal((await request(f.app,'/api/dev/restart',{remote:'192.168.0.50',method:'POST',data:{},headers:{Authorization:`Bearer ${f.app.secret}`}})).status,404);
  assert.equal((await f.post('/api/dev/restart',{})).status,200);await new Promise(resolve=>setImmediate(resolve));assert.equal(restarts,1);
});

test('Pi enrollment and device controls are authenticated separately from phone administration', async t => {
  const { app, seed } = await fixture(t, { remote: true, publicHosts: ['192.168.0.100'] }); seed();
  const remote = '127.0.0.1';
  assert.equal((await request(app,'/api/device/state',{remote:'192.168.0.42'})).status,403);
  assert.equal((await request(app, '/api/device/state', { remote })).status, 401);
  assert.equal((await request(app, '/api/device/enroll', { remote, method: 'POST', data: {code:'wrong'} })).status, 403);
  const enrollment = await request(app, '/api/device/enroll', { remote, method: 'POST', data: {code:app.pairingCode} });
  assert.equal(enrollment.status, 200); const token = (await enrollment.json()).token; assert.equal(token.length, 64);
  const headers = {Authorization:`Bearer ${token}`, Host:'192.168.0.100:8779'};
  assert.equal((await request(app, '/api/library', { remote, headers:{...headers,'X-ChannelBox-Phone':'1'} })).status, 200);
  assert.equal((await request(app, '/api/demo', { remote, headers:{...headers,'X-ChannelBox-Phone':'1'}, method:'POST',data:{} })).status, 400);
  assert.equal((await request(app, '/api/device/state', { remote, headers:{...headers,'X-ChannelBox-Phone':'1'} })).status, 403);
  const instruction = await (await request(app, '/api/device/state', { remote, headers })).json(); assert.equal(instruction.mode, 'standby');
  assert.equal(instruction.pairingCode, undefined);
  assert.equal((await request(app, '/api/device/control', { remote, headers, method:'POST',data:{action:'power'} })).status, 200);
  const playing = await (await request(app, '/api/device/state', {remote,headers})).json(); assert.equal(playing.mode,'play');
  const dial=await (await request(app,'/api/device/dial',{remote,headers})).json();
  assert.equal(dial.channels.length,200);assert.equal(dial.channels[41].title,'TV GUIDE');
  assert.ok(dial.channels.every(channel=>!Object.hasOwn(channel,'path')&&!Object.hasOwn(channel,'sourceId')));
  const control=await (await request(app,'/api/device/control',{remote,headers,method:'POST',data:{action:'up'}})).json();
  assert.equal(control.instruction.feedback.channel,2);assert.ok(control.instruction.sequence>playing.sequence);
  assert.ok(!JSON.stringify(playing).includes('sourceId')); assert.ok(!JSON.stringify(playing).includes(token));
  assert.equal((await request(app, '/api/device/report', {remote,headers,method:'POST',data:{playId:playing.playId,connected:true,error:''}})).status,200);
  assert.equal(app.player.connected,true);
  assert.equal((await request(app, '/api/device/state', {remote,headers:{...headers,Host:'foreign.example:8779'}})).status,421);
  assert.equal((await request(app, '/api/device/control', {remote,headers:{...headers,Origin:'http://foreign.example'},method:'POST',data:{action:'power'}})).status,403);
});

test('the standalone device never launches a demo encoder for a phone request', async t => {
  const {app,post}=await fixture(t,{remote:true});
  const response=await post('/api/demo',{});
  assert.equal(response.status,400);assert.equal(app.snapshot().demo.running,false);
});

test('an unbound duplicate server never rewrites the saved catalogue', async t => {
  const { app, dir } = await fixture(t, { deferInitialSave: true });
  const original = '{"kept":"exact original contents"}\n';
  await fs.writeFile(path.join(dir, 'state.json'), original);
  app.controller.syncPool();
  await app.close();
  assert.equal(await fs.readFile(path.join(dir, 'state.json'), 'utf8'), original);
});

test('phone IR setup and device learning are separate permissions and learned power operates ChannelBox', async t => {
  const { app, seed, dir } = await fixture(t, {remote:true}); seed();
  const remote = '192.168.0.48', phone = {Authorization:`Bearer ${app.secret}`};
  const enroll = await request(app,'/api/device/enroll',{remote:'127.0.0.1',method:'POST',data:{code:app.pairingCode}});
  const device = {Authorization:`Bearer ${(await enroll.json()).token}`};
  const post = (endpoint,data,headers=phone) => request(app,endpoint,{remote:endpoint.startsWith('/api/device/')&&headers===device?'127.0.0.1':remote,headers,method:'POST',data});
  assert.equal((await request(app,'/api/device/ir',{remote,method:'POST',data:{protocol:9,scancode:'0x1'}})).status,403);
  assert.equal((await post('/api/ir',{operation:'enable',enabled:true},{...phone,Origin:'http://evil.example'})).status,403);
  assert.equal((await post('/api/ir',{operation:'enable',enabled:true})).status,200);
  assert.equal((await post('/api/ir',{operation:'learn',action:'power'})).status,400);
  await post('/api/device/report',{playId:null,connected:true,error:'',ir:{supported:true,ready:true,error:''}},device);
  assert.equal((await post('/api/ir',{operation:'learn',action:'power'})).status,200);
  const instruction = await (await request(app,'/api/device/state',{remote:'127.0.0.1',headers:device})).json();
  assert.equal(instruction.ir.enabled,true); assert.ok(instruction.ir.learningId);
  const signal = {protocol:9,scancode:'0x20df10ef',learningId:instruction.ir.learningId};
  assert.equal((await post('/api/device/ir',signal,phone)).status,403);
  assert.equal((await post('/api/device/ir',signal,device)).status,200);
  assert.equal(app.controller.power,false,'teaching power must not also toggle playback');
  const data = JSON.parse(await fs.readFile(path.join(dir,'state.json'),'utf8'));
  assert.equal(data.ir.bindings.power.scancode,'0x20df10ef');
  // RC5-style toggle change is a new press even without waiting for a gap.
  await post('/api/device/ir',{...signal,learningId:null,toggle:true},device);
  assert.equal(app.controller.power,true);
  await post('/api/device/ir',{...signal,learningId:null,toggle:true,repeat:true},device);
  assert.equal(app.controller.power,true,'holding power must not toggle twice');
  await post('/api/ir',{operation:'enable',enabled:false});
  await post('/api/device/ir',{...signal,learningId:null,toggle:false},device); assert.equal(app.controller.power,true);
});

test('successful server startup activates deferred persistence', async t => {
  const { app, dir } = await fixture(t, { deferInitialSave: true });
  await assert.rejects(fs.access(path.join(dir, 'state.json')));
  app.startTimers();
  const saved = JSON.parse(await fs.readFile(path.join(dir, 'state.json'), 'utf8'));
  assert.equal(saved.version, 1); assert.equal(saved.secret, app.secret);
});
test('power permits an empty dial with TV Guide, controls wrap, standby/on preserves the saved lineup, and new-lineup wipes it', async t => {
  const { app, post, seed } = await fixture(t);
  assert.equal((await post('/api/control', { action: 'power' })).status, 200);
  await post('/api/control', { action: 'power' });
  seed();
  let response = await post('/api/control', { action: 'power' }); let state = await response.json();
  assert.equal(state.power, true); assert.equal(state.current.channel, 1);
  const firstSeed = app.scheduler.data.seed;
  state = await (await post('/api/control', { action: 'down' })).json(); assert.equal(state.selected, 200);
  state = await (await post('/api/control', { action: 'up' })).json(); assert.equal(state.selected, 1);
  state = await (await post('/api/control', { action: 'tune', channel: 5 })).json(); assert.equal(state.selected, 5);
  state = await (await post('/api/control', { action: 'power' })).json(); assert.equal(state.power, false);
  assert.equal((await post('/api/control', { action: 'up' })).status, 400);
  state = await (await post('/api/control', { action: 'power' })).json(); assert.equal(state.selected, 5);
  assert.equal(app.scheduler.data.seed, firstSeed);
  state = await (await post('/api/control', { action: 'new-lineup' })).json(); assert.equal(state.selected, 1);
  assert.notEqual(app.scheduler.data.seed, firstSeed);
  assert.equal((await post('/api/control', { action: 'tune', channel: 'hello' })).status, 400);
});
test('file overrides survive source approval changes and cannot play after exclusion', async t => {
  const { app, post, seed } = await fixture(t); seed();
  await post('/api/control', { action: 'power' });
  const id = app.scheduler.peek().id;
  assert.equal((await post('/api/approval', { id, approval: false })).status, 200);
  assert.equal(app.library.pool().length, 1);
  assert.notEqual(app.scheduler.peek().id, id);
  assert.equal((await post('/api/approval', { id, approval: 'yes' })).status, 400);
  const excluded = app.library.items.find(m => m.id === id); assert.equal(excluded.approval, false);
  app.library.sources[0].approved = false;
  const other = app.library.items.find(m => m.id !== id); other.approval = true;
  assert.deepEqual(app.library.pool().map(m => m.id), [other.id]);
});
test('LAN controllers access the remote and library directly without pairing', async t => {
  const { app } = await fixture(t);
  const remote = '192.168.0.250';
  const html = await (await request(app, '/', { remote })).text();
  assert.ok(!html.includes('id="pairing"') && !html.includes('Pairing code'));
  assert.equal((await request(app, '/api/status', { remote })).status, 200);
  assert.equal((await request(app, '/api/login', { method: 'POST', data: { code: app.pairingCode }, remote })).status, 404);
  assert.equal((await request(app, '/api/pair', { remote })).status, 404);
});

test('phone requests forwarded over loopback open directly without pairing while device APIs stay blocked',async t=>{
  const {app}=await fixture(t,{remote:true});
  const headers={'X-ChannelBox-Phone':'1'};
  assert.equal((await request(app,'/api/status',{headers})).status,200);
  assert.equal((await request(app,'/api/storage',{headers})).status,200);
  assert.equal((await request(app,'/api/device/state',{headers})).status,403);
});

test('the paired library folder browser exposes injected device roots and records USB mount identity',async t=>{
  const roots=[{path:'/media/channelbox/usb-uuid',kind:'usb',label:'Movies'}];
  const storage={roots:async()=>({roots,warnings:[]}),browse:async folder=>({path:folder,folders:[],parent:null}),
    classify:async()=>roots[0],mounted:async()=>false};
  const {app,post,get}=await fixture(t,{storage});
  assert.deepEqual((await(await get('/api/storage')).json()).roots,roots);
  assert.equal((await post('/api/source',{type:'local',path:roots[0].path,approved:true})).status,200);
  assert.equal(app.library.sources[0].kind,'usb');assert.equal(app.library.sources[0].mountRoot,roots[0].path);
});

test('the Windows development app uses the same persistent IR settings endpoint',async t=>{
  const {app,post,get}=await fixture(t);
  assert.equal((await post('/api/ir',{operation:'enable',enabled:true})).status,200);
  const state=await(await get('/api/status')).json();assert.equal(state.ir.enabled,true);
  const saved=JSON.parse(await fs.readFile(app.stateFile,'utf8'));assert.equal(saved.ir.enabled,true);
  assert.equal(state.ir.ready,false);
});
test('an active saved lineup is restored across an application restart', async t => {
  const { app, dir, post, seed } = await fixture(t); seed();
  await post('/api/control', { action: 'power' }); await post('/api/control', { action: 'tune', channel: 42 });
  await new Promise(resolve=>setTimeout(resolve,300));
  const saved = await fs.readFile(app.stateFile, 'utf8'), original = app.scheduler.peek();
  const otherDir = path.join(dir, 'restart'); await fs.mkdir(otherDir); await fs.writeFile(path.join(otherDir, 'state.json'), saved);
  const restored = createApp({ root: ROOT, dataDir: otherDir, simulate: true });
  t.after(() => restored.player.close());
  assert.equal(restored.controller.power, true); assert.equal(restored.scheduler.peek().channel, 42);
  assert.equal(restored.scheduler.peek().key, original.key);
  assert.ok(restored.scheduler.peek().position >= original.position);
});

test('physical Pi boots preserve an existing lineup and power on cleanly',async t=>{
  const {app,seed}=await fixture(t,{remote:true});seed();
  assert.equal((await request(app,'/api/control',{method:'POST',data:{action:'power'}})).status,200);
  assert.equal((await request(app,'/api/control',{method:'POST',data:{action:'tune',channel:17}})).status,200);
  assert.equal((await request(app,'/api/control',{method:'POST',data:{action:'power'}})).status,200);
  const savedSeed=app.scheduler.data.seed;
  const enroll=await request(app,'/api/device/enroll',{method:'POST',data:{code:app.pairingCode}});
  const headers={Authorization:`Bearer ${(await enroll.json()).token}`};
  const boot=bootId=>request(app,'/api/device/boot',{method:'POST',headers,data:{bootId}});
  assert.equal((await boot('12345678-1234-1234-1234-123456789abc')).status,200);
  assert.equal(app.scheduler.data.seed,savedSeed);assert.equal(app.scheduler.data.selected,17);assert.equal(app.controller.power,true);
  await boot('12345678-1234-1234-1234-123456789abd');
  assert.equal(app.scheduler.data.seed,savedSeed);assert.equal(app.scheduler.data.selected,17);
});

test('mobile remote route serves HTML, digit timeout is 7s, and first digit > 2 tunes on 2 digits', async t => {
  const { app, get, post, seed } = await fixture(t); seed();
  const remotePage = await get('/remote');
  assert.equal(remotePage.status, 200);
  assert.match(remotePage.headers.get('content-type') || '', /text\/html/);
  assert.equal(DIGIT_TIMEOUT_MS, 7000);
  await post('/api/control', { action: 'power' });

  // 7-second digit buffer survives past 3s and expires after 7s.
  await post('/api/control', { action: 'digit-4' });
  app.controller.digitsAt = Date.now() - 4000;
  assert.equal(app.snapshot().keypad, '4');
  // Second digit after first digit > 2 tunes immediately to CH 42.
  let state = await (await post('/api/control', { action: 'digit-2' })).json();
  assert.equal(state.selected, 42);
  assert.equal(state.keypad, '');

  // Other 2-digit >29 bounds (30 and 99) also tune immediately.
  await post('/api/control', { action: 'digit-3' });
  state = await (await post('/api/control', { action: 'digit-0' })).json();
  assert.equal(state.selected, 30);
  await post('/api/control', { action: 'digit-9' });
  state = await (await post('/api/control', { action: 'digit-9' })).json();
  assert.equal(state.selected, 99);

  // First digit <= 2 (0, 1, 2) waits for 3 digits.
  await post('/api/control', { action: 'digit-0' });
  state = await (await post('/api/control', { action: 'digit-4' })).json();
  assert.equal(state.keypad, '04');
  assert.equal(state.selected, 99);
  state = await (await post('/api/control', { action: 'digit-2' })).json();
  assert.equal(state.selected, 42);

  await post('/api/control', { action: 'digit-1' });
  await post('/api/control', { action: 'digit-5' });
  state = await (await post('/api/control', { action: 'digit-0' })).json();
  assert.equal(state.selected, 150);

  await post('/api/control', { action: 'digit-2' });
  await post('/api/control', { action: 'digit-0' });
  state = await (await post('/api/control', { action: 'digit-0' })).json();
  assert.equal(state.selected, 200);

  // Buffer expires cleanly on tick after 7s.
  await post('/api/control', { action: 'digit-2' });
  app.controller.digitsAt = Date.now() - DIGIT_TIMEOUT_MS - 10;
  await app.controller.tick();
  assert.equal(app.snapshot().keypad, '');
});
test('control responses never wait for an unfinished media open, and guide/settings remain accessible',async t=>{
  const {app,post,get,seed}=await fixture(t,{remote:true,guideOptions:{fetcher:async()=>{throw Error('Offline');}}});seed();let finish;
  app.library.playbackPath=()=>new Promise(resolve=>{finish=resolve;});
  const result=await Promise.race([post('/api/control',{action:'power'}),new Promise((_,reject)=>setTimeout(()=>reject(Error('Control blocked on playback')),1000))]);
  assert.equal(result.status,200);
  for(const digit of '042')assert.equal((await post('/api/control',{action:'digit-'+digit})).status,200);
  assert.equal(app.scheduler.data.selected,42);finish('/superseded');await new Promise(resolve=>setImmediate(resolve));
  assert.equal((await get('/api/guide')).status,200);assert.equal((await post('/api/settings',{zipCode:'78641'})).status,200);
  assert.equal((await post('/api/settings',{zipCode:'http://localhost/'})).status,400);
  const state=await(await get('/api/status')).json();assert.equal(state.settings.zipCode,'78641');assert.equal(state.current.kind,'guide');
});
test('SMB passwords can be tested, saved, reused, replaced, and removed without leaking into state or API responses', async t => {
  const passwords = new Map(), tested = [], disconnected = [];
  const vault = { has: id => passwords.has(id), get: async id => passwords.get(id), set: async (id, value) => passwords.set(id, value), remove: id => passwords.delete(id) };
  const network = { list: async () => [], test: async (source, password) => { tested.push({ source, password }); return { ok: true }; },
    disconnect: async id => disconnected.push(id), close: async () => {} };
  const { app, dir, get, post } = await fixture(t, { vault, network });
  const data = { type: 'smb', path: '\\\\NAS\\Media\\TV', username: 'HOME\\rick', password: ' SECRET $()  ', approved: true };
  assert.equal((await post('/api/source/test', data)).status, 200);
  assert.equal(passwords.size, 0); assert.equal(app.library.sources.length, 0); assert.equal(tested[0].password, data.password);
  assert.equal((await post('/api/source', data)).status, 200); await app.library.scan();
  const id = app.library.sources[0].id; assert.equal(passwords.get(id), data.password);
  assert.equal((await post('/api/source', { ...data, password: 'incorrect-overwrite' })).status, 400);
  assert.equal(passwords.get(id), data.password); assert.equal(app.library.sources.length, 1);
  const status = await (await get('/api/status')).json();
  assert.equal(status.sources[0].passwordSaved, true); assert.equal(status.sources[0].username, 'rick'); assert.equal(status.sources[0].domain, 'HOME');
  assert.ok(!JSON.stringify(status).includes(data.password)); assert.ok(!JSON.stringify(status).includes('"password":'));
  assert.ok(!(await fs.readFile(path.join(dir, 'state.json'), 'utf8')).includes(data.password));
  assert.ok(!(await (await get('/api/library')).text()).includes(data.password));
  assert.equal((await post('/api/source/test', { id })).status, 200); assert.equal(tested.at(-1).password, data.password);
  assert.equal((await post('/api/source', { id, type: 'smb', username: 'newuser' })).status, 200); await app.library.scan();
  assert.equal(passwords.get(id), data.password); assert.equal(app.library.sources[0].username, 'newuser');
  assert.equal((await post('/api/source', { id, type: 'smb', password: '' })).status, 200); await app.library.scan(); assert.equal(passwords.get(id), '');
  assert.equal((await post('/api/source', { id, remove: true })).status, 200); assert.equal(passwords.size, 0); assert.ok(disconnected.includes(id));
});

test('credential endpoints enforce host and origin checks and reject embedded credentials', async t => {
  const { app, post } = await fixture(t);
  const data = { type: 'smb', path: 'smb://nas/media', username: 'rick', password: 'secret' };
  assert.equal((await request(app, '/api/source/test', { method: 'POST', data, headers: { Host: 'evil.example:8778' }, remote: '192.168.0.250' })).status, 421);
  assert.equal((await post('/api/source/test', data, { Origin: 'http://evil.example' })).status, 403);
  assert.equal((await post('/api/source', { ...data, path: 'smb://rick:secret@nas/media' })).status, 400);
  assert.equal((await post('/api/source', { path: '\\\\nas\\media' })).status, 400);
  assert.equal(app.library.sources.length, 0);
});

test('device state long-poll wakes immediately on control changes and dial skips full snapshot', async t => {
  const { app, seed, post } = await fixture(t, { remote: true });
  seed();
  const originalSnapshot = app.snapshot;
  let snapshotCalls = 0;
  app.snapshot = () => { snapshotCalls++; return originalSnapshot(); };
  const token = app.player.instruction && (await (await request(app, '/api/device/enroll', { method: 'POST', data: { code: app.pairingCode } })).json()).token;
  const auth = { Authorization: `Bearer ${token}` };
  const initial = await (await request(app, '/api/device/state', { headers: auth })).json();
  const dialRes = await request(app, '/api/device/dial', { headers: auth });
  assert.equal(dialRes.status, 200);
  assert.equal((await dialRes.json()).channels.length, 200);
  assert.equal(snapshotCalls, 0);
  const start = Date.now();
  const longPoll = request(app, `/api/device/state?session=${encodeURIComponent(initial.session)}&since=${initial.sequence}&wait=4000`, { headers: auth });
  await new Promise(resolve => setTimeout(resolve, 30));
  await post('/api/control', { action: 'power' });
  const updated = await (await longPoll).json();
  assert.ok(Date.now() - start < 1500);
  assert.ok(updated.sequence > initial.sequence);
  assert.equal(updated.feedback.power, true);
});

test('library catalog splits into catalog.json, skips rewrite on channel tunes, and migrates legacy state.json', async t => {
  const { app, dir, post, seed } = await fixture(t);
  seed();
  app.library.rejected.push({ id: 'r1', sourceId: 'test-source', path: path.join(dir, 'Bad.mkv'), reason: 'hevc' });
  app.startTimers();
  await app.close();

  const state = JSON.parse(await fs.readFile(path.join(dir, 'state.json'), 'utf8'));
  const catalog = JSON.parse(await fs.readFile(path.join(dir, 'catalog.json'), 'utf8'));
  assert.equal(state.library.sources.length, 1);
  assert.equal(state.library.items, undefined);
  assert.equal(state.library.rejected, undefined);
  assert.equal(catalog.items.length, 2);
  assert.equal(catalog.rejected.length, 1);

  const reopened = createApp({ root: ROOT, dataDir: dir, simulate: true, remote: true });
  t.after(async () => reopened.close());
  assert.equal(reopened.library.items.length, 2);
  assert.equal(reopened.library.rejected.length, 1);
  const catalogMtimeBefore = (await fs.stat(path.join(dir, 'catalog.json'))).mtimeMs;
  await request(reopened, '/api/control', { method: 'POST', data: { action: 'power' } });
  reopened.startTimers();
  await new Promise(resolve => setTimeout(resolve, 40));
  await request(reopened, '/api/control', { method: 'POST', data: { action: 'up' } });
  await new Promise(resolve => setTimeout(resolve, 1150));
  const catalogMtimeAfter = (await fs.stat(path.join(dir, 'catalog.json'))).mtimeMs;
  assert.equal(catalogMtimeAfter, catalogMtimeBefore);
  await request(reopened, '/api/approval', { method: 'POST', data: { id: 'a', approval: false } });
  await reopened.close();
  const updatedCatalog = JSON.parse(await fs.readFile(path.join(dir, 'catalog.json'), 'utf8'));
  assert.equal(updatedCatalog.items.find(item => item.id === 'a').approval, false);

  const legacyDir = await fs.mkdtemp(path.join(os.tmpdir(), 'channelbox-legacy-'));
  t.after(async () => fs.rm(legacyDir, { recursive: true, force: true }));
  await fs.writeFile(path.join(legacyDir, 'state.json'), JSON.stringify({
    version: 1,
    power: false,
    library: { sources: [{ id: 's1', path: legacyDir, approved: true }], items: [{ id: 'x1', sourceId: 's1', path: path.join(legacyDir, 'X.mp4'), codec: 'h264', duration: 600 }], rejected: [] },
  }));
  const migrated = createApp({ root: ROOT, dataDir: legacyDir, simulate: true });
  t.after(async () => migrated.close());
  assert.equal(migrated.library.items.length, 1);
  assert.ok(JSON.parse(await fs.readFile(path.join(legacyDir, 'catalog.json'), 'utf8')).items.length === 1);
});

test('guide music MP3 can be uploaded, exposed on channel 042, validated, and removed', async t => {
  const { app, dir, get, post } = await fixture(t, { remote: true });
  const upload = (buf, filename) => new Promise(resolve => {
    const req = Readable.from([buf]);
    Object.assign(req, { method: 'POST', url: '/api/guide-music', socket: { remoteAddress: '127.0.0.1' },
      headers: { host: 'localhost:8778', 'content-type': 'audio/mpeg', 'x-channelbox-filename': filename } });
    const responseHeaders = new Map(); let status = 200;
    const res = {
      headersSent: false,
      setHeader(k, v) { responseHeaders.set(k.toLowerCase(), v); },
      writeHead(code, values = {}) { status = code; this.headersSent = true; for (const [k, v] of Object.entries(values)) this.setHeader(k, v); },
      end(value = '') { resolve({ status, json: async () => JSON.parse(String(value)) }); }
    };
    app.server.emit('request', req, res);
  });

  const invalid = await upload(Buffer.from('not an mp3 audio payload at all'), 'bad.txt');
  assert.equal(invalid.status, 400);

  const mp3 = Buffer.concat([Buffer.from('ID3\x03\x00\x00\x00\x00\x00\x00'), Buffer.from([0xFF, 0xFB, 0x90, 0x64]), Buffer.alloc(64)]);
  const ok = await upload(mp3, '../Retro Theme!!.mp3');
  assert.equal(ok.status, 200);
  const okJson = await ok.json();
  assert.equal(okJson.guideMusic.configured, true);
  assert.equal(okJson.guideMusic.filename, 'Retro Theme!!.mp3');

  const status = await (await get('/api/status')).json();
  assert.equal(status.guideMusic.configured, true);
  assert.equal(status.guideMusic.filename, 'Retro Theme!!.mp3');

  await post('/api/control', { action: 'power' });
  await post('/api/control', { action: 'tune', channel: 42 });
  await app.controller.tick();
  const grouped = `${app.pairingCode.slice(0, 4)}-${app.pairingCode.slice(4, 8)} ${app.pairingCode.slice(8)}`.toLowerCase();
  const enroll = await request(app, '/api/device/enroll', { method: 'POST', data: { code: grouped } });
  const deviceHeaders = { Authorization: `Bearer ${(await enroll.json()).token}` };
  const instruction = await (await request(app, '/api/device/state', { headers: deviceHeaders })).json();
  assert.equal(instruction.mode, 'guide');
  assert.equal(typeof instruction.mediaCount, 'number');
  assert.equal(instruction.guideMusicPath, path.join(dir, 'guide-music.mp3'));
  assert.ok(instruction.guideMusicStartedAt > 0);
  assert.ok(instruction.guideMusicDuration >= 1);

  const removed = await post('/api/guide-music/remove', {});
  assert.equal(removed.status, 200);
  assert.equal((await removed.json()).guideMusic.configured, false);
  await assert.rejects(fs.access(path.join(dir, 'guide-music.mp3')));
});

test('standalone device auto-adds plugged-in USB H.264 media, powers on, and clears readiness when unplugged', async t => {
  const usbDir = await fs.mkdtemp(path.join(os.tmpdir(), 'channelbox-usb-auto-'));
  await fs.mkdir(path.join(usbDir, 'tv'), { recursive: true });
  await fs.writeFile(path.join(usbDir, 'tv', 'Show.S01E01.mp4'), Buffer.alloc(128));
  let plugged = true;
  const storage = {
    roots: async () => ({ roots: plugged ? [{ path: usbDir, kind: 'usb', label: 'TESTUSB' }] : [], warnings: [] }),
    mounted: async root => plugged && path.resolve(root) === path.resolve(usbDir),
    browse: async folder => ({ path: folder, folders: [], parent: null }),
    classify: async () => (plugged ? { path: usbDir, kind: 'usb', label: 'TESTUSB' } : undefined),
  };
  const { app, get, post } = await fixture(t, { remote: true, storage });
  t.after(async () => { await fs.rm(usbDir, { recursive: true, force: true }); });
  app.library.probeMedia = async () => ({ codec: 'h264', duration: 900, width: 1280, height: 720, metadataVersion: 1 });

  await app.checkUsbAutoplay();
  const deadline = Date.now() + 3000;
  while (Date.now() < deadline && (!app.controller.power || app.library.pool().length === 0)) {
    await new Promise(resolve => setTimeout(resolve, 25));
  }
  assert.equal(app.library.sources.length, 1);
  assert.equal(app.library.sources[0].kind, 'usb');
  assert.equal(app.library.pool().length, 1);
  assert.equal(app.controller.power, true);
  const readyHealth = await (await get('/api/health')).json();
  assert.equal(readyHealth.usbMediaReady, true);

  // Turning off via remote while USB remains plugged in must stay in standby.
  assert.equal((await post('/api/control', { action: 'power' })).status, 200);
  assert.equal(app.controller.power, false);
  await app.checkUsbAutoplay();
  await app.checkUsbAutoplay();
  assert.equal(app.controller.power, false);

  plugged = false;
  await app.checkUsbAutoplay();
  await app.controller.tick();
  const unpluggedHealth = await (await get('/api/health')).json();
  assert.equal(unpluggedHealth.usbMediaReady, false);
  assert.equal(app.library.sources.length, 0, 'unplugging an auto-added USB drive removes its library');
  assert.equal(app.library.pool().length, 0, 'unplugged USB videos leave the playable pool immediately');
  assert.notEqual(app.player.instruction().mode, 'play', 'player stops requesting the unplugged USB video');

  // Re-plugging the USB drive later re-adds, scans, and powers playback back on once.
  plugged = true;
  await app.checkUsbAutoplay();
  const replugDeadline = Date.now() + 5500;
  while (Date.now() < replugDeadline && (!app.controller.power || app.library.pool().length === 0)) {
    await new Promise(resolve => setTimeout(resolve, 25));
  }
  assert.equal(app.controller.power, true);
  assert.equal(app.library.pool().length, 1);
});

test('channel 042 guide marks offlineUsb when playing from USB without network', async t => {
  const usbDir = await fs.mkdtemp(path.join(os.tmpdir(), 'channelbox-offline-usb-'));
  await fs.writeFile(path.join(usbDir, 'Show.S01E01.mp4'), Buffer.alloc(128));
  let online = false;
  const storage = {
    roots: async () => ({ roots: [{ path: usbDir, kind: 'usb', label: 'OFFLINEUSB' }], warnings: [] }),
    mounted: async () => true,
    browse: async folder => ({ path: folder, folders: [], parent: null }),
    classify: async () => ({ path: usbDir, kind: 'usb', label: 'OFFLINEUSB' }),
  };
  const { app, get } = await fixture(t, { remote: true, storage, isOnline: () => online });
  t.after(async () => { await fs.rm(usbDir, { recursive: true, force: true }); });
  app.library.probeMedia = async () => ({ codec: 'h264', duration: 900, width: 1280, height: 720, metadataVersion: 1 });

  await app.checkUsbAutoplay();
  const deadline = Date.now() + 3000;
  while (Date.now() < deadline && app.library.pool().length === 0) {
    await new Promise(resolve => setTimeout(resolve, 25));
  }
  assert.equal(app.library.pool().length, 1);

  const offlineGuide = await (await get('/api/guide')).json();
  assert.equal(offlineGuide.offlineUsb, true);
  assert.equal(offlineGuide.online.offlineUsb, true);
  assert.match(offlineGuide.online.offlineMessage, /Restart with no USB drive connected/);

  online = true;
  const onlineGuide = await (await get('/api/guide')).json();
  assert.equal(onlineGuide.offlineUsb, false);
  assert.equal(onlineGuide.online.offlineUsb, false);
});

test('software update check compares versions and install starts updater only on standalone device', async t => {
  assert.equal(compareVersions('0.5.24', '0.5.23'), 1);
  assert.equal(compareVersions('0.5.23', '0.5.23'), 0);
  assert.equal(compareVersions('0.6.0', '0.5.99'), 1);

  let latest = '9.9.9';
  let startedCalls = 0;
  const { post, get } = await fixture(t, {
    remote: true,
    fetchUpdate: async () => ({ latest }),
    startUpdate: async () => { startedCalls++; return { ok: true, started: true }; },
  });

  const avail = await (await post('/api/update/check', {})).json();
  assert.equal(avail.current, VERSION);
  assert.equal(avail.latest, '9.9.9');
  assert.equal(avail.updateAvailable, true);
  assert.equal(avail.canInstall, true);

  latest = VERSION;
  const same = await (await post('/api/update/check', {})).json();
  assert.equal(same.updateAvailable, false);

  const install = await post('/api/update/install', {});
  assert.equal(install.status, 202);
  assert.equal(startedCalls, 1);
  assert.equal((await (await get('/api/update/status')).json()).state, 'idle');

  const pc = await fixture(t, { remote: false, fetchUpdate: async () => ({ latest: '9.9.9' }) });
  const pcInstall = await pc.post('/api/update/install', {});
  assert.equal(pcInstall.status, 400);
});

test('guide hold music volume defaults to 100, validates, persists across restart, and updates channel 042 live', async t => {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'channelbox-volume-'));
  t.after(async () => { await fs.rm(dir, { recursive: true, force: true }); });

  const app1 = createApp({ root: ROOT, dataDir: dir, remote: true, simulate: false });
  const get1 = endpoint => request(app1, endpoint);
  const post1 = (endpoint, data) => request(app1, endpoint, { method: 'POST', data });

  const initialStatus = await (await get1('/api/status')).json();
  assert.equal(initialStatus.guideMusic.volume, 100);

  // Tune to TV Guide (042)
  await post1('/api/control', { action: 'power' });
  await post1('/api/control', { action: 'tune', channel: 42 });
  await app1.controller.tick();
  const revBefore = app1.player.instruction().revision;
  const seqBefore = app1.player.instruction().sequence;
  assert.equal(app1.player.instruction().mode, 'guide');
  assert.equal(app1.player.instruction().guideMusicVolume, 100);

  // Invalid inputs return 400
  assert.equal((await post1('/api/guide-music/volume', { volume: 'loud' })).status, 400);
  assert.equal((await post1('/api/guide-music/volume', {})).status, 400);

  // Live adjustment (including 0% mute) updates instruction sequence WITHOUT restarting guide revision
  const res35 = await post1('/api/guide-music/volume', { volume: 35 });
  assert.equal(res35.status, 200);
  assert.equal((await res35.json()).guideMusic.volume, 35);
  assert.equal(app1.player.instruction().revision, revBefore);
  assert.ok(app1.player.instruction().sequence > seqBefore);
  assert.equal(app1.player.instruction().guideMusicVolume, 35);

  const res0 = await post1('/api/guide-music/volume', { volume: 0 });
  assert.equal(res0.status, 200);
  assert.equal(app1.player.instruction().guideMusicVolume, 0);

  // Clamping out-of-range numbers
  assert.equal((await (await post1('/api/guide-music/volume', { volume: 150 })).json()).guideMusic.volume, 100);
  assert.equal((await (await post1('/api/guide-music/volume', { volume: -20 })).json()).guideMusic.volume, 0);

  await post1('/api/guide-music/volume', { volume: 42 });
  await app1.close();

  // Persisted across app restart
  const app2 = createApp({ root: ROOT, dataDir: dir, remote: true, simulate: false });
  t.after(async () => { await app2.close(); });
  const restartedStatus = await (await request(app2, '/api/status')).json();
  assert.equal(restartedStatus.guideMusic.volume, 42);
  assert.equal(app2.player.instruction().guideMusicVolume, 42);
});

test('Last, Guide, live Closed Captions toggle, and safe system power endpoints work end-to-end', async t => {
  const powerCalls = [];
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'channelbox-features-'));
  t.after(async () => { await fs.rm(dir, { recursive: true, force: true }); });

  const app1 = createApp({
    root: ROOT, dataDir: dir, remote: true, simulate: false,
    systemPower: async action => { powerCalls.push(action); },
  });
  const get1 = endpoint => request(app1, endpoint);
  const post1 = (endpoint, data) => request(app1, endpoint, { method: 'POST', data });

  await post1('/api/control', { action: 'power' });
  // No previous channel yet -> last is a clean no-op
  let st = await (await post1('/api/control', { action: 'last' })).json();
  assert.equal(st.selected, 1);

  // Tune to 15, jump to Guide (42), then bounce back & forth with Last
  st = await (await post1('/api/control', { action: 'tune', channel: 15 })).json();
  assert.equal(st.selected, 15);
  st = await (await post1('/api/control', { action: 'guide' })).json();
  assert.equal(st.selected, 42);
  assert.equal(st.previous, 15);
  st = await (await post1('/api/control', { action: 'last' })).json();
  assert.equal(st.selected, 15);
  assert.equal(st.previous, 42);
  st = await (await post1('/api/control', { action: 'last' })).json();
  assert.equal(st.selected, 42);

  // Closed captions toggle via /api/control and /api/subtitles updates instruction without reloading
  assert.equal(st.subtitles, false);
  const revBefore = app1.player.instruction().revision;
  const seqBefore = app1.player.instruction().sequence;
  st = await (await post1('/api/control', { action: 'subtitles' })).json();
  assert.equal(st.subtitles, true);
  assert.equal(app1.player.instruction().subtitles, true);
  assert.equal(app1.player.instruction().revision, revBefore);
  assert.ok(app1.player.instruction().sequence > seqBefore);

  assert.equal((await post1('/api/subtitles', { enabled: 'yes' })).status, 400);
  const subOff = await post1('/api/subtitles', { enabled: false });
  assert.equal(subOff.status, 200);
  assert.equal((await subOff.json()).subtitles, false);
  await post1('/api/subtitles', { enabled: true });

  // Device report propagates CPU temp & Wi-Fi RSSI to /api/status player info
  app1.player.report({ connected: true, version: VERSION, cpuTempC: 49.5, wifiSignalDbm: -61 });
  const reported = await (await get1('/api/status')).json();
  assert.equal(reported.player.cpuTempC, 49.5);
  assert.equal(reported.player.wifiSignalDbm, -61);

  // Safe shutdown & reboot validation
  assert.equal((await post1('/api/system/power', { action: 'sleep' })).status, 400);
  const pwrRes = await post1('/api/system/power', { action: 'poweroff' });
  assert.equal(pwrRes.status, 202);
  assert.deepEqual(powerCalls, ['poweroff']);
  assert.equal(app1.player.instruction().systemAction, 'poweroff');
  await app1.close();

  // Subtitles state persists across restart
  const app2 = createApp({ root: ROOT, dataDir: dir, remote: true, simulate: false });
  t.after(async () => { await app2.close(); });
  const restarted = await (await request(app2, '/api/status')).json();
  assert.equal(restarted.subtitles, true);
  assert.equal(app2.player.instruction().subtitles, true);

  // Non-standalone PC mode rejects /api/system/power when no test hook is injected
  const pc = await fixture(t, { remote: false });
  assert.equal((await pc.post('/api/system/power', { action: 'poweroff' })).status, 400);
});

test('POST /api/scan/stop cancels an active scan, preserves indexed videos, unlocks sources, and allows rescanning', async t => {
  const mediaDir = await fs.mkdtemp(path.join(os.tmpdir(), 'channelbox-stop-scan-'));
  const otherDir = await fs.mkdtemp(path.join(os.tmpdir(), 'channelbox-stop-scan-other-'));
  t.after(async () => {
    await fs.rm(mediaDir, { recursive: true, force: true });
    await fs.rm(otherDir, { recursive: true, force: true });
  });
  await fs.writeFile(path.join(mediaDir, 'a-first.mp4'), Buffer.alloc(128));
  await fs.writeFile(path.join(mediaDir, 'b-second.mp4'), Buffer.alloc(128));

  const { app, post } = await fixture(t, { remote: false });
  let secondStartedResolve;
  const secondStarted = new Promise(resolve => { secondStartedResolve = resolve; });
  let probes = 0;
  let blockSecond = true;
  app.library.probeMedia = async (file, _ffprobe, { signal } = {}) => {
    probes++;
    if (blockSecond && probes === 2) {
      secondStartedResolve();
      return await new Promise((_resolve, reject) => {
        if (signal?.aborted) return reject(Object.assign(new Error('aborted'), { name: 'AbortError' }));
        signal?.addEventListener('abort', () => reject(Object.assign(new Error('aborted'), { name: 'AbortError' })), { once: true });
      });
    }
    return { codec: 'h264', duration: 600, width: 1280, height: 720, metadataVersion: 1 };
  };

  app.library.add(mediaDir, true);
  assert.equal((await post('/api/scan', {})).status, 202);
  await secondStarted;

  assert.equal(app.library.status.running, true);
  assert.equal((await post('/api/source', { type: 'local', path: otherDir, approved: true })).status, 409);

  const stopRes = await post('/api/scan/stop', {});
  assert.equal(stopRes.status, 200);
  const stopBody = await stopRes.json();
  assert.equal(stopBody.ok, true);
  assert.equal(stopBody.stopped, true);
  assert.equal(app.library.status.running, false);
  assert.equal(app.library.items.length, 1);
  assert.equal(app.library.status.errors.length, 0);

  // Immediately unlocked: adding another source works right away and future scans complete normally.
  blockSecond = false;
  assert.equal((await post('/api/source', { type: 'local', path: otherDir, approved: true })).status, 200);
  const deadline = Date.now() + 3000;
  while (Date.now() < deadline && (app.library.status.running || app.library.items.length < 2)) {
    await new Promise(resolve => setTimeout(resolve, 25));
  }
  assert.equal(app.library.status.running, false);
  assert.equal(app.library.items.length, 2);
});
