import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import vm from 'node:vm';

test('Remote handset learns all thirteen controls, shows assignment feedback and clears the selected button', async () => {
  const html = await fs.readFile(new URL('../public/index.html', import.meta.url),'utf8');
  const source = await fs.readFile(new URL('../public/app.js', import.meta.url),'utf8');
  const nodes = new Map(), controls = new Map(), requests = [], digits=new Map(), dialRequests=[];
  let reloads=0;
  class Element {
    constructor(id) { this.id=id; this.style={}; this.dataset={}; this.listeners={}; this.value=''; this.checked=false; this.disabled=false; this.hidden=false; this.textContent=''; this.attrs={}; this.classList={toggle(){},add(){},remove(){}}; this.parentElement=this; }
    setAttribute(k, v) { this.attrs[k] = String(v); }
    set innerHTML(value) {
      this._html=value;
      for(const match of value.matchAll(/\bid="([^"]+)"/g)) if(!nodes.has(match[1])) nodes.set(match[1],new Element(match[1]));
    }
    get innerHTML(){return this._html||'';}
    addEventListener(name, handler) {this.listeners[name]=handler;}
    closest(selector) {return selector==='[data-ir-learn]' && this.dataset.irLearn || selector==='[data-ir-forget]' && this.dataset.irForget ? this : null;}
  }
  for (const match of html.matchAll(/\bid="([^"]+)"/g)) nodes.set(match[1],new Element(match[1]));
  for(const match of html.matchAll(/data-digit="(\d)"/g)){const button=new Element('digit-'+match[1]);button.dataset.digit=match[1];digits.set(match[1],button);}
  for (const action of ['power','up','down','last','guide','subtitles',...Array.from({length:10},(_,i)=>'digit-'+i)]) for (const kind of ['learn','forget']) {
    const node = new Element(kind+action); node.dataset[kind==='learn'?'irLearn':'irForget']=action; controls.set(`[data-ir-${kind}="${action}"]`,node);
  }
  nodes.get('source-type').value='smb'; nodes.get('search').value='';
  const ir = {enabled:false,supported:true,ready:true,error:'',learning:null,bindings:{power:null,up:null,down:null},message:'',lastSignal:null};
  const status = {version:'0.4.1',now:Date.now(),power:false,subtitles:false,current:null,selected:1,approvedCount:0,mediaCount:0,player:{backend:'remote-pi',connected:true,receiverVersion:'0.4.1'},demo:{running:false,error:''},scan:{running:false,errors:[]},channels:Array.from({length:200},(_,i)=>({channel:i+1,untuned:true})),tools:{},addresses:[],controlUrls:[],sources:[],guideMusic:{configured:true,filename:'theme.mp3',volume:100},ir};
  const context = vm.createContext({document:{getElementById:id=>nodes.get(id),querySelectorAll:selector=>selector==='[data-digit]'?[...digits.values()]:[],querySelector:selector=>controls.get(selector),addEventListener(){},activeElement:null},location:{port:'8778',reload(){reloads++;}},setInterval(){},setTimeout(){},clearTimeout(){},console,
    fetch:async (url,options={})=>{
      if(url==='/api/control')dialRequests.push(JSON.parse(options.body));
      if(url==='/api/guide-music/volume'){const data=JSON.parse(options.body);requests.push({volume:data.volume});status.guideMusic.volume=data.volume;return {ok:true,status:200,json:async()=>({ok:true,guideMusic:status.guideMusic})};}
      if(url==='/api/system/power'){const data=JSON.parse(options.body);requests.push({systemPower:data.action});return {ok:true,status:202,json:async()=>({ok:true,action:data.action})};}
      if(url==='/api/ir') {
        const data=JSON.parse(options.body); requests.push(data);
        if(data.operation==='enable') ir.enabled=data.enabled;
        if(data.operation==='learn') ir.learning={action:data.action,expiresAt:Date.now()+30000};
        if(data.operation==='cancel') ir.learning=null;
        if(data.operation==='forget') ir.bindings[data.action]=null;
        if(data.operation==='defaults') ir.bindings.power={label:'NECX / 0x86050f'};
      }
      return {ok:true,status:200,json:async()=>url==='/api/ir'?ir:status};
    }});
  vm.runInContext(source,context); await new Promise(resolve=>setImmediate(resolve));
  assert.equal(nodes.get('ir-setup').hidden,false);
  assert.equal(nodes.get('ir-body').hidden,true,'IR controls must stay hidden until Enable IR is checked');
  assert.equal(nodes.get('build-version').textContent,'v0.4.1');
  nodes.get('ir-enabled').checked=true;
  await nodes.get('ir-enabled').listeners.change({target:nodes.get('ir-enabled')});
  await new Promise(resolve=>setImmediate(resolve));
  assert.deepEqual(requests[0],{operation:'enable',enabled:true});
  assert.equal(nodes.get('ir-body').hidden,false,'checking Enable IR must reveal IR controls');
  for(const action of ['power','up','down','last','guide','subtitles',...Array.from({length:10},(_,i)=>'digit-'+i)]) {
    const learn=controls.get(`[data-ir-learn="${action}"]`);
    assert.equal(learn.disabled,false);
    nodes.get('ir-setup').listeners.click({target:learn}); await new Promise(resolve=>setImmediate(resolve));
    assert.deepEqual(requests.at(-1),{operation:'learn',action});
    assert.equal(nodes.get('ir-learning').hidden,false); assert.match(nodes.get('ir-prompt').textContent,/physical remote/);
    nodes.get('ir-cancel').listeners.click(); await new Promise(resolve=>setImmediate(resolve));
    assert.equal(nodes.get('ir-learning').hidden,true);
  }
  ir.bindings.power={label:'NEC / 0x10'}; vm.runInContext('renderIr()',context);
  assert.equal(nodes.get('ir-code-power').textContent,'Assigned');
  vm.runInContext("irSelected='power'",context);
  nodes.get('ir-forget-selected').listeners.click(); await new Promise(resolve=>setImmediate(resolve));
  assert.deepEqual(requests.at(-1),{operation:'forget',action:'power'});
  assert.equal(nodes.get('ir-code-power').textContent,'Not assigned');
  await nodes.get('ir-restore-defaults').listeners.click(); await new Promise(resolve=>setImmediate(resolve));
  assert.deepEqual(requests.at(-1),{operation:'defaults'});
  assert.equal(nodes.get('ir-code-power').textContent,'Assigned');
  nodes.get('guide-music-volume').value='45';
  await nodes.get('guide-music-volume').listeners.change(); await new Promise(resolve=>setImmediate(resolve));
  assert.deepEqual(requests.at(-1),{volume:45});
  assert.equal(nodes.get('guide-music-volume-value').textContent,'45%');
  for(const digit of '029'){digits.get(digit).listeners.click();await new Promise(resolve=>setImmediate(resolve));}
  assert.deepEqual(dialRequests.map(r=>r.action),['digit-0','digit-2','digit-9']);
  await nodes.get('last-channel').listeners.click();
  await nodes.get('guide-channel').listeners.click();
  await nodes.get('subtitles-toggle').listeners.click();
  assert.deepEqual(dialRequests.slice(-3).map(r=>r.action),['last','guide','subtitles']);
  status.subtitles=true;vm.runInContext('render()',context);
  assert.equal(nodes.get('subtitles-toggle').attrs['aria-pressed'],'true');
  await nodes.get('system-reboot').listeners.click();
  assert.deepEqual(requests.at(-1),{systemPower:'reboot'});
  assert.equal(nodes.get('system-poweroff').disabled,true);
  status.keypad='4';vm.runInContext('render()',context);
  assert.equal(nodes.get('digit-buffer').textContent,'4_');
  status.keypad='02';vm.runInContext('render()',context);
  assert.equal(nodes.get('digit-buffer').textContent,'02_');
  nodes.get('remote-only-toggle').listeners.click();
  assert.equal(nodes.get('mobile-remote-bar').hidden,false);
  nodes.get('exit-remote-only').listeners.click();
  assert.equal(nodes.get('mobile-remote-bar').hidden,true);
  status.version='0.4.4';vm.runInContext('render()',context);
  assert.equal(reloads,1,'an updated backend must reload the browser assets too');
});
