import {setTimeout as delay} from 'node:timers/promises';

// Leave room for the Zero 2 W's display startup and rapid channel changes.
// Cached files bypass this gate; only new metadata probes wait.
export class ScanPacer {
  constructor({startupMs=15000,quietMs=1500,pauseMs=250,shouldPause=()=>false,now=()=>Date.now(),sleep=delay}={}){
    Object.assign(this,{startupMs,quietMs,pauseMs,shouldPause,now,sleep});
    this.readyAt=0;this.quietUntil=0;this.abort=new AbortController();
  }
  get paused(){return Boolean(this.shouldPause());}
  start(){this.readyAt=this.now()+this.startupMs;}
  interact(){this.quietUntil=this.now()+this.quietMs;}
  async wait(signal=null){
    const activeSignal=signal?AbortSignal.any([this.abort.signal,signal]):this.abort.signal;
    if(activeSignal.aborted)return false;
    try{
      await this.sleep(this.pauseMs,undefined,{signal:activeSignal});
      while(this.shouldPause()||this.now()<Math.max(this.readyAt,this.quietUntil)){
        const ms=this.shouldPause()?500:Math.min(200,Math.max(this.readyAt,this.quietUntil)-this.now());
        await this.sleep(ms,undefined,{signal:activeSignal});
      }
      return !activeSignal.aborted;
    }catch(error){if(error.name==='AbortError')return false;throw error;}
  }
  close(){this.abort.abort();}
}
