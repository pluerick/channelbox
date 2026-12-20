import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { EventEmitter } from 'node:events';
import { PassThrough, Readable } from 'node:stream';
import {
  buildFfmpegArgs,
  createBridge,
  jellyfinItemToPoolEntry,
  registerWithJellyfin,
} from '../../jellyfin/bridge.mjs';

function invoke(bridge, endpoint, { method = 'GET', headers = {}, emitCloseAfter } = {}) {
  return new Promise(resolve => {
    const req = Readable.from([]);
    Object.assign(req, {
      method,
      url: endpoint,
      headers: { host: '127.0.0.1:8785', ...headers },
    });
    const res = new EventEmitter();
    const resHeaders = new Map();
    const chunks = [];
    res.headersSent = false;
    res.writableEnded = false;
    res.destroyed = false;
    res.writeHead = (code, hdrs = {}) => {
      res.statusCode = code;
      res.headersSent = true;
      for (const [k, v] of Object.entries(hdrs)) resHeaders.set(k.toLowerCase(), v);
    };
    res.write = chunk => {
      chunks.push(Buffer.from(chunk));
      if (emitCloseAfter && chunks.length >= emitCloseAfter) {
        res.destroyed = true;
        req.emit('close');
        res.emit('close');
        resolve({ status: res.statusCode || 200, headers: resHeaders, buffer: Buffer.concat(chunks) });
      }
      return true;
    };
    res.end = (value = '') => {
      if (value) chunks.push(Buffer.from(value));
      res.writableEnded = true;
      const buf = Buffer.concat(chunks);
      resolve({
        status: res.statusCode || 200,
        headers: resHeaders,
        buffer: buf,
        text: () => buf.toString('utf8'),
        json: () => JSON.parse(buf.toString('utf8')),
      });
    };
    bridge.server.emit('request', req, res);
  });
}

test('jellyfinItemToPoolEntry converts Movies and Episodes regardless of codec and skips invalid entries', () => {
  const ep = jellyfinItemToPoolEntry({
    Id: 'ep-1',
    Type: 'Episode',
    Name: 'Give Me a Ring Sometime',
    SeriesName: 'Cheers',
    ParentIndexNumber: 1,
    IndexNumber: 1,
    Path: '/media/tv/Cheers/S01E01.hevc.mkv',
    RunTimeTicks: 1440 * 10_000_000,
    Overview: 'Sam & Diane meet <at the bar>.',
  });
  assert.equal(ep.id, 'ep-1');
  assert.equal(ep.duration, 1440);
  assert.equal(ep.metadata.show, 'Cheers');
  assert.equal(ep.metadata.season, 1);
  assert.equal(ep.metadata.episode, 1);

  const movie = jellyfinItemToPoolEntry({
    Id: 'mv-1',
    Type: 'Movie',
    Name: 'Heat',
    ProductionYear: 1995,
    Path: '/media/movies/Heat (1995).av1.mkv',
    RunTimeTicks: 10200 * 10_000_000,
  });
  assert.equal(movie.metadata.show, '');
  assert.equal(movie.metadata.year, '1995');

  assert.equal(jellyfinItemToPoolEntry({ Id: 'bad-1', Path: '', RunTimeTicks: 100 * 10_000_000 }), null);
  assert.equal(jellyfinItemToPoolEntry({ Id: 'bad-2', Path: '/a.mkv', RunTimeTicks: 0 }), null);
});

test('buildFfmpegArgs emits hardware VAAPI, QSV, copy, and software MPEG-TS command lines', () => {
  const vaapi = buildFfmpegArgs({ filePath: '/media/a.mkv', offsetSec: 42.5, hwAccel: 'vaapi' });
  assert.ok(vaapi.includes('-vaapi_device'));
  assert.ok(vaapi.includes('h264_vaapi'));
  assert.equal(vaapi[vaapi.indexOf('-ss') + 1], '42.500');
  assert.ok(vaapi.indexOf('-ss') < vaapi.indexOf('-i'));

  const qsv = buildFfmpegArgs({ filePath: '/media/a.mkv', offsetSec: 0, hwAccel: 'qsv' });
  assert.ok(qsv.includes('h264_qsv'));

  const sw = buildFfmpegArgs({ filePath: '/media/a.mkv', offsetSec: 12, hwAccel: 'software' });
  assert.ok(sw.includes('libx264'));
  assert.ok(sw.includes('aac'));

  const copy = buildFfmpegArgs({ filePath: '/media/a.mkv', offsetSec: 0, hwAccel: 'copy' });
  assert.ok(copy.includes('copy'));
});

test('createBridge syncs Jellyfin library, persists schedule, serves M3U/XMLTV/health, resets, and kills ffmpeg on disconnect', async t => {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'channelbox-jf-'));
  t.after(async () => { await fs.rm(dir, { recursive: true, force: true }); });

  const sampleItems = [
    {
      Id: 'ep-1', Type: 'Episode', SeriesName: 'Cheers', Name: 'Sam & Diane',
      ParentIndexNumber: 1, IndexNumber: 1, Path: '/media/tv/Cheers/S01E01.mkv',
      RunTimeTicks: 1500 * 10_000_000, Overview: 'Pilot <episode>',
    },
    {
      Id: 'mv-1', Type: 'Movie', Name: 'The Sting', ProductionYear: 1973,
      Path: '/media/movies/The.Sting.1973.mkv', RunTimeTicks: 7740 * 10_000_000,
    },
  ];
  const fetchImpl = async () => ({
    ok: true,
    status: 200,
    json: async () => ({ Items: sampleItems }),
  });

  const spawned = [];
  const spawnImpl = (bin, args) => {
    const child = new EventEmitter();
    child.stdout = new PassThrough();
    child.stderr = new PassThrough();
    child.killed = false;
    child.killSignals = [];
    child.kill = sig => {
      child.killSignals.push(sig);
      child.killed = true;
    };
    spawned.push({ bin, args, child });
    setImmediate(() => child.stdout.write(Buffer.from('MPEG-TS-CHUNK')));
    return child;
  };

  const bridge = createBridge({
    jellyfinUrl: 'http://127.0.0.1:8096',
    apiKey: 'secret-key',
    dataDir: dir,
    publicBaseUrl: 'http://127.0.0.1:8785',
    hwAccel: 'software',
    ffmpegPath: '/usr/bin/ffmpeg',
    fetchImpl,
    spawnImpl,
  });
  await bridge.syncLibrary();
  const initialSeed = bridge.scheduler.data.seed;

  const health = (await invoke(bridge, '/health')).json();
  assert.equal(health.ok, true);
  assert.equal(health.indexedCount, 2);
  assert.equal(health.channelsCount, 199);

  const m3u = (await invoke(bridge, '/playlist.m3u')).text();
  assert.ok(m3u.startsWith('#EXTM3U'));
  assert.ok(m3u.includes('http://127.0.0.1:8785/stream/1'));
  assert.ok(!m3u.includes('/stream/42\n'));

  const xml = (await invoke(bridge, '/guide.xml')).text();
  assert.ok(xml.includes('<tv generator-info-name="ChannelBox">'));
  assert.ok(xml.includes('<channel id="channelbox-001">'));
  assert.ok(xml.includes('Sam &amp; Diane'));
  assert.ok(xml.includes('Pilot &lt;episode&gt;'));

  const streamRes = await invoke(bridge, '/stream/1', { emitCloseAfter: 1 });
  assert.equal(streamRes.status, 200);
  assert.equal(streamRes.buffer.toString('utf8'), 'MPEG-TS-CHUNK');
  assert.equal(spawned.length, 1);
  assert.ok(spawned[0].args.includes('-ss'));
  assert.ok(spawned[0].child.killed, 'ffmpeg child must terminate when client disconnects');

  const resetRes = (await invoke(bridge, '/reset', { method: 'POST' })).json();
  assert.equal(resetRes.ok, true);
  assert.notEqual(resetRes.seed, initialSeed);
  await bridge.close();

  // Restart loads persisted seed from state.json
  const bridge2 = createBridge({ jellyfinUrl: 'http://127.0.0.1:8096', apiKey: 'secret-key', dataDir: dir });
  assert.equal(bridge2.scheduler.data.seed, resetRes.seed);
  await bridge2.close();
});

test('registerWithJellyfin adds tuner and XMLTV guide without duplicates and triggers guide refresh', async () => {
  const calls = [];
  const cfg = { TunerHosts: [], ListingProviders: [] };
  const fetchImpl = async (url, opts = {}) => {
    calls.push({ url, method: opts.method || 'GET', body: opts.body ? JSON.parse(opts.body) : null });
    if (url.endsWith('/System/Configuration/livetv')) {
      return { ok: true, status: 200, json: async () => cfg };
    }
    if (url.endsWith('/LiveTv/TunerHosts') && opts.method === 'POST') {
      cfg.TunerHosts.push(JSON.parse(opts.body));
      return { ok: true, status: 200, json: async () => ({}) };
    }
    if (url.endsWith('/LiveTv/ListingProviders') && opts.method === 'POST') {
      cfg.ListingProviders.push(JSON.parse(opts.body));
      return { ok: true, status: 200, json: async () => ({}) };
    }
    if (url.endsWith('/ScheduledTasks')) {
      return { ok: true, status: 200, json: async () => [{ Id: 'task-123', Key: 'RefreshGuide', Name: 'Refresh Guide' }] };
    }
    if (url.endsWith('/ScheduledTasks/Running/task-123')) {
      return { ok: true, status: 204, json: async () => ({}) };
    }
    throw new Error(`Unexpected URL: ${url}`);
  };

  const first = await registerWithJellyfin({
    jellyfinUrl: 'http://127.0.0.1:8096',
    apiKey: 'secret',
    publicBaseUrl: 'http://127.0.0.1:8785',
    fetchImpl,
  });
  assert.equal(first.addedTuner, true);
  assert.equal(first.addedGuide, true);
  assert.equal(first.guideRefreshTriggered, true);

  const second = await registerWithJellyfin({
    jellyfinUrl: 'http://127.0.0.1:8096',
    apiKey: 'secret',
    publicBaseUrl: 'http://127.0.0.1:8785',
    fetchImpl,
  });
  assert.equal(second.addedTuner, false);
  assert.equal(second.addedGuide, false);
  assert.equal(cfg.TunerHosts.length, 1);
  assert.equal(cfg.ListingProviders.length, 1);
});
