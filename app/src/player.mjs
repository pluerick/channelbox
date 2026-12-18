import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import net from 'node:net';
import { spawn } from 'node:child_process';
import { exec, findTool } from './tools.mjs';

export class Player {
  constructor(root, settings = {}) {
    this.root = root; this.settings = settings;
    this.mpv = findTool('mpv', root); this.ffplay = findTool('ffplay', root);
    this.backend = settings.simulate ? 'simulation' : this.mpv ? 'mpv' : this.ffplay ? 'ffplay' : 'missing';
    this.connected = this.backend === 'simulation'; this.error = ''; this.pending = new Map(); this.serial = 0;
    this.onAction = () => {}; this.livePosition = null; this.generation = 0; this.lastLaunch = 0;
    this.connection = 0; this.commandTimeout = 4000; this.lastHealth = 0;
    this.lastPosition = null; this.lastProgress = 0; this.guideVolume = 100; this.subtitles = Boolean(settings.subtitles);
  }
  state() { return { backend: this.backend, connected: this.connected, error: this.error.replace(/http:\/\/[^\s]+/g, '[network stream]'), fullscreen: Boolean(this.settings.fullscreen) }; }
  reset(error = new Error('Player connection closed.')) {
    this.connection++; this.connected = false;
    const socket = this.socket, child = this.process;
    this.socket = null; this.process = null;
    for (const pending of this.pending.values()) { clearTimeout(pending.timer); pending.reject(error); }
    this.pending.clear();
    socket?.destroy(); child?.kill();
    if (this.ipc && process.platform !== 'win32') { try { fs.unlinkSync(this.ipc); } catch {} }
    this.lastHealth = 0; this.lastPosition = null; this.lastProgress = 0;
  }
  async connect() {
    if (this.connected && this.socket && !this.socket.destroyed) return;
    if(this.connecting)return this.connecting;
    const job=this.openConnection();this.connecting=job;
    try{return await job;}finally{if(this.connecting===job)this.connecting=null;}
  }
  async openConnection() {
    this.reset();
    const connection = this.connection;
    const { stdout } = await exec(this.mpv, ['--version'], { timeout: 5000, windowsHide: true });
    if (connection !== this.connection) throw new Error('Player connection cancelled.');
    const version = stdout.match(/mpv\s+(\d+)\.(\d+)/);
    this.modern = !version || Number(version[1]) > 0 || Number(version[2]) >= 38;
    this.ipc = process.platform === 'win32' ? `\\\\.\\pipe\\channelbox-${process.pid}-${connection}` : path.join(os.tmpdir(), `channelbox-${process.pid}-${connection}.sock`);
    if (process.platform !== 'win32') { try { fs.unlinkSync(this.ipc); } catch {} }
    const args = ['--no-config', '--idle=yes', '--force-window=immediate', '--keep-open=no', '--terminal=no',
      '--osc=no', '--input-default-bindings=no', '--input-builtin-bindings=no', '--cache=yes', '--demuxer-max-bytes=64MiB',
      '--hwdec=auto-safe', '--slang=eng,en', `--sid=${this.subtitles ? 'auto' : 'no'}`,
      '--title='+ (this.settings.windowTitle || 'ChannelBox'), '--autofit=960x540', `--input-ipc-server=${this.ipc}`,
      `--input-conf=${path.join(this.root, 'device', 'input.conf')}`, this.settings.fullscreen ? '--fullscreen=yes' : '--fullscreen=no'];
    args.push('--script='+path.join(this.root,'device','channelbox-guide.lua'));
    if (process.env.CHANNELBOX_MPV_HEADLESS === '1') args.push('--vo=null', '--ao=null');
    if (process.env.CHANNELBOX_MPV_VO) args.push(`--vo=${process.env.CHANNELBOX_MPV_VO}`);
    const processHandle = spawn(this.mpv, args, { stdio: 'ignore', windowsHide: true });
    this.process = processHandle;
    processHandle.on('error', e => { if (this.process === processHandle) { this.error = e.message; this.reset(e); } });
    processHandle.on('exit', code => {
      if (this.process === processHandle) { const error = new Error(`mpv exited (${code ?? 'signal'}). Restarting the player.`); this.error = error.message; this.reset(error); }
    });
    let last;
    for (let i = 0; i < 40; i++) {
      if (connection !== this.connection) throw new Error(this.error || 'Player connection cancelled.');
      try {
        const socket = await new Promise((resolve, reject) => {
          const socket = net.createConnection(this.ipc);
          const failed = error => { socket.destroy(); reject(error); };
          socket.once('error', failed); socket.once('connect', () => { socket.removeListener('error', failed); resolve(socket); });
        });
        if (connection !== this.connection) { socket.destroy(); throw new Error('Player connection cancelled.'); }
        this.socket = socket;
        break;
      } catch (e) { last = e; await new Promise(r => setTimeout(r, 100)); }
    }
    if (connection !== this.connection) throw new Error(this.error || 'Player connection cancelled.');
    if (!this.socket || this.socket.destroyed) {
      this.reset();
      if(last?.code==='EPERM')throw new Error('Windows blocked the video player control connection. Run ChannelBox.cmd from your regular Windows desktop.');
      throw new Error(`Could not connect to mpv: ${last?.message}`);
    }
    this.connected = true; this.error = ''; let buffer = '';
    const socket = this.socket;
    socket.setEncoding('utf8');
    socket.on('data', chunk => {
      if (this.socket !== socket) return;
      buffer += chunk;
      for (let newline; (newline = buffer.indexOf('\n')) >= 0;) {
        const line = buffer.slice(0, newline); buffer = buffer.slice(newline + 1);
        try { this.message(JSON.parse(line)); } catch (e) { this.error = e.message; }
      }
    });
    socket.on('error', e => { if (this.socket === socket) { this.error = e.message; this.reset(e); } });
    socket.on('close', () => {
      if (this.socket !== socket) return;
      const error = new Error('mpv disconnected. Restarting the player.'); this.error = error.message; this.reset(error);
    });
  }
  message(message) {
    const pending = this.pending.get(message.request_id);
    if (pending) {
      this.pending.delete(message.request_id); clearTimeout(pending.timer);
      if (message.error && message.error !== 'success') pending.reject(new Error(message.error));
      else pending.resolve(message.data);
    }
    if (message.event === 'client-message' && message.args?.[0] === 'channelbox') this.onAction(message.args[1]);
    if (message.event === 'file-loaded' && this.livePosition) {
      const p = this.livePosition();
      if (p !== null) this.command(['seek', p, 'absolute+exact']).catch(e => { this.error = e.message; });
    }
    if(message.event==='file-loaded'){this.loading=false;if(this.feedback)this.preview(this.feedback);}
    if (message.event === 'end-file' && message.reason === 'error') this.error = `Cannot play this video: ${message.file_error || 'decode or network error'}`;
  }
  command(command) {
    return new Promise((resolve, reject) => {
      if (!this.socket || this.socket.destroyed) return reject(new Error('mpv is disconnected.'));
      const request_id = ++this.serial;
      const timer = setTimeout(() => {
        const error = new Error('mpv command timed out. Restarting the player.');
        this.error = error.message; this.reset(error);
      }, this.commandTimeout);
      this.pending.set(request_id, { resolve, reject, timer });
      const socket = this.socket;
      const failed = error => { if (error && this.socket === socket) { this.error = error.message; this.reset(error); } };
      try { socket.write(JSON.stringify({ command, request_id }) + '\n', failed); }
      catch (error) { failed(error); }
    });
  }
  async check() {
    if(this.nativeGuide)return;
    if (this.backend !== 'mpv' || !this.connected || Date.now() - this.lastLaunch < 10000 || Date.now() - this.lastHealth < 5000) return;
    this.lastHealth = Date.now();
    const idle = await this.command(['get_property', 'idle-active']);
    if (idle) throw new Error('The player stopped before the scheduled video ended. Restarting playback.');
    const position = await this.command(['get_property', 'time-pos']);
    if (!Number.isFinite(position)) return;
    if (this.lastPosition === null || Math.abs(position - this.lastPosition) > 0.05) {
      this.lastPosition = position; this.lastProgress = Date.now();
    } else if (Date.now() - this.lastProgress > 45000) throw new Error('Video playback stalled. Reconnecting to the source.');
  }
  async play(file, offset, livePosition) {
    this.generation++; this.error = ''; this.livePosition = livePosition;
    const requested=this.generation;
    if (this.backend === 'simulation') return;
    if (this.backend === 'missing') throw new Error('No video player found. Install mpv, then restart ChannelBox.');
    if (this.backend === 'mpv') {
      await this.connect();
      if(requested!==this.generation)return;
      if(this.nativeGuide){this.nativeGuide=false;await this.command(['script-message','channelbox-guide','']);}
      this.lastLaunch = Date.now(); this.lastHealth = 0; this.lastPosition = null;
      if(this.guideVolume!==100){await this.command(['set_property','volume',100]).catch(()=>{});this.guideVolume=100;}
      await this.command(this.modern ? ['loadfile', file, 'replace', -1, `start=${offset.toFixed(3)}`]
        : ['loadfile', file, 'replace', `start=${offset.toFixed(3)}`]);
      await this.command(['set_property', 'pause', false]);
      if(this.feedback)this.preview(this.feedback);
      return;
    }
    const generation = this.generation;
    if (this.process) this.process.kill();
    const args = ['-hide_banner', '-loglevel', 'error', '-ss', offset.toFixed(3), '-autoexit', '-window_title',
      'ChannelBox — use the web remote', '-x', '960', '-y', '540'];
    if (this.settings.fullscreen) args.push('-fs');
    args.push(file);
    this.process = spawn(this.ffplay, args, { windowsHide: true, stdio: ['ignore', 'ignore', 'pipe'] });
    this.connected = true;
    this.process.stderr.on('data', data => { if (generation === this.generation) this.error = data.toString().trim().slice(-500); });
    this.process.on('error', e => { if (generation === this.generation) { this.error = e.message; this.connected = false; } });
    this.process.on('exit', code => {
      if (generation === this.generation) { this.connected = false; if (code) this.error ||= `ffplay exited (${code}).`; }
    });
  }
  async standby() {
    this.livePosition = null;
    this.loading=false;
    if (this.backend === 'mpv' && this.connected) await this.command(['stop']);
    if (this.backend === 'ffplay') { this.generation++; this.process?.kill(); this.connected = false; }
  }
  async overlay(text) { if (this.backend === 'mpv' && this.connected) await this.command(['show-text', text, 2400]); }
  beginTune(feedback){
    if(this.nativeGuide&&this.connected){this.nativeGuide=false;void this.command(['script-message','channelbox-guide','']).catch(()=>{});}
    this.generation++;this.loading=feedback.power&&feedback.kind==='video';this.livePosition=null;this.preview(feedback);
    if(this.backend==='mpv'&&this.connected&&this.socket&&!this.socket.destroyed)void this.command(['stop']).catch(()=>{});
    if(this.backend==='mpv'&&feedback.power)void this.connect().then(()=>this.preview(this.feedback)).catch(error=>{this.error=error.message;});
  }
  preview(feedback){
    this.feedback={...feedback};clearTimeout(this.overlayTimer);
    if(this.backend!=='mpv'||!this.connected||!this.socket||this.socket.destroyed)return;
    const safe=text=>String(text||'').replace(/[{}\\\r\n]/g,' ').slice(0,160);
    const number=feedback.digits?feedback.digits.padEnd(3,'_'):String(feedback.channel||1).padStart(3,'0');
    const title=safe(feedback.title||'Loading...');
    const data=feedback.power?`{\\an9\\pos(1240,28)\\fs84\\bord4\\shad2\\c&HAAFFCC&}${number}\n{\\an7\\pos(36,36)\\clip(24,20,1000,150)\\fs30\\bord3\\shad2}${title}`:'';
    void this.command(['osd-overlay',7,'ass-events',data,1280,720,100]).catch(()=>{});
    if(feedback.power){this.overlayTimer=setTimeout(()=>{
      if(this.loading)this.preview(this.feedback);
      else if(this.connected)void this.command(['osd-overlay',7,'none','']).catch(()=>{});
    },5000);this.overlayTimer.unref?.();}
  }
  async playGuide(){
    if(this.backend==='simulation')return;
    if(this.backend!=='mpv')throw Error('TV Guide requires mpv.');
    const requested=++this.generation;this.livePosition=null;
    this.prepareGuide();await this.connect();if(requested!==this.generation)return;
    this.nativeGuide=true;this.loading=false;
    const info=this.guideMusicInfo?.()||(this.guideMusicPath?.()?{path:this.guideMusicPath(),offset:0,volume:this.guideMusicVolume?.()??100}:null);
    const vol=Number.isFinite(info?.volume)?Math.max(0,Math.min(100,Math.round(info.volume))):100;
    if(info?.path){
      this.livePosition=()=>{const pos=this.guideMusicInfo?this.guideMusicInfo()?.offset:info.offset;this.livePosition=null;return Number.isFinite(pos)&&pos>0.25?pos:null;};
      await this.command(this.modern ? ['loadfile',info.path,'replace',-1,'loop-file=inf,vid=no'] : ['loadfile',info.path,'replace','loop-file=inf,vid=no']);
      await this.command(['set_property','pause',false]);
      if(vol!==this.guideVolume){await this.command(['set_property','volume',vol]).catch(()=>{});this.guideVolume=vol;}
    }else{
      await this.command(['stop']);
    }
    await this.command(['script-message','channelbox-guide',this.guidePath]);
  }
  async setGuideMusicVolume(volume){
    const vol=Number.isFinite(volume)?Math.max(0,Math.min(100,Math.round(volume))):100;
    this.guideVolume=vol;
    if(this.nativeGuide&&this.backend==='mpv'&&this.connected){
      await this.command(['set_property','volume',vol]).catch(()=>{});
    }
  }
  async setSubtitles(enabled){
    this.subtitles=Boolean(enabled);
    if(this.backend==='mpv'&&this.connected){
      await this.command(['set_property','sid',this.subtitles?'auto':'no']).catch(()=>{});
    }
  }
  async empty(){this.loading=false;await this.standby();if(this.feedback)this.preview(this.feedback);}
  async fullscreen() {
    this.settings.fullscreen = !this.settings.fullscreen;
    if (this.backend === 'mpv' && this.connected) await this.command(['set_property', 'fullscreen', this.settings.fullscreen]);
  }
  close() {
    clearTimeout(this.overlayTimer);
    this.livePosition = null; this.generation++;
    this.reset();
  }
}
