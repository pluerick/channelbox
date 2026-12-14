import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {readJSON,readLibraryCatalog,writeJSON} from '../src/store.mjs';
import {CredentialVault} from '../src/secrets.mjs';
import {Library} from '../src/library.mjs';

export async function exportDevice(sourceDir,destDir){
  if(fs.existsSync(path.join(destDir,'state.json')))throw Error('Choose a new migration output directory.');
  const source=readJSON(path.join(sourceDir,'state.json'),null);
  if(!source)throw Error('The existing library state was not found.');
  const state=structuredClone(source);delete state.schedule;delete state.lastBootId;delete state.deviceToken;
  state.library=new Library(readLibraryCatalog(sourceDir,state),null).data();
  for(const entry of state.library.sources)if(entry.type!=='smb'){entry.enabled=false;entry.error='Choose this folder on the Pi after migration.';}
  writeJSON(path.join(destDir,'state.json'),state);
  const original=new CredentialVault(sourceDir),target=new CredentialVault(destDir,{platform:'linux'});
  let credentials=0;
  for(const entry of state.library.sources.filter(source=>source.type==='smb')){
    if(!original.has(entry.id))continue;
    if(original.entries[entry.id].format==='aes-gcm'&&!fs.existsSync(path.join(sourceDir,'private','device.key')))throw Error('The original credential key is missing; export stopped.');
    // Docker's vault uses AES on Windows too; read it with the matching format.
    const reader=original.entries[entry.id].format==='aes-gcm'?new CredentialVault(sourceDir,{platform:'linux'}):original;
    await target.set(entry.id,await reader.get(entry.id));credentials++;
  }
  return {media:state.library.items.length,credentials,irBindings:Object.keys(state.ir?.bindings||{}).length};
}
if(process.argv[1]&&path.resolve(process.argv[1])===fileURLToPath(import.meta.url)){
  const[source,dest]=process.argv.slice(2);if(!source||!dest)throw Error('Pass source and destination directories.');
  console.log(JSON.stringify(await exportDevice(source,dest)));
}
