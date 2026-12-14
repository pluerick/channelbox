import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import {StateWriter} from '../src/state-writer.mjs';

test('a blocked disk save never blocks new requests and flush keeps the newest state',async()=>{
  const writer=new StateWriter('unused',{delay:60000});const seen=[];let release;
  writer.write=async value=>{seen.push(value);if(seen.length===1)await new Promise(resolve=>release=resolve);};
  writer.request({channel:1});const first=writer.flush();
  for(let channel=2;channel<=200;channel++)writer.request({channel});
  assert.equal(writer.latest.channel,200);assert.equal(seen.length,1);
  release();await first;assert.deepEqual(seen,[{channel:1},{channel:200}]);
  await writer.flush();
});

test('queued saves produce readable atomic state and retain the previous backup',async t=>{
  const directory=await fs.mkdtemp(path.join(os.tmpdir(),'channelbox-save-'));
  t.after(async()=>{assert.ok(directory.startsWith(os.tmpdir()));await fs.rm(directory,{recursive:true,force:true});});
  const file=path.join(directory,'state.json'),writer=new StateWriter(file,{delay:60000});
  writer.request({channel:29});await writer.flush();writer.request({channel:30});await writer.flush();
  assert.deepEqual(JSON.parse(await fs.readFile(file,'utf8')),{channel:30});
  assert.deepEqual(JSON.parse(await fs.readFile(file+'.bak','utf8')),{channel:29});
  assert.equal(await fs.readFile(file,'utf8'),'{"channel":30}');
});
