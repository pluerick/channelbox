import test from 'node:test';
import assert from 'node:assert/strict';
import {ScanPacer} from '../src/scan-pacer.mjs';

test('new Pi probes wait for startup and yield again after controls without restarting the scan',async()=>{
  let now=0;const waits=[];
  const pacer=new ScanPacer({now:()=>now,sleep:async ms=>{waits.push(ms);now+=ms;}});
  pacer.start();assert.equal(await pacer.wait(),true);assert.equal(now,15000);
  assert.ok(Math.max(...waits)<=250);
  pacer.interact();assert.equal(await pacer.wait(),true);assert.equal(now,16500);
  assert.equal(await pacer.wait(),true);assert.equal(now,16750);
});

test('repeated channel presses extend the quiet period while metadata is waiting',async()=>{
  let now=0,pressed=false,pacer;
  pacer=new ScanPacer({now:()=>now,sleep:async ms=>{
    now+=ms;if(now>=500&&!pressed){pressed=true;pacer.interact();}
  }});
  pacer.interact();assert.equal(await pacer.wait(),true);
  assert.equal(pressed,true);assert.ok(now>=2000);
});

test('shutdown interrupts a waiting probe without waiting for the startup delay',async()=>{
  const pacer=new ScanPacer();pacer.start();
  const wait=pacer.wait();pacer.close();assert.equal(await wait,false);
});

test('shouldPause holds new probes while active and resumes once cleared',async()=>{
  let now=0,paused=true;const waits=[];
  const pacer=new ScanPacer({pauseMs:250,shouldPause:()=>paused,now:()=>now,sleep:async ms=>{
    waits.push(ms);now+=ms;if(waits.length>=3)paused=false;
  }});
  assert.equal(await pacer.wait(),true);
  assert.deepEqual(waits,[250,500,500]);
});
