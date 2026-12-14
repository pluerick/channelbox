import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {execFile} from 'node:child_process';
import {promisify} from 'node:util';
import {CredentialVault} from '../src/secrets.mjs';

const execute=promisify(execFile),project=fileURLToPath(new URL('../..',import.meta.url));
const windows={skip:process.platform!=='win32',timeout:20000};
async function fixture(t){
  const root=await fs.mkdtemp(path.join(os.tmpdir(),'channelbox migration '));
  t.after(async()=>{
    assert.ok(path.resolve(root).startsWith(path.resolve(os.tmpdir())+path.sep));
    await fs.rm(root,{recursive:true,force:true});
  });
  await fs.copyFile(path.join(project,'Export-Migration.ps1'),path.join(root,'Export-Migration.ps1'));
  await fs.cp(path.join(project,'app/src'),path.join(root,'app/src'),{recursive:true});
  await fs.mkdir(path.join(root,'app/scripts'),{recursive:true});
  await fs.copyFile(path.join(project,'app/scripts/export-device.mjs'),path.join(root,'app/scripts/export-device.mjs'));
  return root;
}
async function seed(directory){
  await fs.mkdir(directory,{recursive:true});
  const state={secret:'test-phone-key',pairingCode:'TESTPAIR',ir:{enabled:true,bindings:{power:{protocol:9,scancode:'0x1'}}},
    library:{sources:[{id:'share',type:'smb',path:'smb://example/Media',approved:true}],items:[
      {id:'h264',sourceId:'share',codec:'h264',duration:120},{id:'hevc',sourceId:'share',codec:'hevc',duration:120}]}};
  await fs.writeFile(path.join(directory,'state.json'),JSON.stringify(state));
  await new CredentialVault(directory,{platform:'linux'}).set('share','fixture password');
}
async function run(root,args=[]){
  return execute('powershell.exe',['-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',
    path.join(root,'Export-Migration.ps1'),...args],{cwd:os.tmpdir(),windowsHide:true,timeout:15000});
}
async function exported(root){
  const {stdout}=await execute('tar.exe',['-xOf',path.join(root,'channelbox-migration.tar.gz'),'migration/state.json'],{windowsHide:true});
  return JSON.parse(stdout);
}

test('Windows PowerShell 5.1 exports the default catalog from a script path containing spaces',windows,async t=>{
  const {stdout:version}=await execute('powershell.exe',['-NoProfile','-NonInteractive','-Command','[Console]::Write($PSVersionTable.PSVersion.ToString())'],{windowsHide:true});
  assert.match(version,/^5\.1\./);
  const root=await fixture(t),source=path.join(root,'server-data');await seed(source);
  const before=await fs.readFile(path.join(source,'state.json')),result=await run(root),state=await exported(root);
  assert.match(result.stdout,/"media":1,"credentials":1,"irBindings":1/);
  assert.equal(state.pairingCode,'TESTPAIR');assert.equal(state.ir.enabled,true);
  assert.equal(state.library.items.length,1);assert.equal(state.library.items[0].codec,'h264');
  assert.deepEqual(await fs.readFile(path.join(source,'state.json')),before);
});

test('Windows migration honors an explicit source directory independently of the current folder',windows,async t=>{
  const root=await fixture(t),source=path.join(root,'custom source');await seed(source);
  await run(root,['-SourceData',source]);
  assert.equal((await exported(root)).pairingCode,'TESTPAIR');
});

test('an export failure leaves the last completed migration archive intact',windows,async t=>{
  const root=await fixture(t),archive=path.join(root,'channelbox-migration.tar.gz');
  await fs.writeFile(archive,'last completed export');
  await assert.rejects(run(root),error=>error.code!==0&&/Migration export failed|library state was not found/.test(error.stdout+error.stderr));
  assert.equal(await fs.readFile(archive,'utf8'),'last completed export');
});
