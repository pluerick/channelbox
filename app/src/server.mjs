import http from 'node:http';
import dns from 'node:dns';
import net from 'node:net';
import fs from 'node:fs/promises';
import fsSync from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { fileURLToPath } from 'node:url';
import { randomBytes, timingSafeEqual } from 'node:crypto';
import { spawn } from 'node:child_process';
import { readJSON, readLibraryCatalog, writeJSON } from './store.mjs';
import { Scheduler } from './scheduler.mjs';
import { Library, ignoredMediaPath } from './library.mjs';
import { Player } from './player.mjs';
import { Controller } from './controller.mjs';
import { exec, findTool } from './tools.mjs';
import { makeDemo } from '../scripts/make-demo.mjs';
import { CredentialVault } from './secrets.mjs';
import { NetworkShares } from './network.mjs';
import { smbSource, validatePassword } from './network-source.mjs';
import { diagnosticText } from './network.mjs';
import { DevicePlayer } from './device-player.mjs';
import { Storage } from './storage.mjs';
import { Infrared } from './infrared.mjs';
import { GuideData } from './guide-data.mjs';
import { mediaMetadata } from './metadata.mjs';
import { StateWriter } from './state-writer.mjs';
import { ScanPacer } from './scan-pacer.mjs';

export const ROOT = fileURLToPath(new URL('..', import.meta.url));
export const VERSION = readJSON(path.join(ROOT, 'package.json'), {}).version || 'unknown';
// Prefer IPv4 and disable Node 22 Happy Eyeballs 250ms racing so slow/ULA home routers never falsely fail fetch().
dns.setDefaultResultOrder?.('ipv4first');
net.setDefaultAutoSelectFamily?.(false);
const UPDATE_MANIFEST_URL = 'https://raw.githubusercontent.com/pluerick/channelbox/main/app/package.json';
const UPDATE_STATUS_FILE = '/run/channelbox-update/status.json';
export function compareVersions(a, b) {
  const pa = String(a || '').replace(/^v/i, '').split('.').map(n => Number.parseInt(n, 10) || 0);
  const pb = String(b || '').replace(/^v/i, '').split('.').map(n => Number.parseInt(n, 10) || 0);
  const len = Math.max(pa.length, pb.length);
  for (let i = 0; i < len; i++) {
    const da = pa[i] || 0, db = pb[i] || 0;
    if (da !== db) return da > db ? 1 : -1;
  }
  return 0;
}
async function hasUsbBlockDevice() {
  try {
    const entries = await fs.readdir('/sys/block');
    return entries.some(name => /^(?:sd[a-z]+|nvme\d+n\d+)$/.test(name));
  } catch {
    return true;
  }
}
const MAX_GUIDE_MUSIC_BYTES = 20 * 1024 * 1024;
const DEFAULT_GUIDE_MUSIC_VOLUME = 100;
function normalizeGuideMusicVolume(value, fallback = DEFAULT_GUIDE_MUSIC_VOLUME) {
  if (value === undefined || value === null || value === '') return fallback;
  const num = Number(value);
  if (!Number.isFinite(num)) return fallback;
  return Math.max(0, Math.min(100, Math.round(num)));
}
const VIDEO_EXTENSIONS = new Set(['.mp4', '.mkv', '.avi', '.mov', '.m4v', '.ts', '.m2ts', '.webm', '.mpg', '.mpeg', '.wmv']);
async function hasVideoFiles(dir, depth = 0, state = { seen: 0 }) {
  if (depth > 4 || state.seen > 2000 || ignoredMediaPath(dir)) return false;
  let entries;
  try { entries = await fs.readdir(dir, { withFileTypes: true }); } catch { return false; }
  for (const entry of entries) {
    if (++state.seen > 2000) return false;
    const full = path.join(dir, entry.name);
    if (ignoredMediaPath(full)) continue;
    if (entry.isFile() && VIDEO_EXTENSIONS.has(path.extname(entry.name).toLowerCase())) return true;
    if (entry.isDirectory() && !entry.isSymbolicLink() && !entry.name.startsWith('.')) {
      if (await hasVideoFiles(full, depth + 1, state)) return true;
    }
  }
  return false;
}
function isMp3Buffer(buf) {
  if (!Buffer.isBuffer(buf) || buf.length < 16) return false;
  if (buf[0] === 0x49 && buf[1] === 0x44 && buf[2] === 0x33) return true;
  return buf[0] === 0xFF && (buf[1] & 0xE0) === 0xE0;
}
function sanitizeMp3Name(raw) {
  const base = path.basename(String(raw || '').trim()).replace(/[\x00-\x1f<>:"/\\|?*]+/g, '_').replace(/^\.+/, '').slice(0, 80);
  if (!base) return 'guide-music.mp3';
  return base.toLowerCase().endsWith('.mp3') ? base : `${base}.mp3`;
}
async function readBinaryBody(req, maxBytes) {
  const chunks = []; let bytes = 0;
  for await (const chunk of req) {
    bytes += chunk.length;
    if (bytes > maxBytes) throw Object.assign(new Error('File exceeds the 20 MB limit.'), { status: 413 });
    chunks.push(chunk);
  }
  return Buffer.concat(chunks);
}
const local = address => ['127.0.0.1', '::1', '::ffff:127.0.0.1'].includes(address);
const equal = (a, b) => typeof a === 'string' && typeof b === 'string' && a.length === b.length && timingSafeEqual(Buffer.from(a), Buffer.from(b));

export function createApp({ root = ROOT, dataDir = process.env.CHANNELBOX_DATA || path.join(root, 'runtime'), simulate = false, remote = process.env.CHANNELBOX_DEVICE === '1', guideOptions = {}, storage:providedStorage, publicHosts = [], deferInitialSave = false, network: providedNetwork, vault: providedVault, fetchUpdate, startUpdate, systemPower, tailscale, isOnline, updateStatusFile = UPDATE_STATUS_FILE } = {}) {
  const stateFile = path.join(dataDir, 'state.json');
  const catalogFile = path.join(dataDir, 'catalog.json');
  const guideMusicFile = path.join(dataDir, 'guide-music.mp3');
  const saved = readJSON(stateFile, {});
  const secret = saved.secret || randomBytes(32).toString('hex');
  const pairingCode = saved.pairingCode || randomBytes(6).toString('hex').toUpperCase();
  const deviceToken = saved.deviceToken || randomBytes(32).toString('hex');
  const settings = { fullscreen: false, ...(saved.settings || {}), simulate };
  settings.guideMusicVolume = normalizeGuideMusicVolume(settings.guideMusicVolume, DEFAULT_GUIDE_MUSIC_VOLUME);
  settings.subtitles = Boolean(settings.subtitles);
  const activeGuideMusicPath = () => fsSync.existsSync(guideMusicFile) ? guideMusicFile : null;
  const guideMusicOffset = (nowMs = Date.now()) => {
    const dur = settings.guideMusicDuration;
    if (!Number.isFinite(dur) || dur <= 0.5) return 0;
    const elapsed = Math.max(0, (nowMs - (settings.guideMusicStartedAt || 0)) / 1000);
    return elapsed % dur;
  };
  const guideMusicInfo = () => activeGuideMusicPath()
    ? { path: guideMusicFile, startedAt: settings.guideMusicStartedAt || 0, duration: settings.guideMusicDuration || 0, offset: guideMusicOffset(), volume: settings.guideMusicVolume }
    : null;
  const guideMusicState = () => ({ configured: Boolean(activeGuideMusicPath()), filename: activeGuideMusicPath() ? (settings.guideMusicName || 'guide-music.mp3') : '', volume: settings.guideMusicVolume });
  async function probeAudioDuration(filePath) {
    if (!ffprobe) return null;
    try {
      const { stdout } = await exec(ffprobe, ['-v', 'error', '-show_entries', 'format=duration', '-of', 'default=nw=1:nk=1', filePath], { timeout: 5000, windowsHide: true });
      const val = Number.parseFloat(String(stdout || '').trim());
      return Number.isFinite(val) && val > 0.5 ? val : null;
    } catch { return null; }
  }
  const development=!remote&&process.env.CHANNELBOX_DEV==='1';
  if(development){settings.fullscreen=false;settings.windowTitle='ChannelBox Dev';}
  let controller, demoRunning = false, demoError = '', closing = false, configuring = false, persistenceReady = !deferInitialSave;
  let saveTimer=null,poolTimer=null,lastPoolSync=0,lastBootId=saved.lastBootId||'';
  let timersStarted=false, catalogPersisted=fsSync.existsSync(catalogFile);
  const stateWriter=new StateWriter(stateFile,{onError:error=>{if(controller)controller.error='Could not save settings: '+error.message;}});
  const catalogWriter=new StateWriter(catalogFile,{onError:error=>{if(controller)controller.error='Could not save settings: '+error.message;}});
  const guideData=new GuideData(settings,guideOptions);
  const infrared = new Infrared(saved.ir, { save });
  const scheduler = new Scheduler(saved.schedule);
  const ffprobe = findTool('ffprobe', root);
  const tools = { ffprobe: Boolean(ffprobe), ffmpeg: Boolean(findTool('ffmpeg', root)), rclone: Boolean(findTool('rclone', root)) };
  const vault = providedVault || new CredentialVault(dataDir);
  const network = providedNetwork || new NetworkShares(root, vault);
  const storage=providedStorage||new Storage();
  const library = new Library(readLibraryCatalog(dataDir, saved), ffprobe, () => save({ catalog: true }), network, undefined, storage);
  let manualScan = false, deferredScan = false;
  let mountedUsbPaths = new Set();
  let usbCheckBusy = false;
  let usbScanning = false;
  let usbAutoPlayPending = false;
  const deviceWaiters = new Set();
  const notifyDevice = () => { for (const wake of deviceWaiters) wake(); deviceWaiters.clear(); };
  const scanPacer=remote?new ScanPacer({ quietMs: 4000, shouldPause: () => !manualScan && controller.power && scheduler.data.pool.length > 0 }):null;
  if(scanPacer){library.beforeProbe=signal=>scanPacer.wait(signal);library.scanPaused=()=>scanPacer.paused;}
  const player = remote ? new DevicePlayer() : new Player(root, settings);
  if (remote) player.onChange = notifyDevice;
  controller = new Controller(scheduler, library, player, () => {if(!saveTimer){saveTimer=setTimeout(()=>{saveTimer=null;save();},250);saveTimer.unref();}}, saved);
  function save({ catalog = false } = {}) {
    if (!persistenceReady) return;
    const { items: _items, rejected: _rejected, ...libraryState } = library.data();
    const guideMusicSettings = {
      ...(settings.guideMusicName ? { guideMusicName: settings.guideMusicName } : {}),
      ...(Number.isFinite(settings.guideMusicStartedAt) ? { guideMusicStartedAt: settings.guideMusicStartedAt } : {}),
      ...(Number.isFinite(settings.guideMusicDuration) ? { guideMusicDuration: settings.guideMusicDuration } : {}),
      guideMusicVolume: settings.guideMusicVolume,
    };
    const stateValue={ version: 1, secret, pairingCode, lastBootId, ...(remote ? { deviceToken } : {}), settings: { fullscreen: settings.fullscreen, subtitles: settings.subtitles, ...guideMusicSettings, ...guideData.settings() },
      power: controller?.power || false, schedule: { ...scheduler.data, pool: [] }, library: libraryState, ir: infrared.data() };
    const shouldWriteCatalog = catalog || !catalogPersisted;
    const catalogValue = shouldWriteCatalog ? { version: 1, items: library.items, rejected: library.rejected } : null;
    if(timersStarted){
      const delay=library.status.running?30000:1000;
      stateWriter.delay=delay;stateWriter.request(stateValue);
      if(catalogValue){catalogWriter.delay=delay;catalogWriter.request(catalogValue);catalogPersisted=true;}
    }else{
      writeJSON(stateFile,stateValue);
      if(catalogValue){writeJSON(catalogFile,catalogValue);catalogPersisted=true;}
    }
  }
  controller.syncPool(); save({ catalog: !catalogPersisted });
  function mountedUsbMediaCount() {
    if (!mountedUsbPaths.size) return 0;
    const activeIds = new Set(
      library.sources
        .filter(s => s.kind === 'usb' && s.enabled !== false && s.mountRoot && mountedUsbPaths.has(path.resolve(s.mountRoot)))
        .map(s => s.id)
    );
    if (!activeIds.size) return 0;
    let count = 0;
    for (const item of library.pool()) {
      if (activeIds.has(item.sourceId)) count++;
    }
    return count;
  }
  async function checkUsbAutoplay() {
    if (!remote || (!providedStorage && process.platform !== 'linux') || closing || usbCheckBusy) return;
    usbCheckBusy = true;
    try {
      const hasOnlineUsbSource = library.sources.some(s => s.kind === 'usb' && s.online !== false);
      if (!providedStorage && process.platform === 'linux' && !mountedUsbPaths.size && !hasOnlineUsbSource && !(await hasUsbBlockDevice())) {
        return;
      }
      const { roots } = await storage.roots();
      const usbRoots = (roots || []).filter(r => r && r.kind === 'usb' && r.path);
      const nextMounted = new Set(usbRoots.map(r => path.resolve(r.path)));
      const newlyMounted = new Set([...nextMounted].filter(p => !mountedUsbPaths.has(p)));
      mountedUsbPaths = nextMounted;
      let libraryChanged = false;
      for (const s of library.sources.slice()) {
        if (s.kind !== 'usb') continue;
        const normSourceRoot = path.resolve(s.mountRoot || s.path);
        if (!mountedUsbPaths.has(normSourceRoot)) {
          if (s.autoAdded) {
            library.remove(s.id);
            libraryChanged = true;
          } else if (s.online !== false) {
            s.online = false;
            s.error = 'USB drive is disconnected.';
            libraryChanged = true;
          }
        } else if (s.online === false) {
          s.online = true;
          delete s.error;
          libraryChanged = true;
        }
      }
      let shouldScan = false;
      for (const drive of usbRoots) {
        const normRoot = path.resolve(drive.path);
        const existing = library.sources.find(
          s => path.resolve(s.path) === normRoot || (s.mountRoot && path.resolve(s.mountRoot) === normRoot)
        );
        if (!existing) {
          if (await hasVideoFiles(drive.path)) {
            const added = library.add(drive.path, true);
            Object.assign(added, { kind: 'usb', mountRoot: drive.path, autoAdded: true });
            usbAutoPlayPending = true;
            shouldScan = true;
            libraryChanged = true;
          }
        } else if (existing.enabled !== false && existing.approved) {
          if (newlyMounted.has(normRoot)) {
            usbAutoPlayPending = true;
          }
          if (existing.online !== true || mountedUsbMediaCount() === 0) {
            shouldScan = true;
          }
        }
      }
      if (libraryChanged) {
        publishLibrary();
      }
      if (shouldScan && !scanPromise) {
        usbScanning = true;
        save({ catalog: true });
        void scan({ manual: true }).finally(() => { usbScanning = false; });
      } else if (usbAutoPlayPending && mountedUsbMediaCount() > 0) {
        usbAutoPlayPending = false;
        if (!controller.power) await control('power');
      }
    } catch {
      // USB discovery errors are transient while drives settle.
    } finally {
      usbCheckBusy = false;
    }
  }
  async function checkAvailableUpdate() {
    if (fetchUpdate) return await fetchUpdate();
    const res = await fetch(`${UPDATE_MANIFEST_URL}?t=${Date.now()}`, { signal: AbortSignal.timeout(15000) });
    if (!res.ok) throw new Error(`Could not check for updates (HTTP ${res.status}).`);
    const pkg = await res.json();
    return { latest: String(pkg?.version || '').trim() };
  }
  async function launchUpdateInstaller() {
    if (!remote) throw new Error('Updates can only be installed directly on the Raspberry Pi.');
    if (startUpdate) return await startUpdate();
    const helper = process.env.CHANNELBOX_UPDATE_HELPER || '/opt/channelbox/pi/update-helper.py';
    const { stdout } = await exec('sudo', ['-n', helper, '--start'], { timeout: 15000 });
    return JSON.parse(stdout || '{"ok":true,"started":true}');
  }
  async function readUpdateStatus() {
    try {
      const parsed = JSON.parse(await fs.readFile(updateStatusFile, 'utf8'));
      return parsed && typeof parsed === 'object' ? parsed : { state: 'idle' };
    } catch {
      return { state: 'idle' };
    }
  }
  async function runTailscaleHelper(payload, sensitive = [], timeout = 30000) {
    if (tailscale) return await tailscale(payload);
    if (!remote || process.platform !== 'linux') {
      if (payload?.action === 'status') {
        return { ok: true, supported: false, installed: false, state: 'unsupported', connected: false, ip: '', hostname: '', dnsName: '', tailnet: '', authUrl: '', version: '' };
      }
      throw Object.assign(new Error('Remote access (Tailscale) is only available on the Raspberry Pi.'), { status: 400 });
    }
    const helper = process.env.CHANNELBOX_TAILSCALE_HELPER || '/opt/channelbox/pi/tailscale-helper.py';
    return await new Promise((resolve, reject) => {
      const child = spawn('sudo', ['-n', helper], { windowsHide: true, stdio: ['pipe', 'pipe', 'pipe'] });
      let stdout = '', stderr = '', done = false;
      const timer = setTimeout(() => {
        if (!done) { done = true; child.kill(); reject(new Error('Tailscale helper timed out.')); }
      }, timeout);
      timer.unref?.();
      child.stdout.setEncoding('utf8');
      child.stderr.setEncoding('utf8');
      child.stdout.on('data', chunk => { stdout = (stdout + chunk).slice(-65536); });
      child.stderr.on('data', chunk => { stderr = (stderr + chunk).slice(-8192); });
      child.on('error', () => {
        clearTimeout(timer);
        if (!done) { done = true; reject(new Error('Tailscale helper could not start.')); }
      });
      child.on('close', code => {
        clearTimeout(timer);
        if (done) return;
        done = true;
        let parsed = null;
        try { parsed = JSON.parse(stdout.trim() || '{}'); } catch {}
        if (code === 0 && parsed?.ok) resolve(parsed);
        else reject(new Error(diagnosticText(parsed?.error || stderr || `Tailscale helper exit code: ${code}`, sensitive)));
      });
      child.stdin.on('error', () => {});
      child.stdin.end(JSON.stringify(payload));
    });
  }
  function publishLibrary(){
    clearTimeout(poolTimer);poolTimer=null;if(closing)return;
    lastPoolSync=Date.now();controller.syncPool();save({ catalog: true });notifyDevice();
    if (usbAutoPlayPending && mountedUsbMediaCount() > 0) {
      usbAutoPlayPending = false;
      if (!controller.power) void control('power');
    }
    if(controller.power)void controller.tick();
  }
  library.onChange=()=>{
    if(closing||poolTimer)return;
    const delay=scheduler.data.pool.length?Math.max(0,2000-(Date.now()-lastPoolSync)):0;
    poolTimer=setTimeout(()=>{try{publishLibrary();}catch(error){controller.error=error.message;}},delay);poolTimer.unref();
  };
  async function control(action, number) {
    scanPacer?.interact();
    if (action === 'subtitles') {
      settings.subtitles = !settings.subtitles;
      save();
      await player.setSubtitles?.(settings.subtitles);
      notifyDevice();
      return;
    }
    controller.action(action, number);
    if (action === 'power' && !controller.power) usbAutoPlayPending = false;
    if (!controller.power && deferredScan && library.sources.length) {
      deferredScan = false;
      void scan();
    }
    notifyDevice();
    // Selection and feedback are immediate. Slow source/player work is never in
    // the HTTP control queue, so each physical/IR/web press can advance the dial.
    void controller.tick();
  }
  player.onAction = action => control(action).catch(e => { controller.error = e.message; });
  const intervals = [];
  let scanPromise;
  function scan({ manual = false } = {}) {
    if (manual) manualScan = true;
    if (scanPromise) return scanPromise;
    scanPromise = library.scan().then(() => { publishLibrary(); })
      .catch(e => { controller.error = e.message; }).finally(() => { manualScan = false; scanPromise = null; });
    return scanPromise;
  }
  const currentAddresses = () => Object.values(os.networkInterfaces()).flat().filter(i => i && i.family === 'IPv4' && !i.internal).map(i => i.address);
  const staticHosts = new Set(['localhost', '127.0.0.1', '[::1]',
    ...publicHosts.map(host => host.trim().toLowerCase()).filter(host => /^[a-z0-9._-]+$/.test(host))]);
  const allowedHost = hostname => {
    if (staticHosts.has(hostname)) return true;
    const host = os.hostname().toLowerCase();
    return hostname === host || hostname === `${host}.local` || currentAddresses().includes(hostname);
  };
  const attempts = new Map();
  function reply(res, status, data, extra = {}) {
    res.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store', ...extra });
    res.end(JSON.stringify(data));
  }
  async function body(req) {
    if (!req.headers['content-type']?.startsWith('application/json')) throw Object.assign(new Error('Use application/json.'), { status: 415 });
    let bytes = 0, text = '';
    for await (const chunk of req) {
      bytes += chunk.length; if (bytes > 1024 * 1024) throw new Error('Request too large.'); text += chunk;
    }
    return JSON.parse(text || '{}');
  }
  const publicSources = () => library.sources.map(source => ({ ...source, ...(source.type === 'smb' ? { passwordSaved: vault.has(source.id) } : {}) }));
  async function passwordFor(data, existing) {
    if (Object.hasOwn(data, 'password')) return validatePassword(data.password);
    if (existing?.type === 'smb') return vault.get(existing.id);
    throw new Error('Enter a password, or leave it empty for a guest account.');
  }
  const titleCache = new WeakMap();
  const displayTitleFor = media => {
    if (!media) return 'Untitled video';
    const cached = titleCache.get(media);
    if (cached && cached.title === media.title && cached.path === media.path && cached.tags === media.tags) return cached.displayTitle;
    const displayTitle = mediaMetadata(media).displayTitle;
    titleCache.set(media, { title: media.title, path: media.path, tags: media.tags, displayTitle });
    return displayTitle;
  };
  function snapshot() {
    const enrich = p => {
      if (!p || p.kind!=='video') return p;
      const media = library.findById(p.id);
      const nextMedia = p.next ? library.findById(p.next.id) : null;
      return { ...p, title:media?displayTitleFor(media):'Untitled video', next:p.next?{...p.next,title:displayTitleFor(nextMedia)}:null, codec: media?.codec, width: media?.width, height: media?.height };
    };
    const addresses = currentAddresses();
    const host = os.hostname().toLowerCase();
    const controlUrls = remote ? [`http://${host}.local:8778/`, ...addresses.map(ip=>`http://${ip}:8778/`)] : [];
    return { now: Date.now(), environment:development?'development':remote?'standalone-pi':'local', power: controller.power, selected: scheduler.data.selected, previous: scheduler.data.previous || null, keypad:controller.feedback().digits,
      subtitles: Boolean(settings.subtitles),
      current: enrich(scheduler.peek()), channels: scheduler.guide().map(enrich), player: player.state(),
      error: controller.error, mediaCount: library.items.length, approvedCount: library.pool().length,
      sources: publicSources(), scan: library.status, rejectedCount:library.rejected.length, demo: { running: demoRunning, error: demoError },
      tools,
      addresses, controlUrls,
      guideMusic: guideMusicState(),
      hostname: os.hostname(), ir: infrared.state(), settings:guideData.settings(), version: VERSION };
  }
  const hasNetworkConnection = () => typeof isOnline === 'function'
    ? Boolean(isOnline())
    : Object.entries(os.networkInterfaces()).some(
        ([name, list]) => name !== 'tailscale0' && (list || []).some(i => i && i.family === 'IPv4' && !i.internal && i.address !== '10.42.0.1')
      );
  function guideSnapshot() {
    const status = snapshot();
    const windowStart = Math.floor(status.now / 1800000) * 1800000;
    const windowEnd = windowStart + 90 * 60000;
    const program = slot => ({
      key: slot.key,
      title: displayTitleFor(library.findById(slot.id)),
      startsAt: slot.startsAt, endsAt: slot.endsAt,
    });
    const timezone=guideData.snapshot().timezone;
    const format=time=>new Intl.DateTimeFormat('en-US',{timeZone:timezone,hour:'numeric',minute:'2-digit'}).format(time);
    const offlineUsb = Boolean(remote && !hasNetworkConnection() && mountedUsbMediaCount() > 0);
    const online = {
      ...guideData.snapshot(),
      offlineUsb,
      ...(offlineUsb ? { offlineMessage: 'Network not available. Restart with no USB drive connected to configure network.' } : {}),
    };
    return {
      now: status.now,
      clock:format(status.now),headers:Array.from({length:3},(_,i)=>format(windowStart+i*1800000)),
      scroll: scheduler.guideScroll(),
      offlineUsb,
      channels: status.channels.map(channel => ({
        channel: channel.channel, kind: channel.kind, title: channel.title,
        startsAt: channel.startsAt, endsAt: channel.endsAt,
        next: channel.next ? program(channel.next) : null,
        programs: (scheduler.data.channels[channel.channel] || [])
          .filter(slot => slot.endsAt > windowStart && slot.startsAt < windowEnd)
          .map(program),
      })),
      online,
    };
  }
  const runtime=process.env.CHANNELBOX_RUNTIME||path.join(dataDir,'runtime');
  player.guidePath=path.join(runtime,'guide.json');
  player.guideMusicPath=activeGuideMusicPath;
  player.guideMusicInfo=guideMusicInfo;
  player.guideMusicVolume=()=>settings.guideMusicVolume;
  player.subtitlesEnabled=()=>Boolean(settings.subtitles);
  let guideSignature='';
  player.prepareGuide=()=>{const value=guideSnapshot(),signature=JSON.stringify([value.channels,value.online,value.offlineUsb,value.scroll,Math.floor(value.now/60000)]);if(signature!==guideSignature){writeJSON(player.guidePath,value,{backup:false,sync:false});guideSignature=signature;}};
  const server = http.createServer(async (req, res) => {
    res.setHeader('X-ChannelBox-Version', VERSION);
    res.setHeader('X-Content-Type-Options', 'nosniff');
    res.setHeader('Referrer-Policy', 'no-referrer');
    res.setHeader('Content-Security-Policy', "default-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'");
    try {
      const host = req.headers.host || '';
      const hostname = new URL(`http://${host}`).hostname.toLowerCase();
      if (!allowedHost(hostname)) return reply(res, 421, { error: 'Use the device hostname or LAN IP.' });
      const url = new URL(req.url, `http://${host}`), endpoint = url.pathname;
      if (remote && endpoint.startsWith('/api/device/')) {
        if(!local(req.socket.remoteAddress)||req.headers['x-channelbox-phone'])return reply(res,403,{error:'Display controls are local to this device.'});
        if (req.method === 'POST' && req.headers.origin && req.headers.origin !== `http://${host}`) return reply(res, 403, { error: 'Origin rejected.' });
        if (endpoint === '/api/device/enroll' && req.method === 'POST') {
          const ip = `device:${req.socket.remoteAddress}`, now = Date.now();
          if (attempts.size > 1000) attempts.clear();
          const attempt = attempts.get(ip) || { count: 0, since: now };
          if (now - attempt.since > 60000) { attempt.count = 0; attempt.since = now; }
          attempts.set(ip, attempt);
          if (++attempt.count > 10) return reply(res, 429, { error: 'Try again in a minute.' });
          const data = await body(req);
          if (!equal(String(data.code || '').replace(/[\s-]+/g, '').toUpperCase(), pairingCode)) return reply(res, 403, { error: 'Pairing code does not match.' });
          return reply(res, 200, { token: deviceToken });
        }
        if (!equal(req.headers.authorization, `Bearer ${deviceToken}`)) return reply(res, 401, { error: 'Device authentication required.' });
        if(endpoint==='/api/device/boot'&&req.method==='POST'){
          const data=await body(req);if(!/^[a-f0-9-]{36}$/i.test(data.bootId||''))throw Error('Invalid boot identifier.');
          if(data.bootId!==lastBootId){lastBootId=data.bootId;scheduler.ensure();if(!controller.power)await control('power');else save();}
          return reply(res,200,{ok:true});
        }
        if (endpoint === '/api/device/state' && req.method === 'GET') {
          const wait = Math.min(5000, Math.max(0, Number(url.searchParams.get('wait') || 0)));
          const since = url.searchParams.get('since');
          const session = url.searchParams.get('session');
          if (wait > 0 && !closing && session === player.session && since !== null && Number(since) === player.sequence) {
            await new Promise(resolve => {
              let done = false;
              const finish = () => {
                if (done) return;
                done = true;
                clearTimeout(timer);
                deviceWaiters.delete(finish);
                req.off?.('close', finish);
                resolve();
              };
              const timer = setTimeout(finish, wait);
              timer.unref?.();
              deviceWaiters.add(finish);
              req.once?.('close', finish);
            });
            if (req.destroyed || res.writableEnded) return;
          }
          return reply(res, 200, { ...player.instruction(), ir: infrared.instruction(), mediaCount: library.pool().length });
        }
        if (endpoint === '/api/device/dial' && req.method === 'GET') {
          const channels = scheduler.guide().map(channel => {
            const media = channel.kind === 'video' ? library.findById(channel.id) : null;
            const title = channel.kind === 'video' ? (media ? displayTitleFor(media) : 'Untitled video') : (channel.title || 'Untitled video');
            return { channel: channel.channel, title, endsAt: channel.endsAt };
          });
          return reply(res, 200, { channels });
        }
        if (endpoint === '/api/device/report' && req.method === 'POST') { const data = await body(req); player.report(data); infrared.report(data.ir); return reply(res, 200, { ok: true }); }
        if (endpoint === '/api/device/ir' && req.method === 'POST') {
          const action = infrared.receive(await body(req));
          if (action) { try { await control(action); } catch (error) { infrared.message = error.message; } }
          notifyDevice();
          return reply(res, 200, { ok: true, instruction: player.instruction() });
        }
        if (endpoint === '/api/device/control' && req.method === 'POST') { const data = await body(req); await control(data.action, data.channel); notifyDevice(); return reply(res, 200, { ok: true, instruction: player.instruction() }); }
        return reply(res, 404, { error: 'No such device action.' });
      }
      if (req.method === 'POST') {
        if (req.headers.origin && req.headers.origin !== `http://${host}`) return reply(res, 403, { error: 'Origin rejected.' });
        if (endpoint === '/api/guide-music') {
          const buf = await readBinaryBody(req, MAX_GUIDE_MUSIC_BYTES);
          if (!isMp3Buffer(buf)) return reply(res, 400, { error: 'Upload a valid MP3 audio file.' });
          await fs.mkdir(dataDir, { recursive: true });
          const tmp = guideMusicFile + '.tmp';
          await fs.writeFile(tmp, buf, { mode: 0o644 });
          await fs.rename(tmp, guideMusicFile);
          settings.guideMusicName = sanitizeMp3Name(req.headers['x-channelbox-filename']);
          settings.guideMusicStartedAt = Date.now();
          settings.guideMusicDuration = (await probeAudioDuration(guideMusicFile)) || Math.max(1, buf.length / 16000);
          save();
          if (controller.power && scheduler.data.selected === 42) {
            controller.revision++; controller.lastKey = null; void controller.tick(); notifyDevice();
          }
          return reply(res, 200, { ok: true, guideMusic: guideMusicState() });
        }
        const data = await body(req);
        if (endpoint === '/api/guide-music/remove') {
          await fs.rm(guideMusicFile, { force: true });
          delete settings.guideMusicName;
          delete settings.guideMusicStartedAt;
          delete settings.guideMusicDuration;
          save();
          if (controller.power && scheduler.data.selected === 42) {
            controller.revision++; controller.lastKey = null; void controller.tick(); notifyDevice();
          }
          return reply(res, 200, { ok: true, guideMusic: guideMusicState() });
        }
        if (endpoint === '/api/guide-music/volume') {
          if (data.volume === undefined || data.volume === null || data.volume === '' || !Number.isFinite(Number(data.volume))) {
            return reply(res, 400, { error: 'Volume must be a number between 0 and 100.' });
          }
          settings.guideMusicVolume = normalizeGuideMusicVolume(data.volume);
          save();
          if (controller.power && scheduler.data.selected === 42) {
            await player.setGuideMusicVolume?.(settings.guideMusicVolume);
          }
          return reply(res, 200, { ok: true, guideMusic: guideMusicState() });
        }
        if(endpoint==='/api/dev/stop'&&development&&local(req.socket.remoteAddress)){
          reply(res,200,{ok:true});setImmediate(()=>server.emit('requested-stop'));return;
        }
        if(endpoint==='/api/dev/restart'&&development&&local(req.socket.remoteAddress)){
          reply(res,200,{ok:true});setImmediate(()=>server.emit('requested-restart'));return;
        }
        if (endpoint === '/api/control') { await control(data.action, data.channel); return reply(res, 200, snapshot()); }
        if (endpoint === '/api/update/check') {
          const info = await checkAvailableUpdate();
          const latest = String(info?.latest || '').trim();
          if (!latest) throw new Error('Latest release version was unavailable.');
          return reply(res, 200, {
            current: VERSION,
            latest,
            updateAvailable: compareVersions(latest, VERSION) > 0,
            canInstall: Boolean(remote && (startUpdate || process.platform === 'linux')),
          });
        }
        if (endpoint === '/api/update/install') {
          const result = await launchUpdateInstaller();
          return reply(res, 202, { ok: true, ...result });
        }
        if (endpoint === '/api/tailscale/connect') {
          const authKey = typeof data.authKey === 'string' ? data.authKey.trim() : '';
          const result = await runTailscaleHelper({ action: 'connect', authKey }, authKey ? [authKey] : [], 32000);
          return reply(res, 200, result);
        }
        if (endpoint === '/api/tailscale/disconnect') {
          const result = await runTailscaleHelper({ action: 'disconnect' }, [], 20000);
          return reply(res, 200, result);
        }
        if (endpoint === '/api/subtitles') {
          if (typeof data.enabled === 'boolean') settings.subtitles = data.enabled;
          else if (data.toggle === true) settings.subtitles = !settings.subtitles;
          else return reply(res, 400, { error: 'Specify enabled (boolean) or toggle.' });
          save();
          await player.setSubtitles?.(settings.subtitles);
          notifyDevice();
          return reply(res, 200, { ok: true, subtitles: settings.subtitles });
        }
        if (endpoint === '/api/system/power') {
          const action = data.action;
          if (action !== 'poweroff' && action !== 'reboot') return reply(res, 400, { error: 'Action must be poweroff or reboot.' });
          if (!remote && !systemPower) return reply(res, 400, { error: 'System shutdown and reboot are only available on the Raspberry Pi.' });
          player.setSystemAction?.(action);
          save();
          await Promise.all([stateWriter.flush(), catalogWriter.flush()]);
          if (systemPower) {
            await systemPower(action);
          } else {
            const helper = process.env.CHANNELBOX_POWER_HELPER || '/opt/channelbox/pi/power-helper.py';
            await exec('sudo', ['-n', helper, action], { timeout: 10000 });
          }
          return reply(res, 202, { ok: true, action });
        }
        if(endpoint==='/api/settings'){guideData.configure(data);save();void guideData.refresh(true);return reply(res,200,guideData.settings());}
        if (endpoint === '/api/ir') { const result = infrared.configure(data); notifyDevice(); return reply(res, 200, result); }
        if (endpoint === '/api/fullscreen') {
          await player.fullscreen(); controller.lastKey = null; save(); return reply(res, 200, { ok: true });
        }
        if (endpoint === '/api/scan') { if (configuring) return reply(res, 409, { error: 'Wait for the source to finish saving.' }); void scan({ manual: true }); return reply(res, 202, { ok: true }); }
        if (endpoint === '/api/scan/stop') {
          deferredScan = false;
          library.cancelScan();
          if (scanPromise) {
            let timer;
            await Promise.race([
              scanPromise,
              new Promise(resolve => { timer = setTimeout(resolve, 5000); timer.unref?.(); }),
            ]).finally(() => clearTimeout(timer));
          }
          return reply(res, 200, { ok: true, stopped: !library.status.running, scan: library.status });
        }
        if (endpoint === '/api/source/test') {
          const existing = data.id ? library.sources.find(s => s.id === data.id) : null;
          if (data.id && !existing) throw new Error('Source not found.');
          const definition = smbSource(data.path || existing?.path, data.username ?? existing?.username, data.domain ?? existing?.domain ?? '');
          const password = await passwordFor(data, existing);
          return reply(res, 200, await network.test({ ...definition, id: existing?.id || 'connection-test' }, password));
        }
        if (endpoint === '/api/source') {
          const approvalOnly=typeof data.id==='string'&&typeof data.approved==='boolean'&&Object.keys(data).every(key=>['id','approved'].includes(key));
          if ((library.status.running&&!approvalOnly) || configuring) return reply(res, 409, { error: 'Wait for the current scan or source update to finish.' });
          configuring = true;
          try {
            const existing = data.id ? library.sources.find(s => s.id === data.id) : null;
            if (data.id && !existing) throw new Error('Source not found.');
            if (data.remove) {
              await network.disconnect(data.id); vault.remove(data.id); library.remove(data.id);
            } else if (data.type === 'smb') {
              const definition = smbSource(data.path || existing?.path, data.username ?? existing?.username, data.domain ?? existing?.domain ?? '');
              const source = library.networkSource(definition, data.approved ?? existing?.approved, existing?.id);
              const password = await passwordFor(data, existing);
              await vault.set(source.id, password);
              await network.disconnect(source.id);
              if (existing) {
                if (library.items.some(m => m.sourceId === source.id && m.id === scheduler.peek()?.id)) await player.standby();
                if (existing.path !== source.path) library.items = library.items.filter(m => m.sourceId !== source.id);
                Object.assign(existing, source);
              } else library.sources.push(source);
              controller.lastKey = null;
            } else if (existing) {
              if (typeof data.approved === 'boolean') existing.approved = data.approved;
              if (typeof data.enabled === 'boolean') existing.enabled = data.enabled;
              library.items.filter(m => m.sourceId === existing.id).forEach(m => { if (data.resetOverrides) m.approval = null; });
            } else {
              if (/^(?:smb:\/\/|\\\\)/i.test(data.path || '')) throw new Error('Choose Network share (SMB) and enter its credentials.');
              const drive=await storage.classify(data.path);
              const source=library.add(data.path, data.approved);
              if(drive)Object.assign(source,{kind:'usb',mountRoot:drive.path});
            }
            controller.syncPool(); save({ catalog: true }); void scan({ manual: true }); return reply(res, 200, { ok: true });
          } finally { configuring = false; }
        }
        if (endpoint === '/api/approval') {
          const item = library.items.find(m => m.id === data.id);
          if (!item) throw new Error('Video not found.');
          if (data.approval !== null && typeof data.approval !== 'boolean') throw new Error('Approval must be true, false, or null.');
          item.approval = data.approval; controller.syncPool(); save({ catalog: true }); await controller.tick(); return reply(res, 200, { ok: true });
        }
        if (endpoint === '/api/demo') {
          if(!development)return reply(res,400,{error:'Create H.264 test clips in Windows development mode.'});
          if (!remote && !local(req.socket.remoteAddress)) return reply(res, 403, { error: 'Generate demo clips from the computer itself.' });
          if (demoRunning || library.status.running || configuring) throw new Error('Wait for the current task to finish.');
          demoRunning = true; demoError = '';
          void makeDemo(root, path.join(dataDir, 'demo')).then(async dir => {
            if (!library.sources.some(s => s.path === dir)) library.add(dir, true);
            await scan();
          }).catch(e => { demoError = e.message; }).finally(() => { demoRunning = false; });
          return reply(res, 202, { ok: true });
        }
        return reply(res, 404, { error: 'No such action.' });
      }
      if (req.method !== 'GET') return reply(res, 405, { error: 'Method not allowed.' });
      if (endpoint === '/api/health') return reply(res, 200, {
        ok: true, application: 'channelbox', version: VERSION,
        mode: development ? 'windows-dev' : remote ? 'standalone-pi' : 'local', pid: process.pid,
        usbMediaReady: mountedUsbMediaCount() > 0,
        usbScanning: Boolean(usbScanning || (library.status.running && mountedUsbPaths.size > 0 && mountedUsbMediaCount() === 0)),
      });
      if (endpoint.startsWith('/api/')) {
        if (endpoint === '/api/status') return reply(res, 200, snapshot());
        if(endpoint==='/api/guide')return reply(res,200,guideSnapshot());
        if(endpoint==='/api/storage')return reply(res,200,url.searchParams.has('path')?await storage.browse(url.searchParams.get('path')):await storage.roots());
        if (endpoint === '/api/update/status') return reply(res, 200, await readUpdateStatus());
        if (endpoint === '/api/tailscale') return reply(res, 200, await runTailscaleHelper({ action: 'status' }, [], 10000));
        if (endpoint === '/api/library') return reply(res, 200, { sources: publicSources(),
          items: library.items.map(m => ({ ...m, allowed: library.approved(m) })) });
        return reply(res, 404, { error: 'No such API.' });
      }
      const files = { '/': ['index.html', 'text/html'], '/remote': ['index.html', 'text/html'], '/app.js': ['app.js', 'text/javascript'], '/storage.js': ['storage.js','text/javascript'], '/style.css': ['style.css', 'text/css'] };
      if (!files[endpoint]) return reply(res, 404, { error: 'Not found.' });
      const [name, type] = files[endpoint];
      res.writeHead(200, { 'Content-Type': `${type}; charset=utf-8`, 'Cache-Control': 'no-cache' });
      res.end(await fs.readFile(path.join(root, 'public', name)));
    } catch (e) { if (!res.headersSent) reply(res, e.status || 400, { error: e.message }); else res.end(); }
  });
  server.requestTimeout = 30000; server.headersTimeout = 10000;
  function startTimers() {
    scanPacer?.start();
    persistenceReady = true; save({ catalog: !catalogPersisted });timersStarted=true;
    let previousError = '';
    const tick = async () => {
      try {
        await controller.tick();
        if (controller.error && controller.error !== previousError) console.error(`Playback: ${diagnosticText(controller.error)}`);
        previousError = controller.error;
      } catch (error) { controller.error = diagnosticText(error.message); console.error(`Playback task: ${controller.error}`); }
    };
    intervals.push(setInterval(() => { if (!closing) void tick(); }, 500));
    intervals.push(setInterval(()=>{if(!closing&&scheduler.data.selected===42&&controller.power)player.prepareGuide();},2000));
    intervals.push(setInterval(()=>{if(!closing)void guideData.refresh();},60000));
    void guideData.refresh(true);
    if (activeGuideMusicPath() && (!Number.isFinite(settings.guideMusicDuration) || !Number.isFinite(settings.guideMusicStartedAt))) {
      void probeAudioDuration(guideMusicFile).then(dur => {
        if (dur && !closing && activeGuideMusicPath()) {
          settings.guideMusicDuration = dur;
          settings.guideMusicStartedAt ||= Date.now();
          save();
        }
      });
    }
    const maybeAutoScan = () => {
      if (closing || !library.sources.length) return;
      if (remote && controller.power && library.pool().length > 0) { deferredScan = true; return; }
      deferredScan = false;
      void scan();
    };
    intervals.push(setInterval(maybeAutoScan, 600000));
    maybeAutoScan();
    if (remote && (Boolean(providedStorage) || process.platform === 'linux')) {
      void checkUsbAutoplay();
      intervals.push(setInterval(() => { if (!closing) void checkUsbAutoplay(); }, 5000));
    }
  }
  async function close() {
    closing = true; notifyDevice(); intervals.forEach(clearInterval);clearTimeout(saveTimer);clearTimeout(poolTimer);controller.close();guideData.close();
    library.stop();scanPacer?.close();
    await Promise.all([player.close(),network.close()]);
    if (scanPromise) await scanPromise; save({ catalog: !catalogPersisted });await Promise.all([stateWriter.flush(), catalogWriter.flush()]);
    server.closeAllConnections(); await new Promise(resolve => server.close(resolve));
  }
  return { server, scheduler, library, controller, player, network, vault, startTimers, close, snapshot, checkUsbAutoplay, pairingCode, secret, get addresses() { return currentAddresses(); }, stateFile, catalogFile };
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  let app, stopping = false;
  async function stop(code = 0) {
    if (stopping) return; stopping = true;
    const deadline = setTimeout(() => process.exit(code), 5000); deadline.unref();
    try { await app?.close(); }
    catch (error) { console.error(`Shutdown: ${diagnosticText(error.message)}`); }
    process.exit(code);
  }
  const fatal = error => { console.error(`Fatal: ${diagnosticText(error?.stack || error)}`); void stop(1); };
  process.on('uncaughtException', fatal); process.on('unhandledRejection', fatal);
  for (const signal of ['SIGINT', 'SIGTERM']) process.on(signal, () => void stop());
  // A lost supervisor must not leave the native player or SMB helpers orphaned.
  if (process.send) {
    process.on('disconnect', () => void stop());
    process.on('message', message => { if (message?.type === 'shutdown') void stop(); });
  }
  // A duplicate launch must not rewrite live state before failing to bind.
  app = createApp({ simulate: process.argv.includes('--simulate'), deferInitialSave: true });
  app.server.on('requested-stop',()=>{if(process.send)process.send({type:'stop-supervisor'});else void stop();});
  app.server.on('requested-restart',()=>void stop());
  const port = Number(process.env.CHANNELBOX_PORT || 8778), host = process.env.CHANNELBOX_HOST || '0.0.0.0';
  app.server.on('error', e => { console.error(`ChannelBox could not start: ${diagnosticText(e.message)}`); void stop(e.code === 'EADDRINUSE' ? 98 : 1); });
  app.server.listen(port, host, () => {
    app.startTimers();
    const lan=host==='127.0.0.1'?'':app.addresses.map(ip=>`Wi-Fi: http://${ip}:${port}`).join('\n');
    console.log(`\nChannelBox ${VERSION}\nRemote: http://localhost:${port}\n${lan}\nPairing code: ${app.pairingCode}\nPlayer: ${app.player.backend}\nCtrl+C to stop.\n`);
  });
}
