import test from 'node:test';
import assert from 'node:assert/strict';
import { GuideData, currentWeatherRow, forecastRows, rssHeadlines, weatherIcon } from '../src/guide-data.mjs';
import { metadataFromTags, mediaMetadata } from '../src/metadata.mjs';
import { Controller } from '../src/controller.mjs';
import { Scheduler } from '../src/scheduler.mjs';
test('metadata prefers tags and falls back to cleaned filenames, including saved untagged items',()=>{
  const tagged=metadataFromTags({SHOW:'A Show',TITLE:'Pilot',SEASON_NUMBER:'1',EPISODE_SORT:'2'});
  assert.equal(mediaMetadata(tagged).displayTitle,'A Show - S01E02 - Pilot');
  assert.equal(mediaMetadata(metadataFromTags({},'Example.Show.S02E09.1080p.mkv')).displayTitle,'Example Show - S02E09');
  assert.equal(mediaMetadata(metadataFromTags({},'http://localhost/Example%20Show.S00E01.mkv')).displayTitle,'Example Show - S00E01');
  assert.equal(mediaMetadata(metadataFromTags({TITLE:'A Movie'})).displayTitle,'A Movie');
  assert.equal(mediaMetadata({path:'/no-tags-film.mkv',title:'Old cached title'}).displayTitle,'no-tags-film');
  assert.equal(mediaMetadata({path:'/Film.Name_2020.mp4',metadata:{source:'none',title:''}}).displayTitle,'Film Name 2020');
  assert.equal(mediaMetadata({path:'http://user:secret@localhost/Film%20Name.mp4?token=secret'}).displayTitle,'Film Name');
  assert.equal(mediaMetadata({path:'C:\\Media\\Film.Name.mkv',metadata:{title:'Clean Film Title'}}).displayTitle,'Clean Film Title');
  assert.equal(mediaMetadata({remotePath:'Movies/Another_Film.mkv',path:'smb://nas/Media/Movies/Another_Film.mkv'}).displayTitle,'Another Film');
});

test('spaced episode numbers and cached empty tags still group episodes and TV-folder movies together',()=>{
  const empty={show:'',title:'',season:null,episode:null,source:'none'};
  const tagged=metadataFromTags({},'Dragon Ball Z - S01 E001 - The New Threat (720p).mkv');
  assert.equal(tagged.metadata.show,'Dragon Ball Z');assert.equal(tagged.metadata.season,1);assert.equal(tagged.metadata.episode,1);
  const paths=[
    '/media/tv/Dragon Ball Z/Season 01/Dragon Ball Z - S01 E001 - The New Threat.mkv',
    '/media/tv/Dragon Ball Z/Season 01/Dragon_Ball_Z_S01_E002_Reunions.mkv',
    'smb://nas/Media/media/tv/Dragon%20Ball%20Z/Movies/Dragon%20Ball%20Z%20-%20Movie%2001.mkv',
    '/media/movies/Dragon Ball Z - Movie 15a (Theatrical Cut) - Resurrection F.mkv',
  ];
  for(const path of paths)assert.equal(mediaMetadata({path,metadata:empty}).seriesKey,'show:dragon ball z');
  assert.equal(mediaMetadata({path:'/other.mkv',metadata:{show:'DRAGON.BALL.Z'}}).seriesKey,'show:dragon ball z');
  const alternate=metadataFromTags({},'Another_Show.1x02.mkv');
  assert.equal(alternate.metadata.show,'Another Show');assert.equal(alternate.metadata.season,1);assert.equal(alternate.metadata.episode,2);
  assert.match(mediaMetadata({path:'/Movies/Collection/Film.mkv',metadata:empty}).seriesKey,/^file:/);
});
test('TV and movie classification is separate from shared franchise grouping',()=>{
  const empty={show:'',title:'',season:null,episode:null,source:'none'};
  const cases=[
    [{path:'/tagged.mkv',metadata:{show:'A Show',title:'Pilot'}},'tv'],
    [{path:'/TV/Dragon Ball Z/Season 01/Dragon Ball Z - S01 E001 - Pilot.mkv',metadata:empty},'tv'],
    [{path:'/Shows/A Show/Season 2/Untitled.mkv',metadata:empty},'tv'],
    [{path:'smb://nas/Media/TV%20Shows/A%20Show/Pilot.mkv',metadata:empty},'tv'],
    [{path:'/Movies/A Film.mkv',metadata:{title:'A Film',year:1984}},'movie'],
    [{path:'/TV/Dragon Ball Z/Movies/Untitled.mkv',metadata:empty},'movie'],
    [{path:'/TV/Dragon Ball Z/Dragon Ball Z - Movie 01 - Dead Zone.mkv',metadata:empty},'movie'],
    [{path:'/untagged-film.mkv',metadata:empty},'movie'],
  ];
  for(const [item,expected]of cases)assert.equal(mediaMetadata(item).mediaType,expected,item.path);
  assert.equal(mediaMetadata(cases[1][0]).seriesKey,mediaMetadata(cases[6][0]).seriesKey);
});

test('forecast always has three days and retains unknown fields as question-mark-ready nulls',()=>{
  assert.equal(forecastRows().length,3);assert.equal(forecastRows()[0].high,null);assert.equal(forecastRows()[1].condition,'?');
  assert.equal(forecastRows()[1].icon,'unknown');
  assert.deepEqual(forecastRows({time:['2026-12-10'],temperature_2m_max:[73.5],temperature_2m_min:[40],weather_code:[0]})[0],{label:'TODAY',date:'2026-12-10',high:74,low:40,condition:'Clear',icon:'sun'});
  assert.equal(weatherIcon(2),'partly-cloudy');assert.equal(weatherIcon(3),'cloudy');
  assert.equal(weatherIcon(45),'fog');assert.equal(weatherIcon(53),'drizzle');
  assert.equal(weatherIcon(61),'rain');assert.equal(weatherIcon(73),'snow');assert.equal(weatherIcon(95),'storm');
  assert.deepEqual(currentWeatherRow(),{temp:null,condition:'?',icon:'unknown'});
  assert.deepEqual(currentWeatherRow({temperature_2m:68.6,weather_code:2}),{temp:69,condition:'Partly cloudy',icon:'partly-cloudy'});
});
test('weather and RSS sources use fixed HTTPS endpoints, Fahrenheit, and a validated ZIP',async()=>{
  const urls=[];const guide=new GuideData({zipCode:'78641'},{fetcher:async url=>{urls.push(String(url));
    return new Response(String(url).includes('zippopotam')?JSON.stringify({places:[{latitude:'30.58',longitude:'-97.85','place name':'Leander'}]}):String(url).includes('open-meteo')?JSON.stringify({timezone:'America/Chicago',current:{temperature_2m:68.2,weather_code:1},daily:{temperature_2m_max:[70,71,72],temperature_2m_min:[40,41,42],weather_code:[0,3,61]}}):'<rss><channel><title>Feed</title><item><title><![CDATA[One &amp; two]]></title></item></channel></rss>');
  }});await guide.refresh(true);const state=guide.snapshot();assert.equal(state.location,'Leander');assert.equal(state.currentWeather.temp,68);assert.equal(state.currentWeather.icon,'mostly-sunny');assert.equal(state.weather[2].condition,'Rain');assert.deepEqual(state.headlines,['One & two']);assert.ok(urls.some(url=>url.includes('temperature_unit=fahrenheit')&&url.includes('current=')));assert.throws(()=>guide.configure({zipCode:'../../secret'}));guide.close();
});
test('offline providers do not prevent drawing forecast/news placeholders',async()=>{
  const guide=new GuideData({zipCode:'78641'},{fetcher:async()=>{throw Error('Offline');}});await guide.refresh(true);const state=guide.snapshot();assert.equal(state.weather.length,3);assert.ok(state.weather.every(day=>day.high===null&&day.condition==='?'));assert.deepEqual(state.headlines,[]);guide.close();
  assert.deepEqual(rssHeadlines('<rss><title>Not an item</title></rss>'),[]);
});
test('controls advance while a source is still opening and stale work never plays',async()=>{
  const scheduler=new Scheduler();const items=Array.from({length:210},(_,i)=>({id:'m'+i,path:'/m'+i,duration:1800,codec:'h264'}));scheduler.setPool(items);
  let resolve,first=true;const played=[],feedback=[];const library={pool:()=>items,items,approved:()=>true,playbackPath:m=>first?(first=false,new Promise(r=>{resolve=r;})):Promise.resolve(m.path)};
  const player={backend:'local-pi',preview:f=>feedback.push(f),beginTune:f=>feedback.push(f),play:async file=>played.push(file),overlay:async()=>{}};
  const c=new Controller(scheduler,library,player,()=>{});c.action('power');const opening=c.tick();
  for(let i=0;i<28;i++)c.action('up');assert.equal(scheduler.data.selected,29);assert.equal(feedback.at(-1).channel,29);
  await c.tick();assert.equal(played.at(-1),items.find(m=>m.id===scheduler.peek().id).path);
  resolve('/stale');await opening;await new Promise(r=>setImmediate(r));assert.ok(!played.includes('/stale'));
});
test('excluding media during an unfinished open cancels the stale approval generation',async()=>{
  const scheduler=new Scheduler(),items=[{id:'a',path:'/a',duration:1800,codec:'h264'},{id:'b',path:'/b',duration:1800,codec:'h264'}];scheduler.setPool(items);
  let approved=items,finish,first=true;const played=[];
  const library={items,pool:()=>approved,approved:item=>approved.includes(item),playbackPath:item=>first?(first=false,new Promise(resolve=>{finish=resolve;})):Promise.resolve(item.path)};
  const player={backend:'local-pi',beginTune(){},preview(){},play:async file=>played.push(file)};
  const c=new Controller(scheduler,library,player,()=>{});c.action('power');const excluded=scheduler.peek().id,old=c.tick();
  approved=items.filter(item=>item.id!==excluded);c.syncPool();await c.tick();finish('/excluded');await old;
  assert.ok(!played.includes('/excluded'));assert.equal(played.length,0);
  assert.equal(scheduler.peek().kind,'empty'); // The only remaining file is already on another channel.
  c.close();
});
test('exactly three digits tune 029 and 042, invalid channels do not wrap',()=>{
  const scheduler=new Scheduler();const items=[{id:'a',duration:90,codec:'h264'}];scheduler.setPool(items);const c=new Controller(scheduler,{items,pool:()=>items},{beginTune(){},preview(){}},()=>{});
  c.action('power');c.action('digit-0');c.action('digit-2');assert.equal(scheduler.data.selected,1);c.action('digit-9');assert.equal(scheduler.data.selected,29);
  for(const d of '042')c.action('digit-'+d);assert.equal(scheduler.peek().kind,'guide');assert.throws(()=>c.action('tune',201));
});
