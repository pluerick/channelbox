import fs from 'node:fs/promises';
import path from 'node:path';

// Serialize/coalesce writes; SD-card flushes never block the HTTP control loop.
export class StateWriter {
  constructor(file,{delay=1000,onError=()=>{}}={}){Object.assign(this,{file,delay,onError});this.latest=null;this.running=null;this.timer=null;}
  request(value){this.latest=value;this.schedule();}
  schedule(){if(!this.timer&&!this.running){this.timer=setTimeout(()=>{this.timer=null;void this.flush(false).catch(error=>this.onError(error));},this.delay);this.timer.unref?.();}}
  async flush(drain=true){
    clearTimeout(this.timer);this.timer=null;
    if(this.running){await this.running;if(drain&&this.latest)return this.flush();return;}
    if(!this.latest)return;
    const value=this.latest;this.latest=null;
    const job=this.write(value);this.running=job;
    try{await job;}catch(error){this.latest??=value;throw error;}
    finally{this.running=null;if(this.latest)this.schedule();}
    if(drain&&this.latest)return this.flush();
  }
  async write(value){
    const text=JSON.stringify(value),temporary=this.file+'.tmp';
    await fs.mkdir(path.dirname(this.file),{recursive:true});
    const handle=await fs.open(temporary,'w',0o600);
    try{await handle.writeFile(text);await handle.sync();}finally{await handle.close();}
    try{await fs.copyFile(this.file,this.file+'.bak');}catch(error){if(error.code!=='ENOENT')throw error;}
    await fs.rename(temporary,this.file);
  }
}
