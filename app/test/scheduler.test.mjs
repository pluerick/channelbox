import test from 'node:test';
import assert from 'node:assert/strict';
import { Scheduler, showWeight, HALF_HOUR } from '../src/scheduler.mjs';
const media=Array.from({length:240},(_,i)=>({id:'file-'+i,path:'/media/'+i+'.mkv',duration:180+i*7,metadata:{show:'Show '+(i%12),season:1,episode:i+1,title:'Episode '+i}}));
function setup(pool=media){let now=10000000;const scheduler=new Scheduler({},()=>now);scheduler.setPool(pool);return {scheduler,advance:s=>{now+=s*1000;},at:t=>{now=t;}};}
function unique(rows){const playing=rows.filter(r=>r.kind==='video');assert.equal(new Set(playing.map(r=>r.id)).size,playing.length);for(const r of playing)assert.ok(r.position>=0&&r.position<r.duration);}
function typeCounts(scheduler,rows=scheduler.guide()){
  const byId=new Map(scheduler.data.pool.map(item=>[item.id,item]));
  const counts={tv:0,movie:0};
  for(const row of rows)if(row.kind==='video')counts[byId.get(row.id).mediaType]++;
  return counts;
}

test('rapid reads reuse maintenance work while clocks advance and horizon extensions still occur',()=>{
  const {scheduler,at}=setup();
  const start=scheduler.now(),serial=scheduler.data.serial;
  const original=scheduler.data.pool.map.bind(scheduler.data.pool);let builds=0;
  scheduler.data.pool.map=(...args)=>{builds++;return original(...args);};
  const first=scheduler.peek();
  for(let i=1;i<=500;i++){at(start+i);scheduler.peek();}
  assert.equal(builds,0);assert.equal(scheduler.data.serial,serial);
  assert.ok(scheduler.peek().position>first.position);
  at(start+3*3600000);scheduler.peek();assert.ok(builds>0);
  unique(scheduler.guide());
});

test('the guide has a persistent random clock that is independent of tuning and renderer sessions',()=>{
  const {scheduler,advance}=setup();
  const clock=scheduler.guideScroll();
  assert.ok(clock.offsetRows>=0&&clock.offsetRows<200);
  assert.equal(clock.pixelsPerSecond,22);
  assert.equal(clock.startedAt,scheduler.data.generatedAt);
  scheduler.tune(42);advance(30);scheduler.tune(29);advance(70);scheduler.tune(42);
  assert.deepEqual(scheduler.guideScroll(),clock);
  const restored=new Scheduler(structuredClone(scheduler.data),scheduler.now);
  assert.deepEqual(restored.guideScroll(),clock);
  advance(10);restored.reset();
  assert.equal(restored.guideScroll().startedAt,clock.startedAt+110000);
});

test('old saved lineups gain a deterministic guide clock without changing video schedules or RNG state',()=>{
  const {scheduler}=setup();
  const saved=structuredClone(scheduler.data);delete saved.guideScroll;
  const first=new Scheduler(saved,scheduler.now),second=new Scheduler(saved,scheduler.now);
  assert.deepEqual(first.guideScroll(),second.guideScroll());
  assert.deepEqual(first.data.channels,saved.channels);
  assert.equal(first.data.serial,saved.serial);
  assert.equal(first.guideScroll().startedAt,saved.generatedAt);
});

test('new lineups align initial starts or a short video transition while preserving runtimes',()=>{
  const now=Date.UTC(2026,11,10,19,12);
  const aligned=new Scheduler({},()=>now);
  aligned.setPool([{id:'long',path:'/long.mkv',duration:90*60}]);
  const first=aligned.peek(1);
  assert.equal(first.startsAt%HALF_HOUR,0);
  assert.equal(first.endsAt-first.startsAt,first.duration*1000);
  assert.ok(first.position>=0&&first.position<first.duration);
  const shortTime=Date.UTC(2026,11,10,19,25);
  const short=new Scheduler({},()=>shortTime);
  short.setPool([{id:'short',path:'/short.mkv',duration:22*60}]);
  assert.equal(short.peek(1).endsAt%HALF_HOUR,0);
  assert.equal(short.peek(1).duration,22*60);
});

test('the guide retains the current half-hour history and commits at least ninety minutes ahead',()=>{
  let now=Date.UTC(2026,11,10,19,0);
  const s=new Scheduler({},()=>now);
  s.setPool([{id:'short',path:'/short.mkv',duration:20*60}]);
  const first=s.peek(1);
  now+=25*60*1000;
  s.guide();
  assert.equal(s.data.channels[1][0].key,first.key);
  assert.ok(s.data.channels[1].at(-1).endsAt>=now+90*60*1000);
  assert.notEqual(s.peek(1).key,first.key);
});
test('all 199 content channels are generated before tuning, with 042 permanently reserved',()=>{
  const {scheduler}=setup();const before=structuredClone(scheduler.data.channels);const guide=scheduler.guide();
  assert.equal(guide.length,200);assert.equal(guide.filter(r=>r.kind==='video').length,199);assert.equal(guide[41].kind,'guide');unique(guide);
  scheduler.tune(29);assert.deepEqual(scheduler.data.channels,before);assert.equal(scheduler.peek().channel,29);
});
test('short libraries fill all 199 content channels evenly and guide works without media',()=>{
  const {scheduler}=setup(media.slice(0,3));
  const rows=scheduler.guide();
  const playing=rows.filter(r=>r.kind==='video');
  assert.equal(playing.length,199);
  const perFile=new Map();
  for(const row of playing)perFile.set(row.id,(perFile.get(row.id)||0)+1);
  assert.equal(perFile.size,3);
  for(const count of perFile.values())assert.ok(count>=66&&count<=67);
  assert.equal(scheduler.tune(42).kind,'guide');
  scheduler.setPool([]);
  assert.equal(scheduler.tune(200).kind,'empty');
  assert.equal(scheduler.tune(42).kind,'guide');
});

test('a 54-file library fills all 199 content channels evenly without leaving gaps',()=>{
  const {scheduler}=setup(media.slice(0,54));
  const playing=scheduler.guide().filter(r=>r.kind==='video');
  assert.equal(playing.length,199);
  const perFile=new Map();
  for(const row of playing)perFile.set(row.id,(perFile.get(row.id)||0)+1);
  assert.equal(perFile.size,54);
  for(const count of perFile.values())assert.ok(count>=3&&count<=4);
});
test('the 80/20 channel mix survives long movies, future transitions and saved reloads',()=>{
  const items=Array.from({length:600},(_,i)=>({
    id:'tv-'+i,path:`/TV/Show ${i%30}/Show ${i%30}.S01E${i+1}.mkv`,
    duration:(22+i%29)*60,metadata:{show:'Show '+(i%30),season:1,episode:i+1},
  }));
  for(let i=0;i<100;i++)items.push({id:'movie-'+i,path:`/Movies/Film ${i}.mkv`,duration:(120+i%30)*60});
  const {scheduler,advance}=setup(items);
  const channelTypes=structuredClone(scheduler.data.channelTypes);
  assert.deepEqual(typeCounts(scheduler),{tv:159,movie:40});
  assert.equal(channelTypes[42],undefined);
  assert.ok(Object.entries(channelTypes).some(([number,type])=>+number<40&&type==='movie'));
  assert.ok(Object.entries(channelTypes).some(([number,type])=>+number>160&&type==='tv'));
  for(let step=0;step<30;step++){
    advance(17*60);
    const rows=scheduler.guide();unique(rows);
    assert.deepEqual(typeCounts(scheduler,rows),{tv:159,movie:40},`After ${(step+1)*17} minutes`);
  }
  const restored=new Scheduler(structuredClone(scheduler.data),scheduler.now);
  assert.equal(restored.setPool(items),false);
  assert.deepEqual(restored.data.channelTypes,channelTypes);
  assert.deepEqual(restored.guide(),scheduler.guide());
  assert.deepEqual(typeCounts(restored),{tv:159,movie:40});
});

test('limited or single-type libraries fill available channels without duplicating files',()=>{
  const movies=Array.from({length:250},(_,i)=>({id:'movie-'+i,path:`/Movies/Film ${i}.mkv`,duration:7200,codec:'h264'}));
  const television=Array.from({length:250},(_,i)=>({id:'tv-'+i,path:`/TV/A Show/A Show.S01E${i+1}.mkv`,duration:1800,codec:'h264'}));
  for(const [items,expected]of [
    [movies,{tv:0,movie:199}],
    [television,{tv:199,movie:0}],
    [[...television.slice(0,2),...movies],{tv:2,movie:197}],
    [[...television,...movies.slice(0,2)],{tv:197,movie:2}],
  ]){
    const {scheduler,advance}=setup(items);
    unique(scheduler.guide());assert.deepEqual(typeCounts(scheduler),expected);
    advance(3*60*60);unique(scheduler.guide());
    assert.equal(scheduler.guide().filter(row=>row.kind==='video').length,199);
  }
});

test('unwatched clocks and committed future programs keep advancing without overlaps',()=>{
  const {scheduler,advance}=setup(media.slice(0,205));const initial=scheduler.peek(1);const delta=Math.min(3,(initial.duration-initial.position)/2);scheduler.tune(29);advance(delta);
  assert.equal(scheduler.peek(1).id,initial.id);assert.ok(Math.abs(scheduler.peek(1).position-initial.position-delta)<1e-5);
  for(let i=0;i<120;i++){advance(17);unique(scheduler.guide());}
  const byId=new Map();for(const slots of Object.values(scheduler.data.channels))for(const slot of slots){if(!byId.has(slot.id))byId.set(slot.id,[]);byId.get(slot.id).push(slot);}
  for(const slots of byId.values()){slots.sort((a,b)=>a.startsAt-b.startsAt);for(let i=1;i<slots.length;i++)assert.ok(slots[i].startsAt>=slots[i-1].endsAt-.00001);}
});
test('same file aliases and duplicate episode/movie copies are deduplicated while filling all 199 channels',()=>{
  const {scheduler}=setup([
    {id:'a',path:'/same.mkv',duration:100,codec:'h264'}, {id:'b',path:'/same.mkv',duration:100,codec:'h264'},
    {id:'c',path:'/other.mkv',duration:100,codec:'h264',metadata:{show:'Test',season:2,episode:4}},
    {id:'d',path:'/copy.mkv',duration:100,codec:'h264',metadata:{show:'Test',season:2,episode:4}},
    {id:'e',path:'/film.mkv',duration:100,codec:'h264',metadata:{title:'Film',year:1984}},
    {id:'f',path:'/film-copy.mkv',duration:100,codec:'h264',metadata:{title:'Film',year:1984}}
  ]);
  assert.equal(scheduler.data.pool.length,3);
  const playing=scheduler.guide().filter(r=>r.kind==='video');
  assert.equal(playing.length,199);
  assert.equal(new Set(playing.map(r=>r.id)).size,3);
});
test('show weighting penalizes already represented series instead of weighting by episode count',()=>{
  assert.equal(showWeight(0),1);assert.equal(showWeight(1),1/8);assert.equal(showWeight(2),1/27);
  const {scheduler}=setup(media.slice(0,20));const active=new Map([[1,scheduler.data.pool[0]]]);
  scheduler.data.seed='weight-test';scheduler.data.serial=0;
  let represented=0;for(let i=0;i<2000;i++)if(scheduler.choose(active).seriesKey===scheduler.data.pool[0].seriesKey)represented++;
  assert.ok(represented<100,`Already-playing show chosen ${represented}/2000 times`);
});

test('a large untagged series cannot gain hundreds of independent chances in the channel lottery',()=>{
  const empty={show:'',title:'',season:null,episode:null,source:'none'};
  const items=Array.from({length:500},(_,i)=>({
    id:'dbz-'+i,path:`/media/tv/Dragon Ball Z/Season 01/Dragon Ball Z - S01 E${String(i+1).padStart(3,'0')} - Episode.mkv`,
    duration:24*60,metadata:empty,
  }));
  for(let show=0;show<30;show++)for(let episode=1;episode<=20;episode++)items.push({
    id:`show-${show}-${episode}`,path:`/media/tv/Show ${show}/Season 1/Show ${show}.S01E${episode}.mkv`,
    duration:45*60,metadata:{show:'Show '+show,season:1,episode},
  });
  for(let movie=0;movie<100;movie++)items.push({id:'movie-'+movie,path:`/Movies/Movie ${movie}.mkv`,duration:7200,codec:'h264',metadata:{title:'Movie '+movie}});
  const scheduler=new Scheduler({},()=>10000000);let random=4097;
  scheduler.rng=()=>{random=(Math.imul(random,1664525)+1013904223)>>>0;return random/2**32;};
  scheduler.setPool(items);
  assert.equal(new Set(scheduler.data.pool.filter(item=>item.id.startsWith('dbz-')).map(item=>item.seriesKey)).size,1);
  const rows=scheduler.guide();unique(rows);
  assert.deepEqual(typeCounts(scheduler,rows),{tv:159,movie:40});
  const dbz=rows.filter(row=>row.kind==='video'&&row.id.startsWith('dbz-')).length;
  assert.ok(dbz<=9,`Overrepresented series occupied ${dbz} of 159 TV channels across 31 shows`);
});

test('cached filename episode aliases are deduplicated and a selection-policy update rebuilds the lineup once',()=>{
  const empty={show:'',season:null,episode:null,title:''};
  const items=[
    {id:'one',path:'/TV/Dragon Ball Z/Season 1/Dragon Ball Z - S01 E001 - Pilot.mkv',duration:1400,codec:'h264',metadata:empty},
    {id:'copy',path:'/Copies/Dragon.Ball.Z.S01E001.mkv',duration:1400,codec:'h264',metadata:empty},
  ];
  const {scheduler}=setup(items);assert.equal(scheduler.data.pool.length,1);
  const saved=structuredClone(scheduler.data);delete saved.selectionVersion;
  const restored=new Scheduler(saved,scheduler.now);
  assert.equal(restored.setPool(items),true);
  assert.notEqual(restored.data.seed,saved.seed);
  assert.equal(restored.setPool(items),false);
});
test('wrap, fresh power-session lineup, saved reload and identical rescan preserve intended clocks',()=>{
  const {scheduler,advance}=setup();const seed=scheduler.data.seed;assert.equal(scheduler.setPool([...media].reverse()),false);
  assert.equal(scheduler.tune(0).channel,200);assert.equal(scheduler.tune(201).channel,1);
  const saved=structuredClone(scheduler.data);advance(300);const restored=new Scheduler(saved,scheduler.now);
  assert.deepEqual(restored.peek(1),scheduler.peek(1));scheduler.reset();assert.notEqual(scheduler.data.seed,seed);assert.equal(scheduler.data.selected,1);
});
test('single-file boundaries loop from zero across all content channels',()=>{
  const {scheduler,at}=setup([{id:'only',duration:10,codec:'h264'}]);const first=scheduler.peek(1);at(first.endsAt);
  assert.ok(scheduler.peek(1).position<1e-6);
  assert.equal(scheduler.guide().filter(r=>r.kind==='video').length,199);
  at(first.endsAt+103000);assert.ok(Math.abs(scheduler.peek(1).position-3)<1e-5);
});
test('catching up after long standby preserves seed, channel selection, and guide clock',()=>{
  const {scheduler,advance}=setup();
  scheduler.tune(37);
  const seed=scheduler.data.seed,types=structuredClone(scheduler.data.channelTypes),clock=scheduler.guideScroll();
  advance(12*3600);
  const row=scheduler.peek();
  assert.equal(row.channel,37);
  assert.equal(row.kind,'video');
  assert.equal(scheduler.data.seed,seed);
  assert.deepEqual(scheduler.data.channelTypes,types);
  assert.deepEqual(scheduler.guideScroll(),clock);
  unique(scheduler.guide());
});
