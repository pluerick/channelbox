import fs from 'node:fs';
import path from 'node:path';
import { randomBytes, createCipheriv, createDecipheriv } from 'node:crypto';
import { spawn } from 'node:child_process';
import { readJSON, writeJSON } from './store.mjs';

// Secrets go through stdin, never command arguments or PowerShell source text.
function dpapi(mode, value) {
  const script = `$ErrorActionPreference = 'Stop'; Add-Type -AssemblyName System.Security; $bytes = [Convert]::FromBase64String([Console]::In.ReadToEnd()); `
    + `$result = [Security.Cryptography.ProtectedData]::${mode}($bytes, $null, [Security.Cryptography.DataProtectionScope]::CurrentUser); `
    + '[Console]::Out.Write([Convert]::ToBase64String($result))';
  return new Promise((resolve, reject) => {
    const child = spawn('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', script], { windowsHide: true, stdio: ['pipe', 'pipe', 'ignore'] });
    let output = ''; const timer = setTimeout(() => { child.kill(); reject(new Error('Windows credential protection timed out.')); }, 15000);
    child.stdout.on('data', chunk => { output += chunk; });
    child.on('error', () => { clearTimeout(timer); reject(new Error('Windows credential protection is unavailable.')); });
    child.on('close', code => { clearTimeout(timer); code === 0 ? resolve(Buffer.from(output.trim(), 'base64')) : reject(new Error('Saved credentials cannot be unlocked by this Windows user. Re-enter them.')); });
    child.stdin.on('error', () => {}); child.stdin.end(value.toString('base64'));
  });
}

export class CredentialVault {
  constructor(dataDir, { platform = process.platform, protect = dpapi } = {}) {
    this.directory = path.join(dataDir, 'private'); this.file = path.join(this.directory, 'credentials.json');
    this.platform = platform; this.protect = protect; this.entries = readJSON(this.file, {});
  }
  has(id) { return Object.hasOwn(this.entries, id); }
  prepare() { fs.mkdirSync(this.directory, { recursive: true, mode: 0o700 }); if (this.platform !== 'win32') fs.chmodSync(this.directory, 0o700); }
  key() {
    this.prepare(); const file = path.join(this.directory, 'device.key');
    if (!fs.existsSync(file)) fs.writeFileSync(file, randomBytes(32), { flag: 'wx', mode: 0o600 });
    fs.chmodSync(file, 0o600); const key = fs.readFileSync(file);
    if (key.length !== 32) throw new Error('The device credential key is invalid.');
    return key;
  }
  async set(id, password) {
    this.prepare(); const plain = Buffer.from(JSON.stringify({ password }), 'utf8'); let record;
    if (this.platform === 'win32') record = { format: 'dpapi', data: (await this.protect('Protect', plain)).toString('base64') };
    else {
      const iv = randomBytes(12), cipher = createCipheriv('aes-256-gcm', this.key(), iv);
      cipher.setAAD(Buffer.from(id));
      record = { format: 'aes-gcm', iv: iv.toString('base64'), tag: '', data: Buffer.concat([cipher.update(plain), cipher.final()]).toString('base64') };
      record.tag = cipher.getAuthTag().toString('base64');
    }
    const next = { ...this.entries, [id]: record }; writeJSON(this.file, next); this.entries = next;
  }
  async get(id) {
    const record = this.entries[id]; if (!record) throw new Error('No password saved for this source. Open Connection settings and enter it.');
    try {
      let plain;
      if (record.format === 'dpapi' && this.platform === 'win32') plain = await this.protect('Unprotect', Buffer.from(record.data, 'base64'));
      else if (record.format === 'aes-gcm' && this.platform !== 'win32') {
        const cipher = createDecipheriv('aes-256-gcm', this.key(), Buffer.from(record.iv, 'base64'));
        cipher.setAAD(Buffer.from(id)); cipher.setAuthTag(Buffer.from(record.tag, 'base64'));
        plain = Buffer.concat([cipher.update(Buffer.from(record.data, 'base64')), cipher.final()]);
      } else throw new Error('Wrong device.');
      return JSON.parse(plain.toString('utf8')).password;
    } catch { throw new Error('Saved credentials cannot be unlocked on this device. Re-enter the password.'); }
  }
  remove(id) {
    if (!this.has(id)) return;
    const next = { ...this.entries }; delete next[id]; writeJSON(this.file, next); this.entries = next;
  }
}
