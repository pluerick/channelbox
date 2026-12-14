import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import {Library} from '../src/library.mjs';

test('canceling a paced SMB scan retains the cached catalog and does not reject unprobed files',async()=>{
  let changed=false,probes=0;
  const source={id:'share',type:'smb',path:'smb://nas/Media',approved:true};
  const network={list:async()=>['First.mp4','Second.mp4'].map(Path=>({Path,Size:changed?11:10,ModTime:'2026-12-12T00:00:00Z'})),
    playbackURL:async(source,file)=>file};
  const library=new Library({sources:[source]},'ffprobe',()=>{},network,async()=>{probes++;return {codec:'h264',duration:120};});
  await library.scan();const ids=library.items.map(item=>item.id);assert.equal(probes,2);
  let gates=0;library.beforeProbe=async()=>{gates++;return true;};
  await library.scan();assert.equal(gates,0,'cached metadata must bypass pacing');
  changed=true;library.beforeProbe=async()=>{library.stop();return false;};await library.scan();
  assert.deepEqual(library.items.map(item=>item.id),ids);assert.equal(probes,2);
  assert.equal(library.rejected.length,0);assert.deepEqual(library.status.errors,[]);
  assert.equal(source.online,true);assert.equal(library.status.running,false);
});

test('SMB scanning skips trash and system metadata before invoking the video probe',async()=>{
  const probes=[],paths=['$RECYCLE.BIN/user/movie.mp4','.Trash-1000/files/movie.mkv',
    'System Volume Information/index.mkv','.recycle/deleted.mp4','TV/Show.S01E01.mkv'];
  const network={list:async()=>paths.map(Path=>({Path,Size:10,ModTime:'2026-12-12T00:00:00Z'})),playbackURL:async(source,file)=>file};
  const source={id:'share',type:'smb',path:'smb://nas/Media',approved:true};
  const library=new Library({sources:[source]},'ffprobe',()=>{},network,async file=>{probes.push(file);return {codec:'h264',duration:120};});
  await library.scan();
  assert.deepEqual(probes,['TV/Show.S01E01.mkv']);assert.equal(library.pool().length,1);
  assert.equal(library.status.skipped,4);assert.deepEqual(library.status.errors,[]);
  const cached=new Library({sources:[source],items:[{id:'trash',sourceId:'share',path:'smb://nas/Media/%24RECYCLE.BIN/movie.mp4',codec:'h264',duration:120,approval:true}]});
  assert.equal(cached.items.length,0);
});

test('in-flight probes retain the latest approval choice and transient failures retain exclusions on retry',async t=>{
  const directory=await fs.mkdtemp(path.join(os.tmpdir(),'channelbox-progress-'));
  t.after(async()=>{assert.ok(directory.startsWith(os.tmpdir()));await fs.rm(directory,{recursive:true,force:true});});
  const file=path.join(directory,'film.mp4');await fs.writeFile(file,'first');
  const library=new Library({},'ffprobe',()=>{},null,async()=>({codec:'h264',duration:120}));
  library.add(directory,true);await library.scan();library.items[0].approval=true;
  await fs.appendFile(file,'changed');
  let release,entered;
  const blocked=new Promise(resolve=>release=resolve),started=new Promise(resolve=>entered=resolve);
  library.probeMedia=async()=>{entered();await blocked;return {codec:'h264',duration:120};};
  const scan=library.scan();await started;library.items[0].approval=false;release();await scan;
  assert.equal(library.items[0].approval,false);assert.equal(library.pool().length,0);
  await fs.appendFile(file,'changed again');
  library.probeMedia=async()=>{throw Error('temporary network error');};await library.scan();
  assert.equal(library.items.length,0);assert.equal(library.rejected[0].approval,false);
  library.rejected[0].retryAt=0;library.probeMedia=async()=>({codec:'h264',duration:120});
  await library.scan();assert.equal(library.items[0].approval,false);assert.equal(library.pool().length,0);
});

test('local USB or SD folder scans skip recycle-bin contents too',async t=>{
  const directory=await fs.mkdtemp(path.join(os.tmpdir(),'channelbox-trash-'));
  t.after(async()=>{assert.ok(directory.startsWith(os.tmpdir()));await fs.rm(directory,{recursive:true,force:true});});
  await fs.mkdir(path.join(directory,'$RECYCLE.BIN'));await fs.writeFile(path.join(directory,'$RECYCLE.BIN','deleted.mp4'),'deleted');
  await fs.writeFile(path.join(directory,'good.mp4'),'good');const probes=[];
  const library=new Library({},'ffprobe',()=>{},null,async file=>{probes.push(file);return {codec:'h264',duration:120};});
  library.add(directory,true);await library.scan();assert.deepEqual(probes,[path.join(directory,'good.mp4')]);
  assert.equal(library.pool().length,1);
});
