import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import fssync from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {execFile} from 'node:child_process';
import {promisify} from 'node:util';
import {fileURLToPath} from 'node:url';
import {findTool} from '../src/tools.mjs';
const root=fileURLToPath(new URL('..',import.meta.url));
const bundled=path.resolve(root,'../tools/mpv.exe'),legacy=path.resolve(root,'../../channelbox/tools/mpv.exe');
const mpv=findTool('mpv',root)||[bundled,legacy].find(file=>fssync.existsSync(file));
test('the native Lua guide renders half-hours, weather and persistent random scrolling without an encoder',
  {skip:!mpv,timeout:10000},async t=>{
    const dir=await fs.mkdtemp(path.join(os.tmpdir(),'channelbox-guide-'));
    t.after(async()=>{assert.ok(path.resolve(dir).startsWith(path.resolve(os.tmpdir())+path.sep));await fs.rm(dir,{recursive:true,force:true});});
    const now=1800000000000;
    const snapshot={now,clock:'3:12 PM',headers:['3:00 PM','3:30 PM','4:00 PM'],
      scroll:{startedAt:now,offsetRows:28,pixelsPerSecond:22},online:{currentWeather:{temp:68,condition:'Clear',icon:'sun'},weather:[{label:'TODAY',high:72,low:50,condition:'Clear'}]},
      channels:Array.from({length:200},(_,i)=>({channel:i+1,title:'Program '+i,programs:[{title:'A show '+i,startsAt:now-3600000,endsAt:now+3600000}]}))};
    const file=path.join(dir,'guide.json');await fs.writeFile(file,JSON.stringify(snapshot));
    const {stdout,stderr}=await promisify(execFile)(mpv,['--no-config','--idle=yes','--vo=null','--ao=null',
      '--script='+path.join(root,'test/fixtures/native-guide-test.lua'),
      '--script-opts=guide-test-source='+path.join(root,'device/channelbox-guide.lua')+',guide-test-data='+file],{windowsHide:true,timeout:8000});
    assert.match(stdout+stderr,/NATIVE_GUIDE_OK/);
  });
