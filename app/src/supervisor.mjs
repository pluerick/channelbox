import fs from 'node:fs';
import path from 'node:path';
import { fork } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { diagnosticText } from './network.mjs';

export function logLine(dataDir, message) {
  const file = path.join(dataDir, 'channelbox.log');
  const text = diagnosticText(message).replace(/Pairing code:\s*\S+/gi, 'Pairing code: [redacted]');
  if (!text) return;
  try {
    fs.mkdirSync(dataDir, { recursive: true });
    if (fs.existsSync(file) && fs.statSync(file).size > 2 * 1024 * 1024) {
      fs.copyFileSync(file, `${file}.1`); fs.truncateSync(file);
    }
    fs.appendFileSync(file, `${new Date().toISOString()} ${text}\n`, { mode: 0o600 });
  } catch { /* A full/unavailable disk must not crash the supervisor too. */ }
}

export class Supervisor {
  constructor(root, { spawnChild = fork, log, minimumDelay = 1000, maximumDelay = 30000 } = {}) {
    this.root = root; this.dataDir = process.env.CHANNELBOX_DATA || path.join(root, 'runtime');
    this.spawnChild = spawnChild; this.log = log || (message => logLine(this.dataDir, message));
    this.minimumDelay = minimumDelay; this.maximumDelay = maximumDelay;
    this.failures = 0; this.stopping = false; this.child = null; this.timer = null;
    this.metadata = path.join(this.dataDir, 'supervisor.json');
    this.lock = path.join(this.dataDir, 'supervisor.lock');
  }
  acquire() {
    fs.mkdirSync(this.dataDir, { recursive: true });
    for (let attempt = 0; attempt < 2; attempt++) {
      try { fs.writeFileSync(this.lock, String(process.pid), { flag: 'wx', mode: 0o600 }); this.ownsLock = true; return true; }
      catch (error) {
        if (error.code !== 'EEXIST') throw error;
        const pid = Number(fs.readFileSync(this.lock, 'utf8'));
        let alive = Number.isSafeInteger(pid) && pid > 0;
        if (alive) { try { process.kill(pid, 0); } catch (e) { alive = e.code !== 'ESRCH'; } }
        if (alive) return false;
        fs.unlinkSync(this.lock);
      }
    }
    return false;
  }
  record() {
    try { fs.writeFileSync(this.metadata, JSON.stringify({ root: this.root, pid: process.pid, childPid: this.child?.pid || null, stopping: this.stopping }), { mode: 0o600 }); }
    catch (error) { this.log(`Could not record supervisor status: ${error.message}`); }
  }
  start() {
    if (this.stopping) return;
    this.log('Starting ChannelBox server.');
    const started = Date.now();
    let child;
    try {
      child = this.spawnChild(path.join(this.root, 'src', 'server.mjs'), [], {
        cwd: this.root, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe', 'ipc'], env: process.env
      });
    } catch (error) { this.log(`Server launch failed: ${error.message}`); this.restart(); return; }
    this.child = child; this.record();
    child.on('message',message=>{if(message?.type==='stop-supervisor')void this.stop();});
    for (const stream of [child.stdout, child.stderr]) {
      if (!stream) continue;
      stream.setEncoding('utf8'); let buffer = '';
      stream.on('data', chunk => {
        buffer += chunk;
        const lines = buffer.split(/\r?\n/); buffer = lines.pop().slice(-8192);
        for (const line of lines) this.log(line);
      });
      stream.on('end', () => { if (buffer) this.log(buffer); });
      stream.on('error', error => this.log(`Server output unavailable: ${error.message}`));
    }
    let finished = false;
    const finish = (code, signal) => {
      if (finished) return; finished = true;
      if (this.child === child) this.child = null;
      this.record();
      if (this.stopping) return;
      if (code === 98) { this.log('Port is already in use; this supervisor is stopping.'); void this.stop(); return; }
      if (Date.now() - started > 60000) this.failures = 0;
      this.log(`Server exited (${code ?? signal ?? 'unknown'}).`); this.restart();
    };
    child.once('error', error => { this.log(`Server error: ${error.message}`); finish(null, 'launch error'); });
    child.once('exit', finish);
  }
  restart() {
    if (this.stopping) return;
    const delay = Math.min(this.maximumDelay, this.minimumDelay * 2 ** Math.min(this.failures++, 10));
    this.log(`Restarting in ${delay} ms.`);
    this.timer = setTimeout(() => { this.timer = null; this.start(); }, delay);
  }
  async stop() {
    if (this.stopping) return;
    this.stopping = true; clearTimeout(this.timer); this.timer = null;
    const child = this.child;
    if (child) await new Promise(resolve => {
      const timer = setTimeout(() => { child.kill(); resolve(); }, 6000);
      child.once('exit', () => { clearTimeout(timer); resolve(); });
      if (child.connected) { try { child.send({ type: 'shutdown' }); } catch { child.kill(); } }
      else child.kill();
    });
    this.child = null; this.record();
    if (this.ownsLock) {
      try { if (fs.readFileSync(this.lock, 'utf8') === String(process.pid)) fs.unlinkSync(this.lock); } catch {}
      this.ownsLock = false;
    }
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const root = fileURLToPath(new URL('..', import.meta.url));
  const supervisor = new Supervisor(root);
  if (!supervisor.acquire()) { supervisor.log('ChannelBox is already supervised.'); process.exitCode = 0; }
  else {
    for (const signal of ['SIGINT', 'SIGTERM']) process.on(signal, () => void supervisor.stop());
    process.on('exit', () => {
      if (supervisor.child?.connected) supervisor.child.disconnect();
      if (supervisor.ownsLock) { try { fs.unlinkSync(supervisor.lock); } catch {} }
    });
    supervisor.start();
  }
}
