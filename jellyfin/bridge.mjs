#!/usr/bin/env node
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { Scheduler, GUIDE_CHANNEL, CHANNEL_COUNT } from '../app/src/scheduler.mjs';
import { mediaMetadata } from '../app/src/metadata.mjs';
import { readJSON, writeJSON } from '../app/src/store.mjs';

const ROOT = fileURLToPath(new URL('..', import.meta.url));
export const BRIDGE_VERSION = readJSON(path.join(ROOT, 'app', 'package.json'), {}).version || '0.5.30';
export const DEFAULT_PORT = 8785;
export const DEFAULT_JELLYFIN_URL = 'http://127.0.0.1:8096';
const DEFAULT_DATA_DIR = '/var/lib/channelbox-jellyfin';
const DEFAULT_SYNC_INTERVAL_MS = 15 * 60 * 1000;
const JELLYFIN_FFMPEG = '/usr/lib/jellyfin-ffmpeg/ffmpeg';
const VAAPI_DEVICE = '/dev/dri/renderD128';

export function escapeXml(value) {
  return String(value ?? '').replace(/[&<>"']/g, ch => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&apos;',
  }[ch]));
}

export function formatXmltvTime(ms) {
  const d = new Date(ms);
  const pad = n => String(n).padStart(2, '0');
  return `${d.getUTCFullYear()}${pad(d.getUTCMonth() + 1)}${pad(d.getUTCDate())}${pad(d.getUTCHours())}${pad(d.getUTCMinutes())}${pad(d.getUTCSeconds())} +0000`;
}

export function channelId(channel) {
  return `channelbox-${String(channel).padStart(3, '0')}`;
}

export function jellyfinItemToPoolEntry(item) {
  if (!item || typeof item !== 'object') return null;
  const id = typeof item.Id === 'string' ? item.Id.trim() : '';
  const filePath = typeof item.Path === 'string' ? item.Path.trim() : '';
  const duration = Number(item.RunTimeTicks || 0) / 10_000_000;
  if (!id || !filePath || !Number.isFinite(duration) || duration < 1) return null;

  const isEpisode = item.Type === 'Episode';
  const show = isEpisode && typeof item.SeriesName === 'string' ? item.SeriesName.trim() : '';
  const title = typeof item.Name === 'string' ? item.Name.trim() : '';
  const season = Number.isInteger(item.ParentIndexNumber) ? item.ParentIndexNumber : null;
  const episode = Number.isInteger(item.IndexNumber) ? item.IndexNumber : null;
  const year = Number.isInteger(item.ProductionYear) ? String(item.ProductionYear) : null;
  const overview = typeof item.Overview === 'string' ? item.Overview.trim().slice(0, 600) : '';

  return {
    id,
    path: filePath,
    duration,
    codec: 'any',
    metadataVersion: 1,
    overview,
    metadata: {
      show,
      title,
      season,
      episode,
      year,
      source: 'jellyfin',
    },
  };
}

export function activeChannels() {
  const list = [];
  for (let ch = 1; ch <= CHANNEL_COUNT; ch++) {
    if (ch === GUIDE_CHANNEL) continue;
    list.push(ch);
  }
  return list;
}

export function buildM3u({ baseUrl, channels = activeChannels() }) {
  const cleanBase = String(baseUrl || `http://127.0.0.1:${DEFAULT_PORT}`).replace(/\/+$/, '');
  const lines = ['#EXTM3U'];
  for (const ch of channels) {
    const num = String(ch).padStart(3, '0');
    const id = channelId(ch);
    lines.push(`#EXTINF:-1 tvg-id="${id}" tvg-chno="${ch}" tvg-name="ChannelBox ${num}" group-title="ChannelBox",ChannelBox ${num}`);
    lines.push(`${cleanBase}/stream/${ch}`);
  }
  return lines.join('\n') + '\n';
}

export function buildXmltv({ scheduler, itemsById, now = Date.now() }) {
  scheduler.ensure(now);
  const channels = activeChannels();
  const lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<tv generator-info-name="ChannelBox">'];
  for (const ch of channels) {
    const num = String(ch).padStart(3, '0');
    const id = channelId(ch);
    lines.push(`  <channel id="${id}">`);
    lines.push(`    <display-name>ChannelBox ${num}</display-name>`);
    lines.push(`    <display-name>${ch}</display-name>`);
    lines.push('  </channel>');
  }
  for (const ch of channels) {
    const id = channelId(ch);
    const slots = scheduler.data.channels[ch] || [];
    for (const slot of slots) {
      if (!slot || !Number.isFinite(slot.startsAt) || !Number.isFinite(slot.endsAt) || slot.endsAt <= slot.startsAt) continue;
      const item = itemsById.get(slot.id);
      if (!item) continue;
      const meta = mediaMetadata(item);
      const show = item.metadata?.show;
      const epTitle = item.metadata?.title;
      const programTitle = show || meta.displayTitle;
      lines.push(`  <programme start="${formatXmltvTime(slot.startsAt)}" stop="${formatXmltvTime(slot.endsAt)}" channel="${id}">`);
      lines.push(`    <title>${escapeXml(programTitle)}</title>`);
      if (show && epTitle && epTitle !== show) {
        lines.push(`    <sub-title>${escapeXml(epTitle)}</sub-title>`);
      }
      if (item.overview) {
        lines.push(`    <desc>${escapeXml(item.overview)}</desc>`);
      }
      lines.push('  </programme>');
    }
  }
  lines.push('</tv>');
  return lines.join('\n') + '\n';
}

export function detectFfmpeg(preferred) {
  if (preferred) return preferred;
  try {
    if (fs.existsSync(JELLYFIN_FFMPEG)) return JELLYFIN_FFMPEG;
  } catch {}
  return 'ffmpeg';
}

export function detectHwAccel(preference = 'auto') {
  const pref = String(preference || 'auto').toLowerCase();
  if (['vaapi', 'qsv', 'copy', 'software'].includes(pref)) return pref;
  try {
    if (fs.existsSync(VAAPI_DEVICE)) return 'vaapi';
  } catch {}
  return 'software';
}

export function buildFfmpegArgs({ filePath, offsetSec = 0, hwAccel = 'software', bitrate = '4M', vaapiDevice = VAAPI_DEVICE }) {
  const offset = Math.max(0, Number(offsetSec) || 0).toFixed(3);
  const args = ['-hide_banner', '-loglevel', 'warning'];

  if (hwAccel === 'vaapi') {
    args.push('-vaapi_device', vaapiDevice);
  } else if (hwAccel === 'qsv') {
    args.push('-hwaccel', 'qsv', '-hwaccel_output_format', 'qsv');
  }

  // Real-time pacing + fast keyframe seek before -i
  args.push('-re', '-ss', offset, '-i', filePath, '-map', '0:v:0', '-map', '0:a:0?');

  if (hwAccel === 'vaapi') {
    args.push(
      '-vf', 'format=nv12,hwupload',
      '-c:v', 'h264_vaapi',
      '-b:v', bitrate,
      '-maxrate', bitrate,
      '-bufsize', '8M',
      '-g', '60',
    );
  } else if (hwAccel === 'qsv') {
    args.push(
      '-c:v', 'h264_qsv',
      '-b:v', bitrate,
      '-maxrate', bitrate,
      '-bufsize', '8M',
      '-g', '60',
    );
  } else if (hwAccel === 'copy') {
    args.push('-c:v', 'copy');
  } else {
    args.push(
      '-c:v', 'libx264',
      '-preset', 'veryfast',
      '-tune', 'zerolatency',
      '-b:v', bitrate,
      '-maxrate', bitrate,
      '-bufsize', '8M',
      '-pix_fmt', 'yuv420p',
      '-g', '60',
    );
  }

  if (hwAccel === 'copy') {
    args.push('-c:a', 'copy');
  } else {
    args.push('-c:a', 'aac', '-ac', '2', '-ar', '48000', '-b:a', '192k');
  }

  args.push(
    '-f', 'mpegts',
    '-mpegts_flags', '+resend_headers',
    '-muxdelay', '0',
    '-muxpreload', '0',
    'pipe:1',
  );
  return args;
}

export async function registerWithJellyfin({
  jellyfinUrl = DEFAULT_JELLYFIN_URL,
  apiKey,
  publicBaseUrl = `http://127.0.0.1:${DEFAULT_PORT}`,
  fetchImpl = fetch,
}) {
  if (!apiKey) throw new Error('JELLYFIN_API_KEY is required to register with Jellyfin.');
  const base = String(jellyfinUrl).replace(/\/+$/, '');
  const pub = String(publicBaseUrl).replace(/\/+$/, '');
  const m3uUrl = `${pub}/playlist.m3u`;
  const xmltvUrl = `${pub}/guide.xml`;
  const headers = {
    'X-Emby-Token': apiKey,
    'Content-Type': 'application/json',
    Accept: 'application/json',
  };

  const cfgRes = await fetchImpl(`${base}/System/Configuration/livetv`, { headers });
  if (!cfgRes.ok) throw new Error(`Jellyfin Live TV config request failed (HTTP ${cfgRes.status}).`);
  const liveTvCfg = await cfgRes.json();
  const tunerHosts = Array.isArray(liveTvCfg?.TunerHosts) ? liveTvCfg.TunerHosts : [];
  const listingProviders = Array.isArray(liveTvCfg?.ListingProviders) ? liveTvCfg.ListingProviders : [];

  let addedTuner = false;
  if (!tunerHosts.some(t => t && t.Type === 'm3u' && t.Url === m3uUrl)) {
    const res = await fetchImpl(`${base}/LiveTv/TunerHosts`, {
      method: 'POST',
      headers,
      body: JSON.stringify({
        Type: 'm3u',
        Url: m3uUrl,
        FriendlyName: 'ChannelBox',
        EnableStreamLooping: true,
        Source: 'ChannelBox',
        AllowHWTranscoding: true,
        AllowFmp4TranscodingContainer: false,
        TunerCount: 0,
        IgnoreDts: true,
        ReadAtNativeFramerate: false,
      }),
    });
    if (!res.ok) throw new Error(`Failed to add M3U tuner host (HTTP ${res.status}).`);
    addedTuner = true;
  }

  let addedGuide = false;
  if (!listingProviders.some(p => p && p.Type === 'xmltv' && p.Path === xmltvUrl)) {
    const res = await fetchImpl(`${base}/LiveTv/ListingProviders`, {
      method: 'POST',
      headers,
      body: JSON.stringify({
        Type: 'xmltv',
        Path: xmltvUrl,
        EnabledTuners: [],
        EnableAllTuners: true,
        NewsCategories: ['news', 'journalism', 'documentary'],
        SportsCategories: ['sports', 'basketball', 'baseball', 'football'],
        KidsCategories: ['kids', 'family', 'genre', 'children'],
        MovieCategories: ['movie'],
        UserAgent: 'ChannelBox',
      }),
    });
    if (!res.ok) throw new Error(`Failed to add XMLTV guide provider (HTTP ${res.status}).`);
    addedGuide = true;
  }

  let guideRefreshTriggered = false;
  const tasksRes = await fetchImpl(`${base}/ScheduledTasks`, { headers });
  if (tasksRes.ok) {
    const tasks = await tasksRes.json();
    const refreshTask = (Array.isArray(tasks) ? tasks : []).find(
      t => t && (t.Key === 'RefreshGuide' || /refresh guide/i.test(t.Name || ''))
    );
    if (refreshTask?.Id) {
      const runRes = await fetchImpl(`${base}/ScheduledTasks/Running/${refreshTask.Id}`, {
        method: 'POST',
        headers,
      });
      guideRefreshTriggered = runRes.ok;
    }
  }

  return { m3uUrl, xmltvUrl, addedTuner, addedGuide, guideRefreshTriggered };
}

function sendJson(res, status, data) {
  res.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' });
  res.end(JSON.stringify(data));
}

function stopChild(child) {
  if (!child || child.killed) return;
  try { child.kill('SIGTERM'); } catch {}
  const timer = setTimeout(() => {
    try { child.kill('SIGKILL'); } catch {}
  }, 2000);
  timer.unref?.();
}

export function createBridge({
  jellyfinUrl = process.env.JELLYFIN_URL || DEFAULT_JELLYFIN_URL,
  apiKey = process.env.JELLYFIN_API_KEY || '',
  dataDir = process.env.CHANNELBOX_JELLYFIN_DATA || DEFAULT_DATA_DIR,
  publicBaseUrl = process.env.BRIDGE_PUBLIC_URL || '',
  hwAccel = process.env.CHANNELBOX_HWACCEL || 'auto',
  bitrate = process.env.CHANNELBOX_BITRATE || '4M',
  ffmpegPath = process.env.CHANNELBOX_FFMPEG || '',
  fetchImpl = fetch,
  spawnImpl = spawn,
  syncIntervalMs = DEFAULT_SYNC_INTERVAL_MS,
  now = () => Date.now(),
} = {}) {
  const cleanJellyfinUrl = String(jellyfinUrl).replace(/\/+$/, '');
  const stateFile = path.join(dataDir, 'state.json');
  const saved = readJSON(stateFile, {});
  const scheduler = new Scheduler(saved.schedule || {}, now);
  const itemsById = new Map();
  for (const item of saved.items || []) {
    if (item?.id) itemsById.set(item.id, item);
  }
  const resolvedFfmpeg = detectFfmpeg(ffmpegPath);
  const resolvedHwAccel = detectHwAccel(hwAccel);
  let lastSyncAt = saved.lastSyncAt || null;
  let lastSyncError = '';
  let syncPromise = null;
  let syncTimer = null;
  let closing = false;
  const activeChildren = new Set();

  function save() {
    fs.mkdirSync(dataDir, { recursive: true });
    writeJSON(stateFile, {
      version: 1,
      lastSyncAt,
      schedule: { ...scheduler.data, pool: [] },
      items: [...itemsById.values()],
    });
  }

  async function syncLibrary() {
    if (syncPromise) return syncPromise;
    syncPromise = (async () => {
      if (!apiKey) throw new Error('JELLYFIN_API_KEY is not configured.');
      const url = `${cleanJellyfinUrl}/Items?Recursive=true&IncludeItemTypes=Movie,Episode&Fields=Path,RunTimeTicks,SeriesName,ParentIndexNumber,IndexNumber,ProductionYear,Overview`;
      const res = await fetchImpl(url, {
        headers: { 'X-Emby-Token': apiKey, Accept: 'application/json' },
      });
      if (!res.ok) throw new Error(`Jellyfin /Items request failed (HTTP ${res.status}).`);
      const payload = await res.json();
      const rawItems = Array.isArray(payload?.Items) ? payload.Items : [];
      const entries = [];
      const nextMap = new Map();
      for (const raw of rawItems) {
        const entry = jellyfinItemToPoolEntry(raw);
        if (!entry) continue;
        entries.push(entry);
        nextMap.set(entry.id, entry);
      }
      itemsById.clear();
      for (const [k, v] of nextMap) itemsById.set(k, v);
      scheduler.setPool(entries);
      lastSyncAt = now();
      lastSyncError = '';
      save();
      return { indexedCount: entries.length };
    })().catch(err => {
      lastSyncError = err.message || String(err);
      throw err;
    }).finally(() => {
      syncPromise = null;
    });
    return syncPromise;
  }

  function baseUrlFor(req) {
    if (publicBaseUrl) return String(publicBaseUrl).replace(/\/+$/, '');
    const host = req.headers.host || `127.0.0.1:${DEFAULT_PORT}`;
    return `http://${host}`;
  }

  function streamChannel(req, res, channel) {
    const first = scheduler.peek(channel, now());
    if (!first || first.kind !== 'video' || !itemsById.has(first.id)) {
      sendJson(res, 503, { error: `Channel ${channel} has no playable media indexed.` });
      return;
    }

    res.writeHead(200, {
      'Content-Type': 'video/mp2t',
      'Cache-Control': 'no-store',
      Connection: 'keep-alive',
    });

    let disconnected = false;
    let currentChild = null;
    activeChildren.add(res);

    const cleanup = () => {
      if (disconnected) return;
      disconnected = true;
      activeChildren.delete(res);
      if (currentChild) {
        activeChildren.delete(currentChild);
        stopChild(currentChild);
        currentChild = null;
      }
    };

    req.once?.('close', cleanup);
    res.once?.('close', cleanup);
    res.once?.('error', cleanup);

    const playNext = () => {
      if (disconnected || closing || res.writableEnded || res.destroyed) {
        cleanup();
        return;
      }
      const slot = scheduler.peek(channel, now());
      const item = slot?.kind === 'video' ? itemsById.get(slot.id) : null;
      if (!item) {
        cleanup();
        res.end();
        return;
      }
      const args = buildFfmpegArgs({
        filePath: item.path,
        offsetSec: slot.position || 0,
        hwAccel: resolvedHwAccel,
        bitrate,
      });
      const child = spawnImpl(resolvedFfmpeg, args, {
        stdio: ['ignore', 'pipe', 'pipe'],
      });
      currentChild = child;
      activeChildren.add(child);

      child.stderr?.on('data', () => {});
      child.stdout?.on('data', chunk => {
        if (!disconnected && !res.writableEnded && !res.destroyed) {
          res.write(chunk);
        }
      });
      child.once('error', () => {
        activeChildren.delete(child);
        if (currentChild === child) currentChild = null;
        cleanup();
        if (!res.writableEnded) res.end();
      });
      child.once('exit', code => {
        activeChildren.delete(child);
        if (currentChild === child) currentChild = null;
        if (disconnected || closing) return;
        if (code === 0) {
          playNext();
        } else {
          // Brief backoff on unexpected encoder error before advancing to live clock
          setTimeout(playNext, 500).unref?.();
        }
      });
    };

    playNext();
  }

  const server = http.createServer(async (req, res) => {
    try {
      const url = new URL(req.url || '/', `http://${req.headers.host || '127.0.0.1'}`);
      const endpoint = url.pathname;

      if (req.method === 'GET' && endpoint === '/health') {
        const activeStreams = [...activeChildren].filter(x => typeof x.writeHead === 'function' || x.writableEnded === false).length;
        sendJson(res, 200, {
          ok: true,
          application: 'channelbox-jellyfin',
          version: BRIDGE_VERSION,
          jellyfinUrl: cleanJellyfinUrl,
          indexedCount: itemsById.size,
          channelsCount: activeChannels().length,
          activeStreams,
          hwAccel: resolvedHwAccel,
          ffmpegPath: resolvedFfmpeg,
          lastSyncAt,
          lastSyncError,
        });
        return;
      }

      if (req.method === 'GET' && endpoint === '/playlist.m3u') {
        const body = buildM3u({ baseUrl: baseUrlFor(req) });
        res.writeHead(200, { 'Content-Type': 'audio/x-mpegurl; charset=utf-8', 'Cache-Control': 'no-store' });
        res.end(body);
        return;
      }

      if (req.method === 'GET' && endpoint === '/guide.xml') {
        const body = buildXmltv({ scheduler, itemsById, now: now() });
        res.writeHead(200, { 'Content-Type': 'application/xml; charset=utf-8', 'Cache-Control': 'no-store' });
        res.end(body);
        return;
      }

      const streamMatch = req.method === 'GET' && endpoint.match(/^\/stream\/(\d{1,3})$/);
      if (streamMatch) {
        const ch = Number.parseInt(streamMatch[1], 10);
        if (ch < 1 || ch > CHANNEL_COUNT || ch === GUIDE_CHANNEL) {
          sendJson(res, 404, { error: 'Unknown channel.' });
          return;
        }
        streamChannel(req, res, ch);
        return;
      }

      if (req.method === 'POST' && endpoint === '/sync') {
        const result = await syncLibrary();
        sendJson(res, 200, { ok: true, ...result });
        return;
      }

      if (req.method === 'POST' && endpoint === '/reset') {
        scheduler.reset(now());
        save();
        sendJson(res, 200, { ok: true, seed: scheduler.data.seed });
        return;
      }

      if (req.method === 'POST' && endpoint === '/register') {
        const result = await registerWithJellyfin({
          jellyfinUrl: cleanJellyfinUrl,
          apiKey,
          publicBaseUrl: baseUrlFor(req),
          fetchImpl,
        });
        sendJson(res, 200, { ok: true, ...result });
        return;
      }

      sendJson(res, 404, { error: 'Not found.' });
    } catch (err) {
      if (!res.headersSent) {
        sendJson(res, 500, { error: err.message || String(err) });
      } else {
        res.end();
      }
    }
  });

  function startTimers() {
    if (syncTimer || !syncIntervalMs) return;
    syncTimer = setInterval(() => {
      if (!closing) void syncLibrary().catch(() => {});
    }, syncIntervalMs);
    syncTimer.unref?.();
  }

  async function close() {
    closing = true;
    clearInterval(syncTimer);
    syncTimer = null;
    for (const handle of activeChildren) {
      if (typeof handle.kill === 'function') stopChild(handle);
      else if (typeof handle.end === 'function') handle.end();
    }
    activeChildren.clear();
    server.closeAllConnections?.();
    await new Promise(resolve => server.close(resolve));
  }

  return { server, scheduler, itemsById, syncLibrary, startTimers, close, hwAccel: resolvedHwAccel, ffmpegPath: resolvedFfmpeg };
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const jellyfinUrl = process.env.JELLYFIN_URL || DEFAULT_JELLYFIN_URL;
  const apiKey = process.env.JELLYFIN_API_KEY || '';
  const port = Number(process.env.BRIDGE_PORT || DEFAULT_PORT);
  const host = process.env.BRIDGE_HOST || '0.0.0.0';
  const publicBaseUrl = process.env.BRIDGE_PUBLIC_URL || `http://127.0.0.1:${port}`;

  if (process.argv.includes('--register')) {
    registerWithJellyfin({ jellyfinUrl, apiKey, publicBaseUrl })
      .then(res => { console.log(JSON.stringify({ ok: true, ...res })); })
      .catch(err => { console.error(err.message || err); process.exit(1); });
  } else {
    const bridge = createBridge({ jellyfinUrl, apiKey, publicBaseUrl });
    const stop = async () => {
      await bridge.close();
      process.exit(0);
    };
    process.on('SIGINT', () => void stop());
    process.on('SIGTERM', () => void stop());

    bridge.server.listen(port, host, async () => {
      console.log(`ChannelBox Jellyfin bridge v${BRIDGE_VERSION} listening on http://${host}:${port} (hwaccel=${bridge.hwAccel}, ffmpeg=${bridge.ffmpegPath})`);
      try {
        const res = await bridge.syncLibrary();
        console.log(`Indexed ${res.indexedCount} items from ${jellyfinUrl}`);
      } catch (err) {
        console.error(`Initial Jellyfin sync failed: ${err.message || err}`);
      }
      bridge.startTimers();
    });
  }
}
