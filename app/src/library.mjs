import fs from 'node:fs/promises';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { probe } from './tools.mjs';
import { safeRelative } from './network-source.mjs';
import { metadataFromTags } from './metadata.mjs';

const extensions = new Set(['.mp4', '.mkv', '.avi', '.mov', '.m4v', '.ts', '.m2ts', '.webm', '.mpg', '.mpeg', '.wmv']);
const systemFolders=new Set(['$recycle.bin','system volume information','.trash','.trashes','.recycle']);
export function ignoredMediaPath(value=''){
  let file=String(value).replaceAll('\\','/');try{file=decodeURIComponent(file);}catch{}
  return file.split('/').some(part=>systemFolders.has(part.toLowerCase())||/^\.trash-\d+$/i.test(part));
}
const visibleItem=item=>!ignoredMediaPath(item.path)&&!ignoredMediaPath(item.remotePath);
const idFor = (value, insensitive = process.platform === 'win32') => createHash('sha256').update(insensitive ? value.toLowerCase() : value).digest('hex').slice(0, 24);

export class Library {
  constructor(saved = {}, ffprobe, save = () => {}, network = null, probeMedia = probe, storage = null) {
    this.sources = saved.sources || [];
    this.items = (saved.items || []).filter(item => visibleItem(item)&&item.codec?.toLowerCase() === 'h264');
    this.rejected = [...(saved.rejected || []).filter(visibleItem), ...(saved.items || []).filter(item => visibleItem(item)&&item.codec?.toLowerCase() !== 'h264')
      .map(item => ({id:item.id,sourceId:item.sourceId,path:item.path,size:item.size,mtime:item.mtime,codec:item.codec || 'unknown',approval:item.approval??null,retryAt:0}))];
    this.ffprobe = ffprobe; this.save = save; this.network = network; this.probeMedia = probeMedia;
    this.storage=storage;
    this.stopping=false;
    this.scanAbort=null;
    this.status = { running: false, checked: 0, skipped:0, current: '', errors: [], finished: null };
  }
  data() { return { sources: this.sources, items: this.items, rejected:this.rejected }; }
  findById(id) {
    if (!id) return undefined;
    const len = this.items.length, first = this.items[0], last = this.items[len - 1];
    if (!this._index || this._indexLen !== len || this._indexFirst !== first || this._indexLast !== last) {
      this._index = new Map(this.items.map(item => [item.id, item]));
      this._indexLen = len; this._indexFirst = first; this._indexLast = last;
    }
    return this._index.get(id);
  }
  cancelScan(){this.scanAbort?.abort();}
  stop(){this.stopping=true;this.scanAbort?.abort();}
  approved(item) {
    const source = this.sources.find(s => s.id === item.sourceId);
    return Boolean(item.codec?.toLowerCase() === 'h264' && source && source.enabled !== false && !(source.kind === 'usb' && source.online === false) && (item.approval ?? source.approved) && item.duration > 0);
  }
  pool() { return this.items.filter(m => this.approved(m)); }
  async playbackPath(item) {
    const source = this.sources.find(s => s.id === item.sourceId);
    return source?.type === 'smb' ? this.network.playbackURL(source, item.remotePath) : item.path;
  }
  async reconnect(item) {
    const source = this.sources.find(s => s.id === item.sourceId);
    if (source?.type === 'smb') {
      if (this.status.running && !this.scanPaused?.() && this.network?.healthy && await this.network.healthy(source.id)) return;
      await this.network.disconnect(source.id);
    }
  }
  networkSource(definition, approved = false, id) {
    const sourceId = id || idFor(definition.path);
    if (this.sources.some(s => s.id !== id && (s.path === definition.path || s.id === sourceId))) throw new Error('This source is already added.');
    const previous = id ? this.sources.find(s => s.id === id) : null;
    return { ...previous, ...definition, id: sourceId, approved: Boolean(approved), enabled: previous?.enabled !== false, online: null };
  }
  add(value, approved = false) {
    if (typeof value !== 'string' || !value.trim() || value.includes('\0')) throw new Error('Enter a folder or video path.');
    if (!path.isAbsolute(value.trim())) throw new Error('Use an absolute path, a UNC share on Windows, or a mounted share on Linux.');
    const sourcePath = path.normalize(value.trim());
    const id = idFor(sourcePath);
    if (this.sources.some(s => s.id === id)) throw new Error('This source is already added.');
    const source = { id, type:'local', path: sourcePath, approved: Boolean(approved), enabled: true, online: null };
    this.sources.push(source); this.save(); return source;
  }
  remove(id) {
    this.sources = this.sources.filter(s => s.id !== id);
    this.items = this.items.filter(m => m.sourceId !== id);
    this.rejected = this.rejected.filter(m => m.sourceId !== id);
    this.save();
  }
  cacheRejected(item) {
    const current=this.items.find(entry=>entry.id===item.id);
    const previous=this.rejected.findIndex(entry=>entry.id===item.id);
    const unknown=!(item.metadataVersion===1&&item.codec);
    const retryCount=unknown?(previous>=0?(this.rejected[previous].retryCount||0):0)+1:0;
    const retryDelay=unknown?Math.min(24*3600000,3600000*(2**Math.min(retryCount-1,5))):3600000;
    const entry={id:item.id,sourceId:item.sourceId,path:item.path,size:item.size,mtime:item.mtime,
      codec:unknown?'unknown':item.codec,approval:current?current.approval:item.approval??null,retryCount,retryAt:Date.now()+retryDelay};
    if(previous<0)this.rejected.push(entry);else this.rejected[previous]=entry;
    this.items=this.items.filter(entry=>entry.id!==item.id);this.status.skipped++;
    if(current)this.onChange?.();
  }
  record(item) {
    if(!visibleItem(item))return;
    if(item.codec?.toLowerCase()!=='h264'||item.metadataVersion!==1){this.cacheRejected(item);return;}
    this.rejected=this.rejected.filter(entry=>entry.id!==item.id);
    const index=this.items.findIndex(entry=>entry.id===item.id);
    if(index>=0)item.approval=this.items[index].approval;
    if(index<0)this.items.push(item);else this.items[index]=item;
    this.onChange?.();
  }
  async scan() {
    if (this.status.running||this.stopping) return;
    const abort = new AbortController();
    this.scanAbort = abort;
    const { signal } = abort;
    const aborted = () => this.stopping || signal.aborted;
    this.status = { running: true, checked: 0, skipped:0, current: '', errors: [], finished: null };
    const addError = message => { if (this.status.errors.length < 50) this.status.errors.push(message); };
    const old = new Map(this.items.map(m => [m.id, m]));
    const rejected=new Map(this.rejected.map(item=>[item.id,item]));
    const cachedRejection=(id,size,mtime)=>{
      const item=rejected.get(id);
      if(item&&Number.isFinite(mtime)&&item.size===size&&item.mtime===mtime&&
        (item.codec!=='unknown'||item.retryAt>Date.now())){this.status.skipped++;return true;}
      return false;
    };
    try {
      for (const source of this.sources.slice()) {
        if(aborted())return;
        if (source.enabled === false) continue;
        const seen = new Set(); let complete = true;
        try {
          if (source.type === 'smb') {
            const entries = await this.network.list(source, { signal });
            if(aborted())return;
            source.online = true; delete source.error;
            for (const entry of entries) {
              if(aborted())return;
              if (!safeRelative(entry.Path) || !extensions.has(path.posix.extname(entry.Path).toLowerCase())) continue;
              if(ignoredMediaPath(entry.Path)||ignoredMediaPath(source.path)){this.status.skipped++;continue;}
              const file = `${source.path}/${entry.Path.split('/').map(encodeURIComponent).join('/')}`;
              const id = idFor(`${source.id}/${file}`, source.caseInsensitiveIds ?? process.platform === 'win32'); seen.add(id);
              const mtime = Date.parse(entry.ModTime), size = Number(entry.Size);
              const previous = old.get(id)||rejected.get(id); this.status.checked++; this.status.current = path.posix.basename(entry.Path);
              if(cachedRejection(id,size,mtime))continue;
              if (previous?.metadataVersion === 1 && Number.isFinite(mtime) && previous.mtime === mtime && previous.size === size && previous.duration > 0) { previous.online = true; continue; }
              if((this.beforeProbe&&await this.beforeProbe(signal)===false)||aborted())return;
              const item = { id, path: file, remotePath: entry.Path, sourceId: source.id, title: path.posix.basename(entry.Path, path.posix.extname(entry.Path)),
                approval: previous?.approval ?? null, size, mtime, online: true };
              try { Object.assign(item, metadataFromTags({}, entry.Path), await this.probeMedia(await this.playbackPath(item), this.ffprobe,{background:Boolean(this.beforeProbe),signal})); }
              catch {
                if(aborted())return;
                if(previous)for(const key of ['duration','codec','width','height','metadata'])if(previous[key]!==undefined)item[key]=previous[key];
                item.metadataVersion=0;
                item.error = 'Could not read video metadata from the share. Check the connection and video tools.'; addError(`${file}: ${item.error}`);
              }
              if(aborted())return;
              this.record(item);
              if (this.status.checked % 100 === 0) this.save();
            }
            this.items = this.items.filter(m => m.sourceId !== source.id || seen.has(m.id));
            this.rejected=this.rejected.filter(m=>m.sourceId!==source.id||seen.has(m.id));
            continue;
          }
          if(source.kind==='usb'&&this.storage&&!await this.storage.mounted(source.mountRoot))throw Error('USB drive is disconnected.');
          await fs.access(source.path);
          source.online = true; delete source.error;
          const visit = async file => {
            if(aborted())return;
            if(ignoredMediaPath(file)){this.status.skipped++;return;}
            let stat;
            try { stat = await fs.lstat(file); }
            catch (e) { complete = false; addError(`${file}: ${e.message}`); return; }
            if (stat.isSymbolicLink()) return; // An approved tree never follows links to other trees.
            if (stat.isDirectory()) {
              let children;
              try { children = await fs.readdir(file, { withFileTypes: true }); }
              catch (e) { complete = false; addError(`${file}: ${e.message}`); return; }
              for (const child of children){if(aborted())return;await visit(path.join(file, child.name));}
              return;
            }
            if (!stat.isFile() || !extensions.has(path.extname(file).toLowerCase())) return;
            const id = idFor(`${source.id}/${file}`); seen.add(id);
            this.status.checked++; this.status.current = path.basename(file);
            const previous = old.get(id)||rejected.get(id);
            if(cachedRejection(id,stat.size,stat.mtimeMs))return;
            if (previous?.metadataVersion === 1 && previous.size === stat.size && previous.mtime === stat.mtimeMs && previous.duration > 0) {
              previous.online = true; return;
            }
            if((this.beforeProbe&&await this.beforeProbe(signal)===false)||aborted())return;
            const item = { id, path: file, sourceId: source.id, title: path.basename(file, path.extname(file)),
              approval: previous?.approval ?? null, size: stat.size, mtime: stat.mtimeMs, online: true };
            try { Object.assign(item, metadataFromTags({}, file), await this.probeMedia(file, this.ffprobe,{background:Boolean(this.beforeProbe),signal})); }
            catch (e) {
              if(aborted())return;
              if(previous)for(const key of ['duration','codec','width','height','metadata'])if(previous[key]!==undefined)item[key]=previous[key];
              item.metadataVersion=0;item.error = e.message; addError(`${file}: ${e.message}`);
            }
            if(aborted())return;
            this.record(item);
            if (this.status.checked % 100 === 0) this.save();
          };
          await visit(source.path);
          if(aborted())return;
          if (complete) this.items = this.items.filter(m => m.sourceId !== source.id || seen.has(m.id));
          if (complete) this.rejected=this.rejected.filter(m=>m.sourceId!==source.id||seen.has(m.id));
        } catch (e) {
          if(aborted())return;
          source.online = false; source.error = e.message;
          this.items.filter(m => m.sourceId === source.id).forEach(m => { m.online = false; });
          addError(`${source.path}: ${e.message}`);
        }
      }
    } finally {
      if (this.scanAbort === abort) this.scanAbort = null;
      this.status.running = false; this.status.current = ''; this.status.finished = Date.now(); this.save();
    }
  }
}
