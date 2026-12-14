import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import {execFile} from 'node:child_process';
import {promisify} from 'node:util';

const execute=promisify(execFile);
const version=JSON.parse(await fs.readFile(new URL('../package.json',import.meta.url),'utf8')).version;

async function launcher(t, initial, args=[]) {
  const directory=await fs.mkdtemp(path.join(os.tmpdir(),'channelbox-launcher-'));
  let health=initial;
  const requests=[];
  const server=http.createServer((req,res)=>{
    requests.push(req.url);
    res.setHeader('Content-Type','application/json');
    if(req.url==='/api/dev/restart'){
      health={...health,version,pid:102};res.end('{"ok":true}');return;
    }
    if(req.url==='/api/health'&&health){res.end(JSON.stringify(health));return;}
    res.writeHead(404);res.end('{}');
  });
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  t.after(async()=>{
    server.closeAllConnections();await new Promise(resolve=>server.close(resolve));
    assert.ok(path.resolve(directory).startsWith(path.resolve(os.tmpdir())+path.sep));
    await fs.rm(directory,{recursive:true,force:true});
  });
  await fs.mkdir(path.join(directory,'app'));
  await fs.writeFile(path.join(directory,'app','package.json'),JSON.stringify({version}));
  const source=await fs.readFile(new URL('../../Start-Dev.ps1',import.meta.url),'utf8');
  // Change only the test copy's endpoint so this exercises the real launcher
  // without contacting or restarting the user's preview on port 8780.
  await fs.writeFile(path.join(directory,'Start-Dev.ps1'),source.replaceAll('127.0.0.1:8780',`127.0.0.1:${server.address().port}`));
  const result=await execute('powershell.exe',['-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',path.join(directory,'Start-Dev.ps1'),...args],{timeout:12000,windowsHide:true});
  return {requests,health,result,directory};
}
const windows={skip:process.platform!=='win32',timeout:15000};
const preview={application:'channelbox',mode:'windows-dev',pid:101};

test('starting a stale preview refreshes it to the installed version automatically',windows,async t=>{
  const result=await launcher(t,{...preview,version:'0.5.0-old'});
  assert.equal(result.health.version,version);
  assert.equal(result.requests.filter(url=>url==='/api/dev/restart').length,1);
  assert.match(result.result.stdout,/refreshed/);
});
test('the updater restarts an active preview even when its version already matches',windows,async t=>{
  const result=await launcher(t,{...preview,version},['-IfRunning','-Restart']);
  assert.equal(result.requests.filter(url=>url==='/api/dev/restart').length,1);
  assert.equal(result.health.pid,102);
});
test('an update leaves a stopped preview stopped and does not create development data',windows,async t=>{
  const result=await launcher(t,null,['-IfRunning','-Restart']);
  assert.ok(result.requests.every(url=>url==='/api/health'));
  await assert.rejects(fs.access(path.join(result.directory,'dev-data')));
});
