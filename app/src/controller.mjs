import { mediaMetadata } from './metadata.mjs';
export const DIGIT_TIMEOUT_MS = 7000;
export class Controller {
  constructor(scheduler,library,player,save,saved={}) {
    Object.assign(this,{scheduler,library,player,save});this.power=Boolean(saved.power);this.lastKey=null;this.retryAt=0;this.busy=false;this.error='';this.revision=0;
    this.digits='';this.digitsAt=0;this.freshPending=false;this.pending=new Set();
  }
  syncPool(){
    const before=this.scheduler.data.seed?this.scheduler.peek():null;
    if(!this.scheduler.setPool(this.library.pool()))return;
    const after=this.scheduler.peek(),feedback=this.feedback();
    if(before?.key!==after.key){
      this.revision++;this.lastKey=null;this.retryAt=0;this.digits='';
      this.player.beginTune?.(feedback);
    }else if(this.player.feedback&&this.player.feedback.title!==feedback.title){
      this.player.preview?.(feedback);
    }
    this.save();
  }
  feedback(){const s=this.scheduler.peek(),m=this.library.findById?this.library.findById(s?.id):this.library.items.find(m=>m.id===s?.id);return {channel:this.scheduler.data.selected,title:s?.kind==='video'?mediaMetadata(m||{}).displayTitle:s?.title||'Loading...',kind:s?.kind||'empty',power:this.power,digits:Date.now()-this.digitsAt<DIGIT_TIMEOUT_MS?this.digits:'',splash:this.power&&this.freshPending?'fresh':''};}
  action(action,number) {
    if(/^digit-[0-9]$/.test(action)){
      if(!this.power)throw Error('Turn the TV on first.');
      if(Date.now()-this.digitsAt>DIGIT_TIMEOUT_MS)this.digits='';this.digitsAt=Date.now();this.digits+=action.slice(-1);
      const ready=this.digits.length>=3||(this.digits.length===2&&Number(this.digits[0])>2);
      if(!ready){this.player.preview?.(this.feedback());return;}
      number=Number(this.digits);this.digits='';action='tune';
    }else this.digits='';
    if(action==='power'){
      this.power=!this.power;this.freshPending=false;
      if(this.power)this.scheduler.ensure();
    }else if(action==='new-lineup'){this.scheduler.reset();this.power=true;this.freshPending=true;}
    else if(action==='last'){
      if(!this.power)throw Error('Turn the TV on first.');
      const prev=this.scheduler.data.previous;
      if(!Number.isInteger(prev)||prev<1||prev>200||prev===this.scheduler.data.selected){this.player.preview?.(this.feedback());return;}
      this.freshPending=false;
      this.scheduler.tune(prev);
    }else if(action==='guide'){
      if(!this.power)throw Error('Turn the TV on first.');
      this.freshPending=false;
      this.scheduler.tune(42);
    }else if(action==='up'||action==='down'||action==='tune'){
      if(!this.power)throw Error('Turn the TV on first.');
      if(action==='tune'&&(!Number.isInteger(number)||number<1||number>200))throw Error('Choose channel 001 through 200.');
      this.freshPending=false;
      this.scheduler.tune(action==='tune'?number:this.scheduler.data.selected+(action==='up'?1:-1));
    }else throw Error('Unknown control.');
    this.revision++;this.lastKey=null;this.retryAt=0;this.error='';this.player.beginTune?.(this.feedback());this.save();
  }
  async tick(){
    if(this.closed)return;
    if(this.digits&&Date.now()-this.digitsAt>=DIGIT_TIMEOUT_MS){this.digits='';this.player.preview?.(this.feedback());}
    const revision=this.revision;if(this.pending.has(revision))return;this.pending.add(revision);this.busy=true;let media,scheduleKey=null;
    const current=()=>!this.closed&&revision===this.revision&&(!scheduleKey||this.scheduler.peek()?.key===scheduleKey);
    try{
      if(!this.power){if(this.lastKey!=='off'){await this.player.standby();if(current())this.lastKey='off';}return;}
      const schedule=this.scheduler.peek();scheduleKey=schedule.key;if(Date.now()<this.retryAt)return;
      media=this.library.findById?this.library.findById(schedule.id):this.library.items.find(m=>m.id===schedule.id);
      if(schedule.key===this.lastKey&&!this.player.error){if(this.player.backend==='local-pi')return;if(this.player.connected){await this.player.check?.();return;}}
      if(schedule.kind==='guide'){
        if(this.player.playGuide)await this.player.playGuide();else await this.player.standby();
      }else if(schedule.kind==='empty'){
        if(this.player.empty)await this.player.empty();else await this.player.standby();
      }else{
        media=this.library.findById?this.library.findById(schedule.id):this.library.items.find(m=>m.id===schedule.id);
        if(!media||!this.library.approved(media))throw Error('This file is no longer approved.');
        if(this.player.error){this.player.reset?.();await this.library.reconnect?.(media);if(!current())return;}
        const file=await this.library.playbackPath(media);if(!current())return;
        await this.player.play(file,schedule.position,()=>{const s=this.scheduler.peek();return this.power&&s?.key===schedule.key?s.position:null;});
      }
      if(!current())return;
      this.lastKey=schedule.key;this.error='';this.retryAt=Date.now()+1000;this.freshPending=false;
      this.player.preview?.(this.feedback());
      if(!this.player.preview)await this.player.overlay(`CH ${String(schedule.channel).padStart(3,'0')}\n${this.feedback().title}`);
    }catch(e){if(current()){this.error=e.message;this.retryAt=Date.now()+3000;this.player.reset?.(e);if(media){try{await this.library.reconnect?.(media);}catch{}}}}
    finally{this.pending.delete(revision);this.busy=this.pending.size>0;if(!current()&&!this.closed)queueMicrotask(()=>void this.tick());}
  }
  close(){this.closed=true;this.revision++;}
}
