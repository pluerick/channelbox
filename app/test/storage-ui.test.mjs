import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import vm from 'node:vm';

test('the USB browser displays drives, opens folders and puts the selected path into the source form',async()=>{
  const nodes=new Map();
  for(const id of ['source-type','storage-roots','storage-message','storage-folders','source-path','refresh-storage','open-storage','choose-storage']){
    nodes.set(id,{value:'',innerHTML:'',textContent:'',listeners:{},addEventListener(event,handler){this.listeners[event]=handler;}});
  }
  nodes.get('source-type').value='usb';
  const requests=[];
  const context=vm.createContext({$:id=>nodes.get(id),esc:value=>String(value).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;'),
    api:async endpoint=>{requests.push(endpoint);return endpoint==='storage'?{roots:[{kind:'sd',path:'/home/rplue/Media',label:'SD'},{kind:'usb',path:'/media/channelbox/id',label:'USB <Movies>'}],warnings:[]}:
      {path:'/media/channelbox/id/TV',parent:'/media/channelbox/id',folders:[{name:'A Show',path:'/media/channelbox/id/TV/A Show'}]};}});
  vm.runInContext(await fs.readFile(new URL('../public/storage.js',import.meta.url),'utf8'),context);
  await vm.runInContext('refreshStorage()',context);
  assert.match(nodes.get('storage-roots').innerHTML,/USB &lt;Movies>/);assert.ok(!nodes.get('storage-roots').innerHTML.includes('value="/home/'));
  await vm.runInContext("browseStorage('/media/channelbox/id/TV')",context);
  assert.match(nodes.get('storage-folders').innerHTML,/A Show/);
  nodes.get('choose-storage').listeners.click();assert.equal(nodes.get('source-path').value,'/media/channelbox/id/TV');
  assert.equal(requests.length,2);
});
