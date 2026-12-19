import test from 'node:test';
import assert from 'node:assert/strict';
import { DEFAULT_IR_BINDINGS, IR_ACTIONS, Infrared, irCode } from '../src/infrared.mjs';

function fixture() {
  let now = 1000, saves = 0;
  const ir = new Infrared({}, { now: () => now, save: () => saves++ });
  ir.configure({operation:'enable',enabled:true});
  for (const action of IR_ACTIONS) ir.configure({ operation: 'forget', action });
  ir.configure({ operation: 'cancel' });
  saves = 1;
  ir.report({supported:true,ready:true});
  return {ir, advance: ms => {now += ms;}, saves: () => saves};
}
const frame = (scancode='0x10', extra={}) => ({protocol:9,scancode,repeat:false,toggle:false,...extra});
function teach(ir, action, scan) {
  ir.configure({operation:'learn',action});
  const id = ir.instruction().learningId;
  assert.equal(ir.receive(frame(scan,{learningId:id})),null);
}

test('IR learning requires a live receiver, learns only the requested generation, and persists portable bindings', () => {
  const {ir,advance,saves} = fixture();
  ir.configure({operation:'learn',action:'power'});
  const id = ir.instruction().learningId;
  ir.receive(frame('0x10',{learningId:'old'})); assert.equal(ir.state().bindings.power,null);
  advance(400); ir.receive(frame('0x10',{learningId:id,repeat:true})); assert.equal(ir.state().bindings.power,null);
  advance(400); ir.receive(frame('0x10',{learningId:id})); assert.equal(ir.state().bindings.power.scancode,'0x10');
  assert.equal(ir.state().learning,null); assert.equal(saves(),2);
  const restored = new Infrared(ir.data()); assert.deepEqual(restored.data(),ir.data());
  advance(13000); assert.throws(()=>ir.configure({operation:'learn',action:'up'}),/not ready/);
});

test('duplicate assignments are rejected, expiry/cancel keep the old mapping, and forget clears one control', () => {
  const {ir,advance} = fixture(); teach(ir,'power','0x10'); advance(400);
  ir.configure({operation:'learn',action:'up'}); ir.receive(frame('0x10',{learningId:ir.instruction().learningId}));
  assert.match(ir.state().message,/already assigned/); assert.equal(ir.state().bindings.up,null);
  advance(31000); assert.equal(ir.state().learning,null); assert.match(ir.state().message,/timed out/);
  ir.configure({operation:'cancel'}); assert.equal(ir.state().message,'');
  ir.configure({operation:'forget',action:'power'}); assert.equal(ir.state().bindings.power,null);
});

test('holding power never toggles twice; learning does not also operate the TV; RC5 toggle marks a fresh press', () => {
  const {ir,advance} = fixture(); teach(ir,'power','0x10');
  for(let i=0;i<20;i++){advance(100);assert.equal(ir.receive(frame('0x10')),null);}
  advance(400); assert.equal(ir.receive(frame('0x10')),'power');
  for(let i=0;i<20;i++){advance(100);assert.equal(ir.receive(frame('0x10',{repeat:true})),null);}
  advance(400);assert.equal(ir.receive(frame('0x10')),'power');
  advance(100);assert.equal(ir.receive(frame('0x10',{toggle:true})),'power');
});

test('channel holds wait then repeat at a bounded rate; disabled IR cannot fire or learn', () => {
  const {ir,advance} = fixture(); teach(ir,'up','0x11'); advance(400);
  assert.equal(ir.receive(frame('0x11')),'up');
  for(let i=0;i<4;i++){advance(100);assert.equal(ir.receive(frame('0x11',{repeat:true})),null);}
  advance(100); assert.equal(ir.receive(frame('0x11',{repeat:true})),'up');
  advance(100); assert.equal(ir.receive(frame('0x11',{repeat:true})),null);
  advance(100); assert.equal(ir.receive(frame('0x11',{repeat:true})),'up');
  ir.configure({operation:'enable',enabled:false}); assert.equal(ir.receive(frame('0x11')),null);
  assert.throws(()=>ir.configure({operation:'learn',action:'power'}),/Enable IR/);
  assert.ok(ir.state().bindings.up); assert.equal(ir.state().learning,null);
});

test('digit buttons can all be learned, fast repeated-digit taps work, and holds never enter extra digits',()=>{
  const {ir,advance}=fixture();
  for(let n=0;n<10;n++){teach(ir,'digit-'+n,'0x'+(30+n).toString(16));advance(400);}
  for(let i=0;i<3;i++){assert.equal(ir.receive(frame('0x1e')),'digit-0');advance(130);}
  for(let i=0;i<8;i++){assert.equal(ir.receive(frame('0x1e',{repeat:true})),null);advance(130);}
  const restored=new Infrared(ir.data());assert.ok(restored.state().bindings['digit-9']);
});
test('IR input validation rejects malformed codes and controls', () => {
  assert.deepEqual(irCode(frame('0x00000010')),{protocol:9,scancode:'0x10'});
  for(const data of [{protocol:0,scancode:'0x10'},{protocol:9,scancode:'oops'},{protocol:9,scancode:'0x123456789abcdef01'}]) assert.throws(()=>irCode(data));
  const {ir} = fixture(); assert.throws(()=>ir.configure({operation:'enable',enabled:'yes'}));
  assert.throws(()=>ir.configure({operation:'learn',action:'shutdown'}));
});

test('queued IR taps retain their original spacing while stale input is discarded',()=>{
  const {ir,advance}=fixture();teach(ir,'up','0x11');advance(1400);
  assert.equal(ir.receive(frame('0x11',{ageMs:300})),'up');
  assert.equal(ir.receive(frame('0x11',{ageMs:170})),'up');
  assert.equal(ir.receive(frame('0x11',{ageMs:40})),'up');
  assert.equal(ir.receive(frame('0x11',{ageMs:6000})),null);
});

test('noisy iMon protocol 23 frames are ignored during learning and playback',()=>{
  const {ir,advance}=fixture();
  ir.configure({operation:'learn',action:'down'});
  const id=ir.instruction().learningId;
  assert.equal(ir.receive({protocol:23,scancode:'0x7ffff7ff',repeat:false,toggle:false,learningId:id}),null);
  assert.equal(ir.state().bindings.down,null);
  assert.equal(ir.state().lastSignal,null);
  assert.equal(ir.instruction().learningId,id);
  advance(200);
  assert.equal(ir.receive({protocol:10,scancode:'0x860500',repeat:false,toggle:false,learningId:id}),null);
  assert.equal(ir.state().bindings.down.protocol,10);
  assert.equal(ir.state().bindings.down.scancode,'0x860500');
  advance(400);
  assert.equal(ir.receive({protocol:23,scancode:'0x7ffff7ff',repeat:false,toggle:false}),null);
  assert.equal(ir.receive({protocol:10,scancode:'0x860500',repeat:false,toggle:false}),'down');
});
test('holding power continuously for 10 seconds triggers a fresh lineup reset once',()=>{
  const {ir,advance}=fixture();teach(ir,'power','0x10');advance(400);
  assert.equal(ir.receive(frame('0x10')),'power');
  for(let i=0;i<99;i++){advance(100);assert.equal(ir.receive(frame('0x10',{repeat:true})),null);}
  advance(100);
  assert.equal(ir.receive(frame('0x10',{repeat:true})),'new-lineup');
  advance(200);
  assert.equal(ir.receive(frame('0x10',{repeat:true})),null);
});

test('fresh IR starts enabled with standard Insignia/Roku defaults, respects explicit disable, preserves custom overrides, and restores defaults on demand', () => {
  let now = 1000, saves = 0;
  const fresh = new Infrared({}, { now: () => now, save: () => saves++ });
  assert.equal(fresh.state().enabled, true);
  for (const action of IR_ACTIONS) {
    if (DEFAULT_IR_BINDINGS[action]) {
      assert.equal(fresh.state().bindings[action].protocol, DEFAULT_IR_BINDINGS[action].protocol);
      assert.equal(fresh.state().bindings[action].scancode, DEFAULT_IR_BINDINGS[action].scancode);
    } else {
      assert.equal(fresh.state().bindings[action], null);
    }
  }
  assert.equal(fresh.receive({ protocol: 10, scancode: '0x86050a', repeat: false, toggle: false }), 'up');

  const ir = new Infrared({ enabled: false }, { now: () => now, save: () => saves++ });
  assert.equal(ir.state().enabled, false);
  ir.report({ supported: true, ready: true });
  ir.configure({ operation: 'enable', enabled: true });
  assert.equal(saves, 1);
  for (const action of IR_ACTIONS) {
    if (DEFAULT_IR_BINDINGS[action]) {
      assert.equal(ir.state().bindings[action].protocol, DEFAULT_IR_BINDINGS[action].protocol);
      assert.equal(ir.state().bindings[action].scancode, DEFAULT_IR_BINDINGS[action].scancode);
    } else {
      assert.equal(ir.state().bindings[action], null);
    }
  }
  now += 400;
  assert.equal(ir.receive({ protocol: 10, scancode: '0x86050a', repeat: false, toggle: false }), 'up');
  now += 400;
  assert.equal(ir.receive({ protocol: 10, scancode: '0x860509', repeat: false, toggle: false }), 'digit-0');

  // Optional actions like last/guide/subtitles can be taught and do not repeat when held.
  for (const [idx, action] of ['last', 'guide', 'subtitles'].entries()) {
    now += 400;
    const code = '0x8605' + (0x20 + idx).toString(16);
    ir.configure({ operation: 'learn', action });
    ir.receive({ protocol: 10, scancode: code, repeat: false, toggle: false, learningId: ir.instruction().learningId });
    now += 400;
    assert.equal(ir.receive({ protocol: 10, scancode: code, repeat: false, toggle: false }), action);
    now += 150;
    assert.equal(ir.receive({ protocol: 10, scancode: code, repeat: true, toggle: false }), null);
  }

  // Re-enabling IR when custom assignments already exist must never overwrite them.
  ir.configure({ operation: 'forget', action: 'power' });
  ir.configure({ operation: 'learn', action: 'power' });
  ir.receive({ protocol: 10, scancode: '0x86054b', repeat: false, toggle: false, learningId: ir.instruction().learningId });
  ir.configure({ operation: 'enable', enabled: false });
  ir.configure({ operation: 'enable', enabled: true });
  assert.equal(ir.state().bindings.power.scancode, '0x86054b');

  // Restoring defaults resets standard 13 buttons and clears optional buttons, saving state.
  const beforeSaves = saves;
  ir.configure({ operation: 'defaults' });
  assert.equal(saves, beforeSaves + 1);
  assert.equal(ir.state().bindings.power.scancode, DEFAULT_IR_BINDINGS.power.scancode);
  for (const action of IR_ACTIONS) {
    if (DEFAULT_IR_BINDINGS[action]) {
      assert.equal(ir.state().bindings[action].scancode, DEFAULT_IR_BINDINGS[action].scancode);
    } else {
      assert.equal(ir.state().bindings[action], null);
    }
  }
});
