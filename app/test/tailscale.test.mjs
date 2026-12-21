import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { createApp } from '../src/server.mjs';

async function withServer(options, fn) {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'cb-tailscale-'));
  const app = createApp({ dataDir: dir, simulate: true, ...options });
  await new Promise(resolve => app.server.listen(0, '127.0.0.1', resolve));
  const { port } = app.server.address();
  const base = `http://127.0.0.1:${port}`;
  try {
    await fn(base, app);
  } finally {
    await app.close();
    await fs.rm(dir, { recursive: true, force: true });
  }
}

test('tailscale endpoints report unsupported on non-Pi hosts', async () => {
  await withServer({ remote: false }, async base => {
    const res = await fetch(`${base}/api/tailscale`);
    assert.equal(res.status, 200);
    const body = await res.json();
    assert.equal(body.supported, false);
    assert.equal(body.state, 'unsupported');

    const post = await fetch(`${base}/api/tailscale/connect`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({}),
    });
    assert.equal(post.status, 400);
  });
});

test('tailscale endpoints forward status, browser connect, auth key connect, and disconnect', async () => {
  const seen = [];
  const fakeTailscale = async payload => {
    seen.push(payload);
    if (payload.action === 'status') {
      return { ok: true, supported: true, installed: true, state: 'NeedsLogin', connected: false, ip: '', hostname: 'channelbox-test', dnsName: '', tailnet: '', authUrl: '', version: '1.106.6' };
    }
    if (payload.action === 'connect' && !payload.authKey) {
      return { ok: true, supported: true, installed: true, state: 'NeedsLogin', connected: false, ip: '', hostname: 'channelbox-test', dnsName: '', tailnet: '', authUrl: 'https://login.tailscale.com/a/test', version: '1.106.6' };
    }
    if (payload.action === 'connect' && payload.authKey) {
      return { ok: true, supported: true, installed: true, state: 'Running', connected: true, ip: '100.64.1.2', hostname: 'channelbox-test', dnsName: 'channelbox-test.ts.net', tailnet: 'ts.net', authUrl: '', version: '1.106.6' };
    }
    if (payload.action === 'disconnect') {
      return { ok: true, supported: true, installed: true, state: 'stopped', connected: false, ip: '', hostname: '', dnsName: '', tailnet: '', authUrl: '', version: '1.106.6' };
    }
    throw new Error(`unexpected ${payload.action}`);
  };

  const fakeAuthKey = ['tskey', 'auth', 'test'].join('-');
  await withServer({ remote: true, tailscale: fakeTailscale }, async base => {
    const status = await (await fetch(`${base}/api/tailscale`)).json();
    assert.equal(status.installed, true);

    const browser = await (await fetch(`${base}/api/tailscale/connect`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({}),
    })).json();
    assert.equal(browser.authUrl, 'https://login.tailscale.com/a/test');

    const keyed = await (await fetch(`${base}/api/tailscale/connect`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ authKey: `  ${fakeAuthKey}  ` }),
    })).json();
    assert.equal(keyed.connected, true);
    assert.equal(keyed.ip, '100.64.1.2');

    const disc = await (await fetch(`${base}/api/tailscale/disconnect`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({}),
    })).json();
    assert.equal(disc.state, 'stopped');
  });

  assert.deepEqual(seen, [
    { action: 'status' },
    { action: 'connect', authKey: '' },
    { action: 'connect', authKey: fakeAuthKey },
    { action: 'disconnect' },
  ]);
});

test('hasNetworkConnection ignores tailscale0-only interfaces for offlineUsb notice', async () => {
  const orig = os.networkInterfaces;
  os.networkInterfaces = () => ({
    lo: [{ address: '127.0.0.1', family: 'IPv4', internal: true }],
    tailscale0: [{ address: '100.64.5.6', family: 'IPv4', internal: false }],
  });
  try {
    const storage = {
      roots: async () => ({ roots: [{ kind: 'usb', path: '/media/channelbox/usb1' }] }),
      mounted: async () => true,
      classify: async () => null,
    };
    await withServer({ remote: true, storage }, async (base, app) => {
      const usbDir = await fs.mkdtemp(path.join(os.tmpdir(), 'cb-usb-'));
      try {
        await app.checkUsbAutoplay();
        const src = app.library.add(usbDir, true);
        Object.assign(src, { kind: 'usb', mountRoot: '/media/channelbox/usb1', online: true });
        app.library.items.push({ id: 'vid1', sourceId: src.id, path: path.join(usbDir, 'a.mp4'), title: 'A', codec: 'h264', duration: 60, metadataVersion: 1, online: true });
        app.controller.syncPool();
        const guide = await (await fetch(`${base}/api/guide`)).json();
        assert.equal(guide.online.offlineUsb, true);
      } finally {
        await fs.rm(usbDir, { recursive: true, force: true });
      }
    });
  } finally {
    os.networkInterfaces = orig;
  }
});
