import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import {Library} from '../src/library.mjs';
import {Storage} from '../src/storage.mjs';
import {DevicePlayer} from '../src/device-player.mjs';
import {exportDevice} from '../scripts/export-device.mjs';
import {configureDevice} from '../scripts/configure-device.mjs';
import {CredentialVault} from '../src/secrets.mjs';
import {exec,findTool} from '../src/tools.mjs';

async function directory(t){
  const dir=await fs.mkdtemp(path.join(os.tmpdir(),'channelbox-standalone-'));
  t.after(async()=>{assert.ok(path.resolve(dir).startsWith(path.resolve(os.tmpdir())+path.sep));await fs.rm(dir,{recursive:true,force:true});});return dir;
}
const ffmpeg=findTool('ffmpeg',process.cwd()),ffprobe=findTool('ffprobe',process.cwd());
test('real ffprobe indexing accepts H.264 and skips HEVC despite misleading filenames',
  {skip:!ffmpeg||!ffprobe,timeout:30000},async t=>{
    const dir=await directory(t);
    for(const [name,codec,extra] of [['Actually HEVC.mp4','libx264',[]],['Actually H264.mkv','libx265',['-x265-params','pools=1:frame-threads=1:log-level=error']]]){
      await exec(ffmpeg,['-hide_banner','-loglevel','error','-f','lavfi','-i','color=c=black:s=64x64:r=2',
        '-t','1','-threads','1','-c:v',codec,...extra,'-pix_fmt','yuv420p',path.join(dir,name)],{windowsHide:true,timeout:15000});
    }
    const library=new Library({},ffprobe);library.add(dir,true);await library.scan();
    assert.equal(library.items.length,1);assert.equal(library.items[0].title,'Actually HEVC');
    assert.equal(library.items[0].codec,'h264');assert.equal(library.pool().length,1);
    assert.equal(library.rejected.length,1);assert.equal(library.rejected[0].codec,'hevc');
    assert.deepEqual(library.status.errors,[]);
  });
test('only verified H.264 enters a new local library; rejected codecs are cached and changed files are reprobed',async t=>{
  const dir=await directory(t);
  for(const name of ['Good.mp4','HEVC.mp4','AV1.mkv','Unknown.avi'])await fs.writeFile(path.join(dir,name),'test');
  let probes=0,converted=false;
  const library=new Library({},'ffprobe',()=>{},null,async file=>{
    probes++;return {duration:1800,codec:file.endsWith('Good.mp4')||converted&&file.endsWith('HEVC.mp4')?'h264':file.endsWith('HEVC.mp4')?'hevc':file.endsWith('AV1.mkv')?'av1':undefined};
  });
  library.add(dir,true);await library.scan();
  assert.deepEqual(library.items.map(item=>item.title),['Good']);assert.equal(library.pool().length,1);
  assert.equal(library.rejected.length,3);assert.equal(probes,4);
  await library.scan();assert.equal(probes,4);
  converted=true;await fs.appendFile(path.join(dir,'HEVC.mp4'),'changed');await library.scan();
  assert.equal(probes,5);assert.equal(library.pool().length,2);assert.equal(library.rejected.length,2);
  assert.ok(library.items.every(item=>item.codec==='h264'));
});
test('existing catalogs and explicit approval cannot bypass the H.264 gate',()=>{
  const source={id:'s',approved:true};
  const h264={id:'ok',sourceId:'s',codec:'h264',duration:120};
  const hevc={id:'bad',sourceId:'s',codec:'hevc',duration:120,approval:true};
  const unknown={id:'unknown',sourceId:'s',duration:120,approval:true};
  const library=new Library({sources:[source],items:[h264,hevc,unknown]},null);
  assert.deepEqual(library.items,[h264]);assert.equal(library.rejected.length,2);
  assert.equal(library.approved(hevc),false);assert.equal(library.approved(unknown),false);
});
test('SMB scans apply the same gate and retain an offline H.264 catalog',async()=>{
  let offline=false,probes=0;
  const source={id:'s',type:'smb',path:'smb://nas/Media',approved:true};
  const network={list:async()=>{if(offline)throw Error('offline');return ['H264.mp4','HEVC.mp4'].map(Path=>({Path,Size:10,ModTime:'2026-12-12T00:00:00Z'}));},playbackURL:async(s,file)=>file};
  const library=new Library({sources:[source]},'ffprobe',()=>{},network,async file=>{probes++;return {duration:90,codec:file.startsWith('H264')?'h264':'hevc'};});
  await library.scan();assert.equal(library.items.length,1);assert.equal(library.rejected.length,1);
  await library.scan();assert.equal(probes,2);offline=true;await library.scan();assert.equal(library.pool().length,1);
});
test('an unplugged USB drive retains its index instead of treating its empty mount directory as deleted media',async t=>{
  const dir=await directory(t),file=path.join(dir,'film.mp4');await fs.writeFile(file,'test');
  let mounted=true;
  const storage={mounted:async()=>mounted};
  const library=new Library({},'ffprobe',()=>{},null,async()=>({codec:'h264',duration:120}),storage);
  const source=library.add(dir,true);source.kind='usb';source.mountRoot=dir;
  await library.scan();assert.equal(library.items.length,1);
  mounted=false;await fs.unlink(file);await library.scan();
  assert.equal(source.online,false);assert.equal(library.items.length,1);assert.equal(library.pool().length,1);
});
test('device playback returns local media and a local guide without starting or exposing a conversion stream',async()=>{
  const player=new DevicePlayer();
  await player.play('/home/rplue/Media/test.mp4',42,()=>47);
  assert.equal(player.instruction().mediaPath,'/home/rplue/Media/test.mp4');assert.equal(player.instruction().position,47);
  assert.equal(player.instruction().streamPath,undefined);assert.equal(player.state().backend,'local-pi');
  player.prepareGuide=()=>{};player.guidePath='/run/channelbox-core/guide.json';await player.playGuide();
  assert.equal(player.instruction().mode,'guide');assert.equal(player.instruction().guidePath,player.guidePath);
  assert.equal(player.instruction().mediaPath,null);await player.standby();assert.equal(player.instruction().mode,'standby');
});
test('device folder browsing handles USB roots and blocks escapes or symlinks',async t=>{
  const dir=await directory(t),usb=path.join(dir,'USB');await fs.mkdir(usb);await fs.mkdir(path.join(usb,'Movies'));
  const storage=new Storage({discover:async()=>[{path:usb,label:'USB',kind:'usb'}]});
  assert.equal((await storage.roots()).roots[0].kind,'usb');
  assert.deepEqual((await storage.browse(usb)).folders,[{name:'Movies',path:path.join(await fs.realpath(usb),'Movies')}]);
  await assert.rejects(storage.browse(dir),/outside/);
  if(process.platform!=='win32'){await fs.symlink(dir,path.join(usb,'escape'));await assert.rejects(storage.browse(path.join(usb,'escape')),/outside/);}
});
test('migration retains share login, phone pairing and IR; device configuration keeps buttons but removes PC dependency',async t=>{
  const dir=await directory(t),source=path.join(dir,'old'),dest=path.join(dir,'migration');await fs.mkdir(source);
  const state={secret:'phone-secret',pairingCode:'PAIRCODE',ir:{enabled:true,bindings:{power:{protocol:9,scancode:'0x01'}}},
    library:{sources:[{id:'s',type:'smb',path:'smb://nas/Media',approved:true}],items:[{id:'ok',sourceId:'s',codec:'h264',duration:100},{id:'bad',sourceId:'s',codec:'hevc',duration:100}]}};
  await fs.writeFile(path.join(source,'state.json'),JSON.stringify(state));
  const original=new CredentialVault(source,{platform:'linux'});await original.set('s','keep this exact password');
  const result=await exportDevice(source,dest);assert.equal(result.media,1);assert.equal(result.credentials,1);assert.equal(result.irBindings,1);
  const migrated=new CredentialVault(dest,{platform:'linux'});assert.equal(await migrated.get('s'),'keep this exact password');
  const config=path.join(dir,'config.json');await fs.writeFile(config,JSON.stringify({server:'http://old-pc:8779',buttons:true,audio_device:'alsa/test'}));
  configureDevice(dest,config);
  const next=JSON.parse(await fs.readFile(config,'utf8')),saved=JSON.parse(await fs.readFile(path.join(dest,'state.json'),'utf8'));
  assert.equal(next.server,'http://127.0.0.1:8779');assert.equal(next.buttons,true);assert.equal(next.audio_device,'alsa/test');
  assert.equal(next.token,saved.deviceToken);assert.equal(saved.secret,'phone-secret');assert.equal(saved.ir.enabled,true);
  assert.equal(saved.library.items.length,1);assert.equal(saved.library.rejected.length,1);
});
