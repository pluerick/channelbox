import { randomUUID } from 'node:crypto';

export const IR_ACTIONS = ['power', 'up', 'down', 'last', 'guide', 'subtitles', ...Array.from({length:10},(_,i)=>`digit-${i}`)];
export const POWER_RESET_HOLD_MS = 10000;
export const DEFAULT_IR_BINDINGS = Object.freeze({
  power: Object.freeze({ protocol: 10, scancode: '0x86050f' }),
  up: Object.freeze({ protocol: 10, scancode: '0x86050a' }),
  down: Object.freeze({ protocol: 10, scancode: '0x86050b' }),
  'digit-1': Object.freeze({ protocol: 10, scancode: '0x860500' }),
  'digit-2': Object.freeze({ protocol: 10, scancode: '0x860501' }),
  'digit-3': Object.freeze({ protocol: 10, scancode: '0x860502' }),
  'digit-4': Object.freeze({ protocol: 10, scancode: '0x860503' }),
  'digit-5': Object.freeze({ protocol: 10, scancode: '0x860504' }),
  'digit-6': Object.freeze({ protocol: 10, scancode: '0x860505' }),
  'digit-7': Object.freeze({ protocol: 10, scancode: '0x860506' }),
  'digit-8': Object.freeze({ protocol: 10, scancode: '0x860507' }),
  'digit-9': Object.freeze({ protocol: 10, scancode: '0x860508' }),
  'digit-0': Object.freeze({ protocol: 10, scancode: '0x860509' }),
});
const defaultBindings = () => Object.fromEntries(Object.entries(DEFAULT_IR_BINDINGS).map(([action, code]) => [action, { ...code }]));
const protocolNames = { 2:'RC5', 3:'RC5X', 4:'RC5-SZ', 5:'JVC', 6:'Sony12', 7:'Sony15', 8:'Sony20', 9:'NEC', 10:'NECX', 11:'NEC32', 12:'Sanyo', 13:'MCIR2 keyboard', 14:'MCIR2 mouse', 15:'RC6-0', 16:'RC6-6A-20', 17:'RC6-6A-24', 18:'RC6-6A-32', 19:'RC6-MCE', 20:'Sharp', 21:'XMP', 23:'iMon', 24:'RC-MM12', 25:'RC-MM24', 26:'RC-MM32', 27:'Xbox DVD' };
const IGNORED_PROTOCOLS = new Set([23]); // Protocol 23 (iMon) decodes room flicker/glitches as fake scancodes.
export function irCode(value) {
  if (!value || !Number.isInteger(value.protocol) || value.protocol < 1 || value.protocol > 255 || !/^0x[\da-f]{1,16}$/i.test(value.scancode || '')) throw new Error('Invalid IR signal.');
  return { protocol: value.protocol, scancode: '0x' + BigInt(value.scancode).toString(16) };
}
const key = code => `${code.protocol}:${code.scancode}`;
const label = code => `${protocolNames[code.protocol] || 'Protocol ' + code.protocol} / ${code.scancode}`;
const actionName=action=>({power:'Power',up:'Channel up',down:'Channel down',last:'Last channel',guide:'TV Guide',subtitles:'Subtitles (CC)'}[action]||'Digit '+action.slice(-1));

export class Infrared {
  constructor(saved = {}, { now = Date.now, save = () => {} } = {}) {
    this.now = now; this.save = save;
    const isFresh = saved == null || typeof saved.enabled !== 'boolean';
    this.enabled = isFresh ? true : saved.enabled === true;
    this.bindings = {};
    for (const action of IR_ACTIONS) { try { if (saved?.bindings?.[action]) this.bindings[action] = irCode(saved.bindings[action]); } catch {} }
    if (isFresh && Object.keys(this.bindings).length === 0) {
      this.bindings = defaultBindings();
    }
    this.learning = null; this.lastSignal = null; this.message = ''; this.receiver = null; this.press = null;
  }
  data() { return { enabled: this.enabled, bindings: this.bindings }; }
  expire() { if (this.learning && this.now() >= this.learning.expiresAt) { this.learning = null; this.message = 'Learning timed out. Try again and briefly press one remote button.'; } }
  instruction() { this.expire(); return { enabled: this.enabled, learningId: this.learning?.id || null }; }
  report(value) {
    if (!value || value.supported !== true) return;
    this.receiver = { ready: value.ready === true, error: typeof value.error === 'string' ? value.error.slice(0,400) : '', at: this.now() };
  }
  state() {
    this.expire(); const fresh = this.receiver && this.now() - this.receiver.at < 12000;
    return { enabled: this.enabled, gpio: 23, supported: Boolean(fresh), ready: Boolean(fresh && this.receiver.ready),
      error: fresh ? this.receiver.error : '', learning: this.learning ? { action: this.learning.action, expiresAt: this.learning.expiresAt } : null,
      bindings: Object.fromEntries(IR_ACTIONS.map(action => [action, this.bindings[action] ? { ...this.bindings[action], label: label(this.bindings[action]) } : null])),
      lastSignal: this.lastSignal, message: this.message };
  }
  configure(data) {
    this.expire();
    if (data.operation === 'enable') {
      if (typeof data.enabled !== 'boolean') throw new Error('Choose whether IR is enabled.');
      this.enabled = data.enabled; this.learning = null; this.press = null; this.message = '';
      if (this.enabled && Object.keys(this.bindings).length === 0) {
        this.bindings = defaultBindings();
        this.message = 'Default TV/Roku remote codes loaded. Click any button to customize.';
      }
      this.save();
    } else if (data.operation === 'learn') {
      if (!IR_ACTIONS.includes(data.action)) throw new Error('Unknown IR control.');
      if (!this.enabled) throw new Error('Enable IR first.');
      if (!this.state().ready) throw new Error('The Pi IR receiver is not ready. Install the IR support and check its wiring.');
      this.learning = { action: data.action, id: randomUUID(), expiresAt: this.now() + 30000 }; this.message = '';
    } else if (data.operation === 'cancel') { this.learning = null; this.message = ''; }
    else if (data.operation === 'forget') {
      if (!IR_ACTIONS.includes(data.action)) throw new Error('Unknown IR control.');
      delete this.bindings[data.action]; this.learning = null; this.message = 'Button assignment cleared.'; this.save();
    } else if (data.operation === 'defaults') {
      this.learning = null; this.press = null;
      this.bindings = defaultBindings();
      this.message = 'Standard TV/Roku remote defaults restored.';
      this.save();
    } else throw new Error('Unknown IR setting.');
    return this.state();
  }
  receive(value) {
    this.expire(); if (!this.enabled) return null;
    const code = irCode(value);
    if (IGNORED_PROTOCOLS.has(code.protocol)) return null;
    const receivedAt = this.now(), ident = key(code), toggle = value.toggle === true;
    const age = Number.isFinite(value.ageMs) ? Math.max(0, value.ageMs) : 0;
    if (age > 5000) return null;
    const now = receivedAt - age;
    const previous = this.press;
    const mapped=IR_ACTIONS.find(action=>this.bindings[action]&&key(this.bindings[action])===ident);
    const held = previous && previous.key === ident && now - previous.last < 350 && previous.toggle === toggle &&
      (this.learning || previous.suppressed || mapped==='power' || value.repeat===true || now-previous.last<70 || [2,3,4,15,16,17,18,19].includes(code.protocol));
    if (!held) this.press = { key: ident, toggle, first: now, last: now, fired: now, suppressed: false, resetFired: false };
    else this.press.last = now;
    const press = this.press;
    this.lastSignal = { label: label(code), at: receivedAt, action: null };
    if (this.learning) {
      // The Pi must have received this particular learn request before a frame
      // can satisfy it. Repeats and already-held buttons never become bindings.
      if (value.learningId !== this.learning.id || value.repeat === true || held) return null;
      const duplicate = IR_ACTIONS.find(action => action !== this.learning.action && this.bindings[action] && key(this.bindings[action]) === ident);
      if (duplicate) { this.message = `That button is already assigned to ${duplicate}. Choose a different button.`; return null; }
      const action = this.learning.action; this.bindings[action] = code; this.learning = null;
      press.suppressed = true; this.message = `${actionName(action)} button saved.`; this.save(); return null;
    }
    if (press.suppressed || (value.learningId && !held)) { press.suppressed = true; return null; }
    const action = IR_ACTIONS.find(action => this.bindings[action] && key(this.bindings[action]) === ident);
    if (!action || value.repeat === true && !held) return null;
    if (held && action === 'power') {
      if (!press.resetFired && now - press.first >= POWER_RESET_HOLD_MS) {
        press.resetFired = true; press.fired = now; this.lastSignal.action = 'new-lineup'; return 'new-lineup';
      }
      return null;
    }
    if (held && (action.startsWith('digit-') || action === 'last' || action === 'guide' || action === 'subtitles' || now - press.first < 500 || now - press.fired < 120)) return null;
    press.fired = now; this.lastSignal.action = action; return action;
  }
}
