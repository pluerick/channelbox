import {randomUUID} from 'node:crypto';

// The display worker and this coordinator run on the same Pi. Media paths are
// returned only to the authenticated loopback worker, never to phone browsers.
export class DevicePlayer {
  constructor(){
    this.backend='local-pi';this.settings={fullscreen:true};this.error='';this.current=null;
    this.session=randomUUID();this.sequence=0;this.revision=randomUUID();this.pending=false;
    this.feedback={channel:1,title:'Ready',power:false,kind:'empty'};this.lastSeen=0;this.onChange=null;
    this.systemActionPending=null;this.cpuTempC=null;this.wifiSignalDbm=null;
  }
  get connected(){return this.ready&&Date.now()-this.lastSeen<15000;}
  state(){return {backend:this.backend,connected:Boolean(this.connected),receiverVersion:this.receiverVersion,
    error:this.error,fullscreen:true,output:'Direct H.264 playback',decoder:this.decoder||'Not reported',
    cpuTempC:this.cpuTempC,wifiSignalDbm:this.wifiSignalDbm};}
  preview(feedback){this.feedback={...feedback};this.sequence++;this.onChange?.();}
  beginTune(feedback){this.reset();this.pending=Boolean(feedback.power);this.error='';this.preview(feedback);}
  reset(){this.current=null;this.revision=randomUUID();this.sequence++;this.onChange?.();}
  async play(input,offset,livePosition){this.error='';this.pending=false;this.current={id:randomUUID(),input,offset,livePosition};this.revision=randomUUID();this.sequence++;this.onChange?.();}
  async playGuide(){this.prepareGuide();const music=this.guideMusicInfo?.()||(this.guideMusicPath?.()?{path:this.guideMusicPath(),startedAt:0,duration:0,volume:this.guideMusicVolume?.()??100}:null);await this.play({kind:'guide',snapshot:this.guidePath,music},0);}
  setGuideMusicVolume(volume){
    const clamped=Number.isFinite(volume)?Math.max(0,Math.min(100,Math.round(volume))):100;
    if(this.current?.input?.kind==='guide'){
      this.current.input.music={...(this.current.input.music||{}),volume:clamped};
      this.sequence++;this.onChange?.();
    }
  }
  setSubtitles(enabled){
    this._subtitles=Boolean(enabled);
    this.sequence++;this.onChange?.();
  }
  setSystemAction(action){
    this.systemActionPending=action==='poweroff'||action==='reboot'?action:null;
    this.sequence++;this.onChange?.();
  }
  async empty(){this.reset();this.pending=false;this.preview({...this.feedback,kind:'empty'});}
  async standby(){this.reset();this.pending=false;this.feedback={...this.feedback,power:false};this.onChange?.();}
  async overlay(){}
  async fullscreen(){}
  instruction(){
    const position=this.current?.livePosition?.();
    return {session:this.session,sequence:this.sequence,revision:this.revision,
      mode:this.current?(typeof this.current.input==='object'?'guide':'play'):this.pending?'loading':this.feedback.power?'empty':'standby',
      playId:this.current?.id||null,mediaPath:typeof this.current?.input==='string'?this.current.input:null,
      position:Number.isFinite(position)?position:this.current?.offset||0,
      guidePath:this.current?.input?.snapshot||null,guideMusicPath:typeof this.current?.input?.music?.path==='string'?this.current.input.music.path:null,
      guideMusicStartedAt:Number.isFinite(this.current?.input?.music?.startedAt)?this.current.input.music.startedAt:0,
      guideMusicDuration:Number.isFinite(this.current?.input?.music?.duration)?this.current.input.music.duration:0,
      guideMusicVolume:Number.isFinite(this.current?.input?.music?.volume)?this.current.input.music.volume:(Number.isFinite(this.guideMusicVolume?.())?this.guideMusicVolume():100),
      subtitles:typeof this._subtitles==='boolean'?this._subtitles:Boolean(this.subtitlesEnabled?.()),
      systemAction:this.systemActionPending,
      feedback:this.feedback};
  }
  report(data){
    this.lastSeen=Date.now();this.ready=data.connected===true;
    this.receiverVersion=data.version;
    const prevError=this.error;
    if(data.playId===(this.current?.id||null))this.error=typeof data.error==='string'?data.error.slice(0,1000):'';
    if(typeof data.decoder==='string')this.decoder=data.decoder.slice(0,120);
    if(data.cpuTempC===null||Number.isFinite(data.cpuTempC))this.cpuTempC=data.cpuTempC;
    if(data.wifiSignalDbm===null||Number.isFinite(data.wifiSignalDbm))this.wifiSignalDbm=data.wifiSignalDbm;
    if(this.error!==prevError)this.onChange?.();
  }
  close(){this.reset();}
}
