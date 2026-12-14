import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { EventEmitter } from 'node:events';
import { PassThrough } from 'node:stream';
import { smbSource, validatePassword } from '../src/network-source.mjs';
import { CredentialVault } from '../src/secrets.mjs';
import { NetworkShares, rcloneConfigPath, diagnosticText, connectionError } from '../src/network.mjs';
import { Library } from '../src/library.mjs';

async function directory(t) {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'channelbox-credentials-'));
  t.after(async () => { const resolved = path.resolve(dir); assert.ok(resolved.startsWith(path.resolve(os.tmpdir()) + path.sep)); await fs.rm(resolved, { recursive: true, force: true }); });
  return dir;
}

test('UNC addresses and domain logins become portable SMB sources without embedded credentials', () => {
  const source = smbSource('\\\\NAS\\Media\\Kids & Family\\100% #fun', 'HOME\\Rick');
  assert.equal(source.path, 'smb://nas/Media/Kids%20%26%20Family/100%25%20%23fun');
  assert.deepEqual(source.connection, { host: 'nas', port: 445, share: 'Media', folder: 'Kids & Family/100% #fun' });
  assert.equal(source.username, 'Rick'); assert.equal(source.domain, 'HOME');
  assert.equal(smbSource('smb://nas:1445/media/TV', 'rick@example.com').connection.port, 1445);
  assert.equal(validatePassword('  p@ss,\\"$()  '), '  p@ss,\\"$()  ');
  for (const invalid of ['smb://rick:secret@nas/media', 'smb://nas/media/../private', 'smb://nas/media/%2e%2e/private', 'smb://nas/media/%2fprivate']) assert.throws(() => smbSource(invalid, 'rick'));
  assert.throws(() => validatePassword('first\nsecond'));
});

test('Linux vault encrypts passwords, restores them, binds entries to sources, and removes them', async t => {
  const dir = await directory(t), vault = new CredentialVault(dir, { platform: 'linux' });
  const password = '  exact !@#$%^&*() é 密碼  ';
  await vault.set('source-a', password);
  assert.ok(vault.has('source-a')); assert.equal(await vault.get('source-a'), password);
  const stored = await fs.readFile(vault.file, 'utf8'); assert.ok(!stored.includes(password)); assert.ok(!stored.includes('exact'));
  const restored = new CredentialVault(dir, { platform: 'linux' }); assert.equal(await restored.get('source-a'), password);
  restored.entries['source-b'] = restored.entries['source-a']; await assert.rejects(restored.get('source-b'), /cannot be unlocked/);
  vault.remove('source-a'); assert.equal(vault.has('source-a'), false); await assert.rejects(vault.get('source-a'), /No password/);
});

test('Windows vault uses current-user DPAPI and persists only encrypted bytes', { skip: process.platform !== 'win32' }, async t => {
  const dir = await directory(t), vault = new CredentialVault(dir);
  const password = 'exact-windows-秘密-$()!  ';
  await vault.set('windows-source', password);
  assert.equal(await new CredentialVault(dir).get('windows-source'), password);
  assert.ok(!(await fs.readFile(vault.file, 'utf8')).includes(password));
  assert.equal(vault.entries['windows-source'].format, 'dpapi');
});

function fakeHelper({ failList = false, failureDetail = 'STATUS_LOGON_FAILURE password SECRET-THAT-MUST-NOT-LEAK' } = {}) {
  const calls = [];
  function spawnProcess(command, args, options) {
    const child = new EventEmitter(); child.stdout = new PassThrough(); child.stderr = new PassThrough(); child.stdin = new PassThrough();
    const call = { command, args, options, child, input: '' }; calls.push(call);
    child.stdin.on('data', chunk => { call.input += chunk; });
    child.kill = () => { child.killed = true; queueMicrotask(() => child.emit('close', 1)); return true; };
    if (args[0] === 'serve') queueMicrotask(() => child.stderr.write('Serving HTTP on [http://127.0.0.1:39876/]\n'));
    else child.stdin.on('finish', () => queueMicrotask(() => {
      if (args[0] === 'obscure') child.stdout.write('OBSCURED-PASSWORD\n');
      else if (failList) child.stderr.write(failureDetail);
      else child.stdout.write(JSON.stringify([{ Path: 'Movie 100% #1.mkv', Size: 1234, ModTime: '2026-12-05T00:00:00Z', IsDir: false }]));
      child.emit('close', failList && args[0] === 'lsjson' ? 1 : 0);
    }));
    return child;
  }
  return { calls, spawnProcess };
}

test('SMB uses explicit per-source credentials without Windows logins, rclone config, or passwords in arguments', async t => {
  const fake = fakeHelper(), vault = { get: async () => ' exact-$password! ' };
  const network = new NetworkShares('.', vault, { ...fake, tool: () => 'rclone' }); t.after(() => network.close());
  const source = { ...smbSource('smb://nas/media/TV', 'HOME\\rick'), id: 'a' };
  const entries = await network.list(source);
  assert.equal(entries.length, 1);
  assert.equal(fake.calls[0].input, ' exact-$password! \n');
  const listing = fake.calls.find(call => call.args[0] === 'lsjson');
  assert.equal(listing.options.env.RCLONE_CONFIG_CHANNELBOX_USER, 'rick');
  assert.equal(listing.options.env.RCLONE_CONFIG_CHANNELBOX_DOMAIN, 'HOME');
  assert.equal(listing.options.env.RCLONE_CONFIG_CHANNELBOX_PASS, 'OBSCURED-PASSWORD');
  assert.equal(listing.options.env.RCLONE_CONFIG_CHANNELBOX_USE_KERBEROS, 'false');
  assert.equal(listing.options.env.RCLONE_CONFIG_CHANNELBOX_IDLE_TIMEOUT, '30s');
  assert.equal(listing.options.env.RCLONE_CONFIG, rcloneConfigPath());
  assert.ok(!JSON.stringify(fake.calls.map(call => call.args)).includes('password!'));
  const url = await network.playbackURL(source, 'Movie 100% #1.mkv');
  assert.match(url, /^http:\/\/channelbox:[a-f0-9]{64}@127\.0\.0\.1:39876\/Movie%20100%25%20%231\.mkv$/);
  assert.ok(!url.includes('rick')); assert.ok(!url.includes('password!'));
  assert.equal(await network.playbackURL(source, 'Movie 100% #1.mkv'), url);
  assert.equal(fake.calls.filter(call => call.args[0] === 'serve').length, 1);
  const serving = fake.calls.find(call => call.args[0] === 'serve'); assert.ok(serving.args.includes('--read-only'));
  assert.ok(serving.args.includes('--retries')); assert.ok(serving.args.includes('--low-level-retries'));
  const other = { ...source, id: 'b', username: 'different-user' };
  await network.playbackURL(other, 'another.mkv');
  assert.equal(fake.calls.filter(call => call.args[0] === 'serve').length, 2);
  await network.disconnect(source.id); assert.equal(serving.child.killed, true);
  await assert.rejects(network.playbackURL(source, '../private.mkv'), /Invalid video path/);
});

test('login errors and missing-helper errors are useful and redact credentials from helper output', async t => {
  const fake = fakeHelper({ failList: true });
  const network = new NetworkShares('.', { get: async () => '' }, { ...fake, tool: () => 'rclone' }); t.after(() => network.close());
  const source = { ...smbSource('smb://nas/media', 'guest'), id: 'a' };
  await assert.rejects(network.test(source, ''), error => /Login rejected/.test(error.message) && !error.message.includes('SECRET'));
  const missing = new NetworkShares('.', {}, { tool: () => null });
  await assert.rejects(missing.test(source, 'x'), /SMB support is missing/);
});

test('rclone receives its documented Windows NUL config value and reports config errors accurately', async t => {
  assert.equal(rcloneConfigPath('win32'), 'NUL');
  assert.equal(rcloneConfigPath('linux'), '/dev/null');
  const detail = 'CRITICAL: --config: Failed to set "\\\\.\\nul" as config path: path consists entirely of separators';
  const fake = fakeHelper({ failList: true, failureDetail: detail });
  const network = new NetworkShares('.', { get: async () => '' }, { ...fake, tool: () => 'rclone' }); t.after(() => network.close());
  await assert.rejects(network.test({ ...smbSource('smb://nas/Media', 'channelbox'), id: 'a' }, ''), error => {
    assert.match(error.message, /could not load its configuration/);
    assert.match(error.message, /path consists entirely of separators/);
    assert.ok(!error.message.includes('Check the username'));
    return true;
  });
});

test('helper diagnostics preserve the cause while redacting passwords, encoded values, and stream credentials', () => {
  const password = 'p@ss/with spaces!';
  const error = connectionError(`backend failed: STATUS_LOGON_FAILURE; supplied=${password}; encoded=${encodeURIComponent(password)}; RCLONE_CONFIG_CHANNELBOX_PASS=obscured-value; http://channelbox:stream-secret@127.0.0.1:1234/file.mkv`, [password, 'obscured-value', 'stream-secret']);
  assert.match(error.message, /STATUS_LOGON_FAILURE/);
  for (const secret of [password, encodeURIComponent(password), 'obscured-value', 'stream-secret']) assert.ok(!error.message.includes(secret));
  assert.match(error.message, /\[redacted\]/);
  assert.ok(diagnosticText('x'.repeat(5000)).length <= 1500);
});

test('network scanning indexes portable paths, preserves approvals, and retains offline files for retry', async () => {
  const source = { ...smbSource('smb://nas/media/TV', 'rick'), id: 'source', enabled: true, approved: true };
  let offline = false, probes = 0;
  const network = { list: async () => { if (offline) throw new Error('Cannot reach the SMB server.'); return [
    { Path: 'Season 1/One.mkv', Size: 100, ModTime: '2026-12-05T00:00:00Z' },
    { Path: '../Secret.mkv', Size: 10 }, { Path: 'readme.txt', Size: 12 }
  ]; }, playbackURL: async () => 'http://internal-stream/' };
  const library = new Library({ sources: [source] }, 'ffprobe', () => {}, network, async () => { probes++; return { duration: 120,codec:'h264', codec: 'h264' }; });
  await library.scan(); assert.equal(library.items.length, 1); assert.equal(probes, 1);
  assert.equal(library.items[0].path, 'smb://nas/media/TV/Season%201/One.mkv');
  assert.equal(library.items[0].remotePath, 'Season 1/One.mkv');
  library.items[0].approval = false; await library.scan(); assert.equal(probes, 1); assert.equal(library.pool().length, 0);
  offline = true; await library.scan(); assert.equal(source.online, false); assert.equal(library.items.length, 1);
  assert.equal(library.items[0].online, false); assert.equal(library.items[0].approval, false);
  offline = false; await library.scan(); assert.equal(source.online, true); assert.equal(library.items[0].online, true);
});

test('NetworkShares.healthy returns true only for 2xx/3xx and false for 500 or transport error', async t => {
  let statusCode = 200, fail = false;
  const fake = fakeHelper();
  const httpRequest = (opts, cb) => {
    const req = new EventEmitter();
    req.destroy = () => {};
    req.end = () => queueMicrotask(() => {
      if (fail) { req.emit('error', new Error('ECONNREFUSED')); return; }
      const res = new EventEmitter();
      res.statusCode = statusCode;
      res.resume = () => {};
      cb(res);
    });
    return req;
  };
  const network = new NetworkShares('.', { get: async () => '' }, { ...fake, tool: () => 'rclone', httpRequest });
  t.after(() => network.close());
  const source = { ...smbSource('smb://nas/media/TV', 'rick'), id: 'h' };
  await network.playbackURL(source, 'clip.mp4');
  assert.equal(await network.healthy('h'), true);
  statusCode = 500;
  assert.equal(await network.healthy('h'), false);
  statusCode = 200; fail = true;
  assert.equal(await network.healthy('h'), false);
});

test('NetworkShares prefers read-only CIFS mount when helper succeeds and falls back to rclone when it fails', async t => {
  let failMount = false;
  const helperCalls = [], rcloneCalls = [];
  function spawnProcess(command, args, options) {
    const child = new EventEmitter();
    child.stdout = new PassThrough();
    child.stderr = new PassThrough();
    child.stdin = new PassThrough();
    let input = '';
    child.stdin.on('data', chunk => { input += chunk; });
    child.kill = () => { child.killed = true; queueMicrotask(() => child.emit('close', 1)); return true; };
    if (command === 'sudo') {
      child.stdin.on('finish', () => queueMicrotask(() => {
        const req = JSON.parse(input);
        helperCalls.push(req);
        if (req.action === 'mount' && failMount) {
          child.stdout.write(JSON.stringify({ ok: false, error: 'mount denied' }));
          child.emit('close', 1);
          return;
        }
        child.stdout.write(JSON.stringify({ ok: true, mount: `/media/channelbox-smb/${req.id}` }));
        child.emit('close', 0);
      }));
    } else {
      rcloneCalls.push(args);
      if (args[0] === 'serve') queueMicrotask(() => child.stderr.write('Serving HTTP on [http://127.0.0.1:41234/]\n'));
      else child.stdin.on('finish', () => queueMicrotask(() => { child.stdout.write('OBSCURED\n'); child.emit('close', 0); }));
    }
    return child;
  }
  const network = new NetworkShares('.', { get: async () => 'pw' }, {
    spawnProcess,
    tool: () => 'rclone',
    cifsHelper: '/opt/channelbox/pi/smb-helper.py',
  });
  t.after(() => network.close());
  const source = { ...smbSource('smb://nas/Media/TV', 'rick'), id: '0123456789abcdef' };
  const localFile = await network.playbackURL(source, 'Show/Ep 01.mp4');
  assert.equal(localFile, '/media/channelbox-smb/0123456789abcdef/TV/Show/Ep 01.mp4');
  assert.equal(rcloneCalls.length, 0);
  assert.equal(helperCalls[0].action, 'mount');
  await network.disconnect(source.id);
  assert.equal(helperCalls.at(-1).action, 'unmount');

  failMount = true;
  const fallback = await network.playbackURL(source, 'Show/Ep 01.mp4');
  assert.match(fallback, /^http:\/\/channelbox:[a-f0-9]{64}@127\.0\.0\.1:41234\/Show\/Ep%2001\.mp4$/);
});
