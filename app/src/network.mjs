import { randomBytes } from 'node:crypto';
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import fsp from 'node:fs/promises';
import http from 'node:http';
import path from 'node:path';
import { findTool } from './tools.mjs';
import { safeRelative, validatePassword } from './network-source.mjs';

// Rclone recognizes the literal Windows device name, not Node's \\.\nul path.
export const rcloneConfigPath = (platform = process.platform) => platform === 'win32' ? 'NUL' : '/dev/null';

export function diagnosticText(detail, sensitive = []) {
  let text = String(detail || '').replace(/\u001b\[[0-9;]*m/g, '');
  const values = sensitive.filter(value => typeof value === 'string' && value.length)
    .flatMap(value => [value, JSON.stringify(value).slice(1, -1), encodeURIComponent(value)]).sort((a, b) => b.length - a.length);
  for (const value of values) text = text.split(value).join('[redacted]');
  text = text.replace(/([a-z][a-z0-9+.-]*:\/\/)[^\s/]*@/gi, '$1[redacted]@')
    .replace(/\b((?:[a-z0-9_]*_)?(?:pass(?:word)?|token|secret))\s*(?:[=:]\s*|\s+)(?:"[^"]*"|'[^']*'|[^\s,;]+)/gi, '$1 [redacted]');
  return text.replace(/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/g, '').trim().slice(-1500);
}

export function connectionError(detail = '', sensitive = []) {
  let message = 'SMB helper failed.';
  if (/--config|config path|load config|configuration file|unknown flag|unknown command/i.test(detail)) message = 'The SMB helper could not load its configuration.';
  else if (/logon|login|password|STATUS_ACCESS_DENIED|access.denied|authentication/i.test(detail)) message = 'Login rejected or access denied. Check the username, password, domain, and share permissions.';
  else if (/no such host|resolve|connection refused|unreachable|timeout|timed out/i.test(detail)) message = 'Cannot reach the SMB server. Check the address, network connection, and port.';
  else if (/directory not found|object.name.not.found|bad.network.name|does not exist/i.test(detail)) message = 'The share or folder could not be found. Check its path.';
  const diagnostic = diagnosticText(detail, sensitive);
  return new Error(message + (diagnostic ? `\nDetails: ${diagnostic}` : ''));
}

export class NetworkShares {
  constructor(root, vault, {
    spawnProcess = spawn,
    tool = () => findTool('rclone', root),
    httpRequest = http.request,
    cifsHelper = (process.platform === 'linux' && fs.existsSync('/opt/channelbox/pi/smb-helper.py') ? '/opt/channelbox/pi/smb-helper.py' : null),
    sudoCommand = 'sudo',
  } = {}) {
    this.vault = vault; this.spawnProcess = spawnProcess; this.tool = tool; this.httpRequest = httpRequest;
    this.cifsHelper = cifsHelper; this.sudoCommand = sudoCommand;
    this.sessions = new Map(); this.mounts = new Map(); this.pendingMounts = new Map();
    this.processes = new Set(); this.secretValues = new WeakMap(); this.closed = false;
  }
  executable() {
    const command = this.tool();
    if (!command) throw new Error('SMB support is missing. Run the Pi installer, or install rclone for Windows and restart ChannelBox.');
    return command;
  }
  environment(extra = {}) {
    const env = Object.fromEntries(Object.entries(process.env).filter(([key]) => !/^RCLONE_/i.test(key)));
    return { ...env, RCLONE_CONFIG: rcloneConfigPath(), ...extra };
  }
  run(args, env, input, timeout = 120000, signal = null) {
    if (this.closed) return Promise.reject(new Error('ChannelBox is stopping.'));
    if (signal?.aborted) return Promise.reject(Object.assign(new Error('Scan cancelled.'), { name: 'AbortError' }));
    return new Promise((resolve, reject) => {
      const child = this.spawnProcess(this.executable(), args, { windowsHide: true, env, stdio: ['pipe', 'pipe', 'pipe'] });
      this.processes.add(child); child.stdout.setEncoding('utf8'); child.stderr.setEncoding('utf8');
      let stdout = '', stderr = '', bytes = 0, settled = false;
      const cleanup = () => { clearTimeout(timer); if (signal) signal.removeEventListener('abort', onAbort); };
      const fail = error => { if (settled) return; settled = true; cleanup(); this.processes.delete(child); reject(error); };
      const onAbort = () => { child.kill(); fail(Object.assign(new Error('Scan cancelled.'), { name: 'AbortError' })); };
      const timer = setTimeout(() => { child.kill(); fail(connectionError('timeout')); }, timeout);
      if (signal) signal.addEventListener('abort', onAbort, { once: true });
      child.stdout.on('data', chunk => { bytes += chunk.length; if (bytes > 64 * 1024 * 1024) { child.kill(); fail(new Error('The share listing is too large. Add a smaller subfolder.')); } else stdout += chunk; });
      child.stderr.on('data', chunk => { stderr = (stderr + chunk).slice(-8192); });
      child.on('error', () => { fail(new Error('The SMB helper could not start. Run setup again.')); });
      child.on('close', code => { if (settled) return; settled = true; cleanup(); this.processes.delete(child); code === 0 ? resolve(stdout) : reject(connectionError(stderr || `Helper exit code: ${code}`, [...(this.secretValues.get(env) || []), input?.replace(/\r?\n$/, '')])); });
      child.stdin.on('error', () => {}); child.stdin.end(input);
    });
  }
  async credentials(source, password) {
    password = validatePassword(password === undefined ? await this.vault.get(source.id) : password);
    const obscured = password ? (await this.run(['obscure', '-'], this.environment(), `${password}\n`, 10000)).trim() : '';
    const env = this.environment({ RCLONE_CONFIG_CHANNELBOX_TYPE: 'smb', RCLONE_CONFIG_CHANNELBOX_HOST: source.connection.host,
      RCLONE_CONFIG_CHANNELBOX_PORT: String(source.connection.port), RCLONE_CONFIG_CHANNELBOX_USER: source.username,
      RCLONE_CONFIG_CHANNELBOX_DOMAIN: source.domain || '', RCLONE_CONFIG_CHANNELBOX_PASS: obscured,
      RCLONE_CONFIG_CHANNELBOX_USE_KERBEROS: 'false', RCLONE_CONFIG_CHANNELBOX_IDLE_TIMEOUT: '30s' });
    this.secretValues.set(env, [password, obscured]); return env;
  }
  remote(source) { return `channelbox:${source.connection.share}${source.connection.folder ? `/${source.connection.folder}` : ''}`; }
  async list(source, { recursive = true, password, signal } = {}) {
    if (this.closed) throw new Error('ChannelBox is stopping.');
    const env = await this.credentials(source, password);
    const output = await this.run(['lsjson', this.remote(source), '--files-only', '--no-mimetype', ...(recursive ? ['--recursive'] : []),
      '--contimeout', '10s', '--timeout', '30s', '--retries', '1', '--low-level-retries', '1', '--log-level', 'ERROR'], env, undefined, 120000, signal);
    let entries;
    try { entries = JSON.parse(output); } catch { throw new Error('The SMB helper returned an invalid directory listing.'); }
    if (!Array.isArray(entries)) throw new Error('The SMB helper returned an invalid directory listing.');
    return entries.filter(item => !item.IsDir && safeRelative(item.Path));
  }
  async test(source, password) { await this.list(source, { recursive: false, password }); return { ok: true, message: 'Connected successfully using these credentials.' }; }
  async start(source) {
    const env = await this.credentials(source);
    if (this.closed) throw new Error('ChannelBox is stopping.');
    if (process.platform === 'linux') {
      env.GOMEMLIMIT ??= '24MiB';
      env.GOGC ??= '50';
    }
    const auth = randomBytes(32).toString('hex');
    env.RCLONE_USER = 'channelbox'; env.RCLONE_PASS = auth;
    const child = this.spawnProcess(this.executable(), ['serve', 'http', this.remote(source), '--addr', '127.0.0.1:0',
      '--read-only', '--buffer-size','1MiB', '--vfs-cache-mode', 'off', '--contimeout', '10s', '--timeout', '30s',
      '--retries', '3', '--low-level-retries', '5', '--log-level', 'NOTICE'],
    { windowsHide: true, env, stdio: ['ignore', 'pipe', 'pipe'] });
    const session = { child, dead: false, url: null };
    const secrets = [...(this.secretValues.get(env) || []), auth];
    const recentErrors = new Map();
    const errorPattern = /error|failed|broken|closed|reset|timeout/i;
    let errBuf = '';
    session.ready = new Promise((resolve, reject) => {
      let text = ''; const timer = setTimeout(() => { child.kill(); reject(connectionError('timeout')); }, 15000);
      const consume = chunk => {
        text = (text + chunk).slice(-8192);
        const match = text.match(/http:\/\/127\.0\.0\.1:(\d+)\/?/);
        if (match && !session.url) { session.url = `http://channelbox:${auth}@127.0.0.1:${match[1]}/`; clearTimeout(timer); resolve(session); }
      };
      child.stdout.on('data', consume);
      child.stderr.on('data', chunk => {
        consume(chunk);
        errBuf += chunk;
        const lines = errBuf.split(/\r?\n/);
        errBuf = lines.pop() ?? '';
        for (const raw of lines) {
          const line = raw.trim();
          if (line && errorPattern.test(line)) {
            const cleaned = diagnosticText(line, secrets);
            const now = Date.now();
            if (cleaned && now - (recentErrors.get(cleaned) || 0) >= 10000) {
              if (recentErrors.size > 64) recentErrors.clear();
              recentErrors.set(cleaned, now);
              console.error(`SMB helper: ${cleaned}`);
            }
          }
        }
      });
      child.on('error', () => { clearTimeout(timer); session.dead = true; reject(new Error('The SMB streaming helper could not start. Run setup again.')); });
      child.on('close', () => { clearTimeout(timer); session.dead = true; reject(connectionError(text, secrets)); });
    });
    return session;
  }
  runCifsHelper(payload, sensitive = [], timeout = 20000) {
    if (this.closed || !this.cifsHelper) return Promise.reject(new Error('SMB mount helper unavailable.'));
    return new Promise((resolve, reject) => {
      const child = this.spawnProcess(this.sudoCommand, ['-n', this.cifsHelper], { windowsHide: true, stdio: ['pipe', 'pipe', 'pipe'] });
      this.processes.add(child); child.stdout.setEncoding('utf8'); child.stderr.setEncoding('utf8');
      let stdout = '', stderr = '', done = false;
      const timer = setTimeout(() => { if (!done) { done = true; child.kill(); reject(new Error('CIFS helper timed out.')); } }, timeout);
      child.stdout.on('data', chunk => { stdout = (stdout + chunk).slice(-65536); });
      child.stderr.on('data', chunk => { stderr = (stderr + chunk).slice(-8192); });
      child.on('error', () => { clearTimeout(timer); this.processes.delete(child); if (!done) { done = true; reject(new Error('CIFS helper could not start.')); } });
      child.on('close', code => {
        clearTimeout(timer); this.processes.delete(child);
        if (done) return; done = true;
        let parsed = null;
        try { parsed = JSON.parse(stdout.trim() || '{}'); } catch {}
        if (code === 0 && parsed?.ok) resolve(parsed);
        else reject(new Error(diagnosticText(parsed?.error || stderr || `CIFS helper exit code: ${code}`, sensitive)));
      });
      child.stdin.on('error', () => {});
      child.stdin.end(JSON.stringify(payload));
    });
  }
  async mountCifs(source) {
    if (!this.cifsHelper || this.closed || !/^[a-f0-9]{1,64}$/i.test(String(source?.id || ''))) return null;
    let password = '';
    try {
      password = validatePassword(await this.vault.get(source.id));
      const result = await this.runCifsHelper({
        action: 'mount',
        id: source.id,
        host: source.connection.host,
        port: source.connection.port,
        share: source.connection.share,
        username: source.username || '',
        domain: source.domain || '',
        password,
      }, [password]);
      if (result?.ok && typeof result.mount === 'string' && result.mount.startsWith('/')) return result.mount;
    } catch (error) {
      console.error(`CIFS mount unavailable; falling back to rclone: ${diagnosticText(error.message, [password])}`);
    }
    return null;
  }
  async playbackURL(source, relative) {
    if (!safeRelative(relative)) throw new Error('Invalid video path inside the share.');
    if (this.cifsHelper) {
      let mountPath = this.mounts.get(source.id);
      if (!mountPath) {
        let pending = this.pendingMounts.get(source.id);
        if (!pending) {
          pending = this.mountCifs(source).finally(() => this.pendingMounts.delete(source.id));
          this.pendingMounts.set(source.id, pending);
        }
        mountPath = await pending;
        if (mountPath) this.mounts.set(source.id, mountPath);
      }
      if (mountPath) {
        const parts = [source.connection?.folder, relative].filter(Boolean).join('/');
        const root = path.posix.resolve(mountPath);
        const full = path.posix.resolve(root, parts);
        if (full !== root && !full.startsWith(root + '/')) throw new Error('Invalid video path inside the share.');
        return full;
      }
    }
    let pending = this.sessions.get(source.id);
    if (pending) { const session = await pending; if (session.dead) { this.sessions.delete(source.id); pending = null; } }
    if (!pending) {
      pending = this.start(source); this.sessions.set(source.id, pending);
      try { const session = await pending; await session.ready; }
      catch (error) { this.sessions.delete(source.id); throw error; }
    }
    const session = await pending; await session.ready;
    return session.url + relative.split('/').map(encodeURIComponent).join('/');
  }
  async healthy(id) {
    if (this.mounts.has(id)) {
      const mountPath = this.mounts.get(id);
      let timer;
      try {
        await Promise.race([
          fsp.stat(mountPath),
          new Promise((_, reject) => { timer = setTimeout(() => reject(new Error('timeout')), 2000); timer.unref?.(); })
        ]);
        return true;
      } catch {
        return false;
      } finally {
        clearTimeout(timer);
      }
    }
    const pending = this.sessions.get(id);
    if (!pending) return false;
    try {
      const session = await pending;
      if (!session || session.dead || !session.url) return false;
      const target = new URL(session.url);
      return await new Promise(resolve => {
        const req = this.httpRequest({
          hostname: target.hostname,
          port: target.port,
          path: target.pathname,
          method: 'HEAD',
          auth: target.username || target.password ? `${decodeURIComponent(target.username)}:${decodeURIComponent(target.password)}` : undefined,
          timeout: 2000
        }, res => { res.resume(); resolve(res.statusCode >= 200 && res.statusCode < 400); });
        req.on('timeout', () => { req.destroy(); resolve(false); });
        req.on('error', () => resolve(false));
        req.end();
      });
    } catch {
      return false;
    }
  }
  async disconnect(id) {
    if (this.mounts.has(id)) {
      this.mounts.delete(id);
      await this.runCifsHelper({ action: 'unmount', id }, [], 8000).catch(() => {});
    }
    const pending = this.sessions.get(id); this.sessions.delete(id);
    if (pending) { try { const session = await pending; session.ready.catch(() => {}); session.child.kill(); } catch {} }
  }
  async close() {
    this.closed = true;
    const ids = new Set([...this.sessions.keys(), ...this.mounts.keys()]);
    for (const child of this.processes) child.kill();
    await Promise.all([...ids].map(id => this.disconnect(id)));
  }
}
