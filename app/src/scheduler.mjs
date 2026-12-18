import { createHash, randomBytes } from 'node:crypto';
import { mediaMetadata } from './metadata.mjs';
export const GUIDE_CHANNEL=42, CHANNEL_COUNT=200;
export const HALF_HOUR = 30 * 60 * 1000;
const GUIDE_SCROLL_SPEED = 22;
const SELECTION_VERSION = 3;
const TV_SHARE = .8;
const LOOKAHEAD=2*60*60*1000, MAX_PROGRAMS=30000, MAX_SLOTS_PER_CHANNEL=12;
export function showWeight(count) { return 1/(1+count)**3; }
export class Scheduler {
  constructor(saved={},now=()=>Date.now()) {
    this.now=now;
    this.data=saved.version===2 ? structuredClone(saved) : {version:2,pool:[],channels:{},selected:1};
    this.lastEnsure=null;
    if (this.data.seed) this.guideScroll();
  }
  setPool(media) {
    const seen=new Set(),retained=new Set([
      ...this.data.pool.map(item=>item.id),
      ...Object.values(this.data.channels).flat().map(slot=>slot.id)
    ]);
    const pool=media.filter(m=>Number.isFinite(m.duration)&&m.duration>.1).map(m=>({id:m.id,duration:m.duration,...mediaMetadata(m)}))
      // A newly discovered duplicate must not displace the indexed copy that
      // already has committed programs.
      .sort((a,b)=>Number(retained.has(b.id))-Number(retained.has(a.id))||a.id.localeCompare(b.id))
      .filter(m=>{const content=m.contentKey||m.fileKey;if(seen.has(m.fileKey)||seen.has(content))return false;seen.add(m.fileKey);seen.add(content);return true;})
      .sort((a,b)=>a.id.localeCompare(b.id));
    if(this.data.selectionVersion===SELECTION_VERSION&&JSON.stringify(pool)===JSON.stringify(this.data.pool))return false;
    const initialize=!this.data.seed||this.data.selectionVersion!==SELECTION_VERSION;
    this.data.pool=pool;
    if(initialize)this.reset();
    else this.reconcile(this.now());
    return true;
  }
  reconcile(timestamp) {
    const available=new Set(this.data.pool.map(item=>item.id)),gaps=new Map();
    for(let channel=1;channel<=CHANNEL_COUNT;channel++){
      if(channel===GUIDE_CHANNEL)continue;
      const slots=this.data.channels[channel]??=[];
      const invalid=slots.findIndex(slot=>slot.endsAt>timestamp&&!available.has(slot.id));
      if(invalid>=0){
        // Leave the current show and earlier commitments alone when only a
        // later file disappeared. Repair this channel from that point onward.
        gaps.set(channel,Math.max(timestamp,slots[invalid].startsAt));
        slots.splice(invalid);
      }else if(!slots.length||slots.at(-1).endsAt<=timestamp){
        gaps.set(channel,timestamp);
      }
    }
    if(this.data.pool.length){
      const byId=new Map(this.data.pool.map(item=>[item.id,item])),seenActive=new Set();
      const selectedSlot=(this.data.channels[this.data.selected]||[]).find(slot=>slot.startsAt<=timestamp&&slot.endsAt>timestamp);
      if(selectedSlot&&byId.has(selectedSlot.id))seenActive.add(byId.get(selectedSlot.id).fileKey);
      for(let channel=1;channel<=CHANNEL_COUNT;channel++){
        if(channel===GUIDE_CHANNEL||channel===this.data.selected||gaps.has(channel))continue;
        const slots=this.data.channels[channel]||[];
        const currentIndex=slots.findIndex(slot=>slot.startsAt<=timestamp&&slot.endsAt>timestamp);
        const media=currentIndex>=0?byId.get(slots[currentIndex].id):null;
        if(media&&seenActive.has(media.fileKey)&&seenActive.size<this.data.pool.length){
          slots.splice(currentIndex);
          gaps.set(channel,timestamp);
        }else if(media){
          seenActive.add(media.fileKey);
        }
      }
    }
    // Committed durations stay fixed when a probe or title is corrected.
    // New durations and new files are used for later program assignments.
    this.lastEnsure=null;
    this.ensure(timestamp,gaps);
  }
  rng() {return createHash('sha256').update(`${this.data.seed}/${this.data.serial++}`).digest().readUInt32LE(0)/4294967296;}
  guideScroll() {
    const clock = this.data.guideScroll;
    if (!clock || !Number.isFinite(clock.startedAt) || !Number.isFinite(clock.offsetRows) ||
        clock.offsetRows < 0 || clock.offsetRows >= CHANNEL_COUNT ||
        !Number.isFinite(clock.pixelsPerSecond) || clock.pixelsPerSecond <= 0) {
      // A separate seed keeps guide initialization from changing video choices.
      // Deriving old lineups' offsets from their seed makes migration repeatable.
      const random = createHash('sha256').update(`${this.data.seed}/guide-scroll`).digest().readUInt32LE(0) / 2 ** 32;
      this.data.guideScroll = {
        startedAt: Number.isFinite(this.data.generatedAt) ? this.data.generatedAt : this.now(),
        offsetRows: random * CHANNEL_COUNT,
        pixelsPerSecond: GUIDE_SCROLL_SPEED,
      };
    }
    return { ...this.data.guideScroll };
  }
  choose(active,previous,mediaType,available=()=>true) {
    if(!this.data.pool.length)return null;
    const used=new Set([...active.values()].map(m=>m.fileKey)),counts=new Map(),groups=new Map();
    for(const m of active.values())counts.set(m.seriesKey,(counts.get(m.seriesKey)||0)+1);
    let candidates=this.data.pool.filter(m=>!used.has(m.fileKey)&&available(m));
    if(!candidates.length&&this.data.pool.length<CHANNEL_COUNT-1){
      candidates=this.data.pool.filter(m=>!used.has(m.fileKey));
      if(!candidates.length){
        const fileCounts=new Map();
        for(const m of active.values())fileCounts.set(m.fileKey,(fileCounts.get(m.fileKey)||0)+1);
        const minCount=Math.min(...this.data.pool.map(m=>fileCounts.get(m.fileKey)||0));
        candidates=this.data.pool.filter(m=>(fileCounts.get(m.fileKey)||0)===minCount);
      }
    }
    const preferred=candidates.filter(item=>item.mediaType===mediaType);
    if(preferred.length)candidates=preferred;
    if(candidates.some(m=>m.id!==previous))candidates=candidates.filter(m=>m.id!==previous);
    for(const m of candidates){if(!groups.has(m.seriesKey))groups.set(m.seriesKey,[]);groups.get(m.seriesKey).push(m);}
    const weighted=[...groups].map(([key,items])=>({items,weight:showWeight(counts.get(key)||0)}));
    let roll=this.rng()*weighted.reduce((sum,g)=>sum+g.weight,0);
    for(const group of weighted){roll-=group.weight;if(roll<0)return group.items[Math.floor(this.rng()*group.items.length)];}
    return weighted.at(-1)?.items[0]||null;
  }
  slot(channel,m,start) {return {channel,id:m.id,duration:m.duration,startsAt:start,endsAt:start+m.duration*1000,key:`${this.data.seed}/${channel}/${this.data.serial++}`};}
  initialStart(duration, timestamp) {
    const earliest = timestamp - Math.max(0, duration - .05) * 1000;
    const first = Math.ceil(earliest / HALF_HOUR) * HALF_HOUR;
    const last = Math.floor(timestamp / HALF_HOUR) * HALF_HOUR;
    if (first <= last) {
      const count = Math.floor((last - first) / HALF_HOUR) + 1;
      return first + Math.floor(this.rng() * count) * HALF_HOUR;
    }
    // A short video may not contain a previous half-hour boundary. Align its
    // first transition instead when the next boundary fits within its runtime.
    const next = Math.ceil(timestamp / HALF_HOUR) * HALF_HOUR;
    if (next > timestamp && next - timestamp < duration * 1000) return next - duration * 1000;
    return timestamp - this.rng() * Math.max(0, duration - .05) * 1000;
  }
  reset(timestamp=this.now()) {
    Object.assign(this.data,{version:2,selectionVersion:SELECTION_VERSION,channels:{},channelTypes:{},selected:1,seed:randomBytes(12).toString('hex'),serial:0,generatedAt:timestamp,guideScroll:null});
    this.guideScroll();
    // Reserve a mix of channel types, then shuffle their positions. Keeping a
    // channel's type through later programs prevents longer movies from
    // gradually taking over an initially TV-heavy lineup.
    const contentChannels=CHANNEL_COUNT-1;
    const tvChannels=Math.round(contentChannels*TV_SHARE);
    const types=Array.from({length:contentChannels},(_,index)=>index<tvChannels?'tv':'movie');
    for(let index=types.length-1;index>0;index--){
      const other=Math.floor(this.rng()*(index+1));
      [types[index],types[other]]=[types[other],types[index]];
    }
    let typeIndex=0;
    const active=new Map();
    for(let ch=1;ch<=CHANNEL_COUNT;ch++){
      if(ch===GUIDE_CHANNEL)continue;
      const mediaType=types[typeIndex++];
      this.data.channelTypes[ch]=mediaType;
      const m=this.choose(active,undefined,mediaType);
      this.data.channels[ch]=m?[this.slot(ch,m,this.initialStart(m.duration,timestamp))]:[];
      if(m)active.set(ch,m);
    }
    this.lastEnsure=null;this.ensure(timestamp);
  }
  catchUp(timestamp=this.now()) {
    if(!this.data.seed){this.reset(timestamp);return;}
    this.data.channels={};
    this.data.channelTypes??={};
    const active=new Map();
    for(let ch=1;ch<=CHANNEL_COUNT;ch++){
      if(ch===GUIDE_CHANNEL)continue;
      const mediaType=this.data.channelTypes[ch];
      const m=this.choose(active,undefined,mediaType);
      this.data.channels[ch]=m?[this.slot(ch,m,this.initialStart(m.duration,timestamp))]:[];
      if(m)active.set(ch,m);
    }
    this.lastEnsure=null;this.ensure(timestamp);
  }
  ensure(timestamp=this.now(),gaps=new Map()) {
    if(!this.data.seed){this.reset(timestamp);return;}
    if(!gaps.size&&this.lastEnsure!==null&&timestamp>=this.lastEnsure&&timestamp<this.nextEnsure)return;
    if(this.lastEnsure===timestamp&&!gaps.size)return;this.lastEnsure=timestamp;
    const historyStart = Math.floor(timestamp / HALF_HOUR) * HALF_HOUR;
    const byId=new Map(this.data.pool.map(m=>[m.id,m])),tails=new Map(),bookings=new Map();let count=0;
    const reserve=(media,slot)=>{
      if(!bookings.has(media.fileKey))bookings.set(media.fileKey,[]);
      bookings.get(media.fileKey).push(slot);
    };
    const fillTail=(ch,old,nextTime)=>{
      if((this.data.channels[ch]?.length||0)>=MAX_SLOTS_PER_CHANNEL&&old.endsAt>timestamp+30000){tails.delete(ch);return;}
      const active=new Map();
      for(const[number,slots]of Object.entries(this.data.channels)){
        const playing=slots.find(slot=>slot.startsAt<=nextTime&&slot.endsAt>nextTime);
        if(playing&&byId.has(playing.id))active.set(+number,byId.get(playing.id));
      }
      // A repair can start before another channel's already committed next
      // show. Check the whole new interval, not just what is playing now.
      const available=media=>!(bookings.get(media.fileKey)||[]).some(slot=>
        slot.startsAt<nextTime+media.duration*1000&&slot.endsAt>nextTime);
      const m=this.choose(active,old.id,this.data.channelTypes?.[ch],available);if(!m){tails.delete(ch);return;}
      const slot=this.slot(ch,m,nextTime);this.data.channels[ch].push(slot);tails.set(ch,slot);reserve(m,slot);count++;
    };
    for(const [number,slots]of Object.entries(this.data.channels)){
      while(slots.length>1&&slots[0].endsAt<=historyStart)slots.shift();
      const tail=slots.at(-1);count+=slots.length;
      if(tail&&byId.has(tail.id))tails.set(+number,tail);
      for(const slot of slots)if(byId.has(slot.id))reserve(byId.get(slot.id),slot);
    }
    for(const[channel,start]of gaps)tails.set(channel,{id:this.data.channels[channel].at(-1)?.id,endsAt:start});
    if(tails.size&&Math.max(...[...tails.values()].map(s=>s.endsAt))<timestamp-6*3600000){this.catchUp(timestamp);return;}
    // Repair any channel missing a current program before seeding previously empty channels.
    while(tails.size&&count<MAX_PROGRAMS){
      const nextTime=Math.min(...[...tails.values()].map(s=>s.endsAt));if(nextTime>timestamp)break;
      const ending=[...tails].filter(([,s])=>s.endsAt<=nextTime)
        .sort(([a],[b])=>Number(b===this.data.selected)-Number(a===this.data.selected));
      for(const[ch,old]of ending)fillTail(ch,old,nextTime);
    }
    if(this.data.pool.length){
      const activeNow=new Map();
      for(let ch=1;ch<=CHANNEL_COUNT;ch++){
        if(ch===GUIDE_CHANNEL)continue;
        const playing=(this.data.channels[ch]||[]).find(slot=>slot.startsAt<=timestamp&&slot.endsAt>timestamp);
        if(playing&&byId.has(playing.id))activeNow.set(ch,byId.get(playing.id));
      }
      this.data.channelTypes??={};
      for(let ch=1;ch<=CHANNEL_COUNT;ch++){
        if(ch===GUIDE_CHANNEL||activeNow.has(ch)||tails.has(ch))continue;
        const mediaType=this.data.channelTypes[ch]||(this.data.channelTypes[ch]='tv');
        const m=this.choose(activeNow,undefined,mediaType);if(!m)continue;
        const slot=this.slot(ch,m,this.initialStart(m.duration,timestamp));
        this.data.channels[ch]=[slot];tails.set(ch,slot);reserve(m,slot);activeNow.set(ch,m);count++;
      }
    }
    while(tails.size&&count<MAX_PROGRAMS){
      const nextTime=Math.min(...[...tails.values()].map(s=>s.endsAt));if(nextTime>timestamp+LOOKAHEAD)break;
      const ending=[...tails].filter(([,s])=>s.endsAt<=nextTime)
        .sort(([a],[b])=>Number(b===this.data.selected)-Number(a===this.data.selected));
      for(const[ch,old]of ending)fillTail(ch,old,nextTime);
    }
    for(const slots of Object.values(this.data.channels))while(slots.length>1&&slots[0].endsAt<=historyStart)slots.shift();
    const deadline=tails.size?Math.min(...[...tails.values()].map(slot=>slot.endsAt-LOOKAHEAD)):timestamp+1000;
    this.nextEnsure=Math.min(historyStart+HALF_HOUR,Math.max(timestamp+1000,deadline));
  }
  tune(number) {
    if(!Number.isInteger(number))throw new Error('Channel must be an integer.');
    number=((number-1)%CHANNEL_COUNT+CHANNEL_COUNT)%CHANNEL_COUNT+1;this.ensure();
    if(this.data.selected!==number)this.data.previous=this.data.selected;
    this.data.selected=number;return this.peek(number);
  }
  peek(number=this.data.selected,timestamp=this.now()) {
    this.ensure(timestamp);
    if(+number===GUIDE_CHANNEL)return {channel:GUIDE_CHANNEL,kind:'guide',title:'TV GUIDE',key:`${this.data.seed}/guide`,duration:0,position:0};
    const slots=this.data.channels[number]||[],slot=slots.find(s=>s.startsAt<=timestamp&&s.endsAt>timestamp);
    if(!slot)return {channel:+number,kind:'empty',title:'NO PROGRAM',empty:true,key:`${this.data.seed}/${number}/empty`,duration:0,position:0};
    const next=slots.find(s=>s.startsAt>=slot.endsAt-.001&&s.key!==slot.key);
    return {...slot,kind:'video',position:Math.max(0,(timestamp-slot.startsAt)/1000),next:next?{...next}:null};
  }
  guide(){const now=this.now();this.ensure(now);return Array.from({length:CHANNEL_COUNT},(_,i)=>this.peek(i+1,now));}
}
