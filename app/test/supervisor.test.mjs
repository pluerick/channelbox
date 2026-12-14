import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import { fileURLToPath } from 'node:url';
import { fork } from 'node:child_process';
import { EventEmitter } from 'node:events';
import { Supervisor, logLine } from '../src/supervisor.mjs';

async function directory(t) {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), 'channelbox-supervisor-'));
  t.after(async () => {
    assert.ok(path.resolve(root).startsWith(path.resolve(os.tmpdir()) + path.sep));
    await fs.rm(root, { recursive: true, force: true });
  });
  return root;
}

test('supervision restarts a real crashed Node child and stops the replacement cleanly', { timeout: 10000 }, async t => {
  const root = await directory(t), lines = []; let launches = 0, replacement;
  let ready;
  const started = new Promise(resolve => { ready = resolve; });
  const supervisor = new Supervisor(root, { minimumDelay: 10, maximumDelay: 30, log: line => lines.push(line),
    spawnChild(module, args, options) {
      const child = fork(fileURLToPath(new URL('./fixtures/supervised-child.mjs', import.meta.url)), [String(launches++)], options);
      child.on('message', message => { if (message.ready) { replacement = child; ready(); } }); return child;
    } });
  t.after(() => supervisor.stop());
  assert.equal(supervisor.acquire(), true); supervisor.start();
  await started; assert.equal(launches, 2); assert.ok(lines.some(line => /exited \(23\)/.test(line)));
  assert.ok(lines.some(line => /Restarting/.test(line)));
  await supervisor.stop();
  assert.equal(replacement.exitCode, 0); assert.equal(supervisor.child, null); assert.equal(supervisor.timer, null);
  const metadata = JSON.parse(await fs.readFile(supervisor.metadata, 'utf8'));
  assert.equal(metadata.childPid, null); assert.equal(metadata.stopping, true);
  await assert.rejects(fs.access(supervisor.lock));
});

test('the supervisor refuses duplicate launches and does not restart a port conflict', async t => {
  const root = await directory(t); let child, launched = 0;
  const supervisor = new Supervisor(root, { log: () => {}, spawnChild() { launched++; child = new EventEmitter(); child.pid = 98765; return child; } });
  assert.equal(supervisor.acquire(), true);
  assert.equal(new Supervisor(root, { log: () => {} }).acquire(), false);
  supervisor.start(); child.emit('exit', 98);
  assert.equal(supervisor.stopping, true); assert.equal(supervisor.timer, null); assert.equal(launched, 1);
});

test('persistent logs redact authenticated stream URLs and pairing codes', async t => {
  const dir = await directory(t);
  logLine(dir, 'Pairing code: A1B2C3D4');
  logLine(dir, 'Failed http://channelbox:stream-secret@127.0.0.1:3000/movie.mkv');
  const text = await fs.readFile(path.join(dir, 'channelbox.log'), 'utf8');
  assert.ok(!text.includes('A1B2C3D4')); assert.ok(!text.includes('stream-secret')); assert.match(text, /redacted/);
});
