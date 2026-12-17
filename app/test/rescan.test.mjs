import test from 'node:test';
import assert from 'node:assert/strict';
import {Scheduler} from '../src/scheduler.mjs';
import {Controller} from '../src/controller.mjs';

const items=Array.from({length:700},(_,i)=>({
  id:'episode-'+i,path:`/TV/Show ${i%30}/Show ${i%30}.S01E${i+1}.mkv`,
  duration:(22+i%29)*60,metadata:{show:'Show '+(i%30),season:1,episode:i+1,title:'Episode '+i},
}));
function setup(pool=items){
  let now=Date.UTC(2026,11,11,3,12);
  const scheduler=new Scheduler({},()=>now);scheduler.setPool(pool);scheduler.tune(29);
  return {scheduler,advance:seconds=>now+=seconds*1000};
}
function uniqueIntervals(scheduler){
  const files=new Map();
  for(const slots of Object.values(scheduler.data.channels))for(const slot of slots){
    if(!files.has(slot.id))files.set(slot.id,[]);
    files.get(slot.id).push(slot);
  }
  for(const slots of files.values()){
    slots.sort((a,b)=>a.startsAt-b.startsAt);
    for(let i=1;i<slots.length;i++)assert.ok(slots[i].startsAt>=slots[i-1].endsAt,
      `${slots[i].id} overlaps on ${slots[i-1].channel} and ${slots[i].channel}`);
  }
}
function identity(scheduler){
  const {seed,generatedAt,selected,guideScroll,channelTypes}=scheduler.data;
  return structuredClone({seed,generatedAt,selected,guideScroll,channelTypes});
}

test('added files and corrected metadata or durations preserve the dial and every committed program',()=>{
  const {scheduler,advance}=setup();
  const before=identity(scheduler),programs=structuredClone(scheduler.data.channels),current=scheduler.peek();
  const added={id:'new-episode',path:'/TV/New Show/New Show.S01E01.mkv',duration:1800,codec:'h264'};
  let pool=[...items,added];
  assert.equal(scheduler.setPool(pool),true);
  pool=pool.map(item=>item.id===current.id?{...item,duration:item.duration+.25,metadata:{...item.metadata,title:'Corrected title'}}:item);
  assert.equal(scheduler.setPool(pool),true);
  assert.deepEqual(identity(scheduler),before);
  assert.deepEqual(scheduler.data.channels,programs);
  assert.equal(scheduler.data.pool.find(item=>item.id===current.id).duration,current.duration+.25);
  assert.equal(scheduler.peek().duration,current.duration);
  advance(7);
  assert.equal(scheduler.peek().key,current.key);
  assert.ok(Math.abs(scheduler.peek().position-current.position-7)<1e-6);
  const restored=new Scheduler(structuredClone(scheduler.data),scheduler.now);
  assert.equal(restored.setPool(pool),false);
  assert.deepEqual(identity(restored),before);
  assert.equal(restored.peek().key,current.key);
});

test('removing the playing file repairs affected channels without retuning or changing other channels',()=>{
  const {scheduler}=setup();
  const before=identity(scheduler),programs=structuredClone(scheduler.data.channels),removed=scheduler.peek().id;
  assert.equal(scheduler.setPool(items.filter(item=>item.id!==removed)),true);
  assert.deepEqual(identity(scheduler),before);
  assert.equal(scheduler.peek().kind,'video');assert.notEqual(scheduler.peek().id,removed);
  assert.ok(scheduler.peek().position<1e-6);
  for(const[channel,slots]of Object.entries(programs)){
    if(!slots.some(slot=>slot.id===removed&&slot.endsAt>scheduler.now()))assert.deepEqual(scheduler.data.channels[channel],slots);
  }
  assert.ok(Object.values(scheduler.data.channels).flat().every(slot=>slot.endsAt<=scheduler.now()||slot.id!==removed));
  uniqueIntervals(scheduler);
});

test('removing a later program keeps the currently playing program and its clock',()=>{
  const {scheduler}=setup();
  const before=identity(scheduler),current=scheduler.peek();
  const slots=scheduler.data.channels[29];
  const futureIndex=slots.findIndex(slot=>slot.startsAt>=current.endsAt&&slot.id!==current.id);
  assert.ok(futureIndex>=0);
  const removed=slots[futureIndex].id,prefix=structuredClone(slots.slice(0,futureIndex));
  scheduler.setPool(items.filter(item=>item.id!==removed));
  assert.deepEqual(identity(scheduler),before);
  assert.equal(scheduler.peek().key,current.key);assert.equal(scheduler.peek().position,current.position);
  assert.deepEqual(scheduler.data.channels[29].slice(0,prefix.length),prefix);
  uniqueIntervals(scheduler);
});

test('new files expand onto duplicate channels without resetting watched channels or the guide clock',()=>{
  const {scheduler}=setup(items.slice(0,3));
  assert.equal(scheduler.guide().filter(row=>row.kind==='video').length,199);
  const before=identity(scheduler),existing=structuredClone(scheduler.data.channels[29]);
  scheduler.setPool(items.slice(0,5));
  assert.deepEqual(identity(scheduler),before);
  assert.deepEqual(scheduler.data.channels[29],existing);
  const playing=scheduler.guide().filter(row=>row.kind==='video');
  assert.equal(playing.length,199);
  assert.equal(new Set(playing.map(row=>row.id)).size,5);
  scheduler.tune(42);const guide=identity(scheduler);
  scheduler.setPool([]);assert.deepEqual(identity(scheduler),guide);
  assert.equal(scheduler.peek().kind,'guide');
  scheduler.setPool(items.slice(0,5));assert.deepEqual(identity(scheduler),guide);
  assert.equal(scheduler.guide().filter(row=>row.kind==='video').length,199);
});

test('discovering an earlier-sorting duplicate does not displace the scheduled copy',()=>{
  const original={id:'z-original',path:'/TV/A Show/A Show.S01E01.mkv',duration:1800,codec:'h264'};
  const {scheduler}=setup([original]);
  scheduler.tune(1);const before=structuredClone(scheduler.data);
  assert.equal(scheduler.setPool([{...original,id:'a-copy',path:'/Copies/A Show.S01E01.mkv'},original]),false);
  assert.deepEqual(scheduler.data,before);
});

test('a repaired channel cannot borrow a file already booked on another channel later in its runtime',()=>{
  const now=Date.UTC(2026,11,11,3,12);
  const media=[{id:'removed',path:'/removed.mkv',duration:600,codec:'h264'},{id:'long',path:'/long.mkv',duration:600,codec:'h264'},
    {id:'busy',path:'/busy.mkv',duration:300,codec:'h264'},{id:'spare',path:'/spare.mkv',duration:120,codec:'h264'}];
  const scheduler=new Scheduler({},()=>now);scheduler.setPool(media);scheduler.data.selected=29;
  const make=(channel,id,start,end)=>({channel,id,duration:(end-start)/1000,startsAt:start,endsAt:end,key:`old/${channel}/${id}`});
  scheduler.data.channels={29:[make(29,'removed',now-60000,now+60000)],30:[
    make(30,'busy',now-1000,now+300000),make(30,'long',now+300000,now+900000),
  ]};
  scheduler.data.channelTypes={29:'movie',30:'movie'};
  const committed=structuredClone(scheduler.data.channels[30]);
  scheduler.setPool(media.filter(item=>item.id!=='removed'));
  assert.equal(scheduler.peek(29).id,'spare');
  assert.deepEqual(scheduler.data.channels[30].slice(0,2),committed);
  uniqueIntervals({data:{channels:{29:[scheduler.data.channels[29][0]],30:committed}}});
});

test('rescans leave an active or opening player alone and only a changed current program starts a new tune',async()=>{
  const {scheduler}=setup();
  let pool=items,finish;
  const played=[],tunes=[],library={items:pool,pool:()=>pool,approved:item=>pool.some(entry=>entry.id===item.id),
    playbackPath:item=>new Promise(resolve=>{finish=()=>resolve(item.path);})};
  const player={backend:'local-pi',beginTune:feedback=>tunes.push(feedback),play:async file=>played.push(file)};
  const controller=new Controller(scheduler,library,player,()=>{},{power:true});
  const opening=controller.tick(),key=scheduler.peek().key,revision=controller.revision;
  pool=[...pool,{id:'new',path:'/new.mkv',duration:7200,codec:'h264'}];library.items=pool;
  controller.syncPool();
  assert.equal(controller.revision,revision);assert.equal(scheduler.peek().key,key);assert.equal(tunes.length,0);
  finish();await opening;
  const lastKey=controller.lastKey;
  pool=pool.map(item=>({...item,duration:item.duration+.01}));library.items=pool;
  controller.syncPool();await controller.tick();
  assert.equal(controller.lastKey,lastKey);assert.equal(played.length,1);assert.equal(tunes.length,0);
  const removed=scheduler.peek().id;
  pool=pool.filter(item=>item.id!==removed);library.items=pool;controller.syncPool();
  assert.equal(tunes.length,1);assert.equal(tunes[0].channel,29);
  assert.notEqual(scheduler.peek().id,removed);controller.close();
});
