import fs from 'node:fs';
import path from 'node:path';
import {createDecipheriv,createHash} from 'node:crypto';
import {fileURLToPath} from 'node:url';
import {readJSON,readLibraryCatalog,writeJSON} from '../src/store.mjs';
import {Library} from '../src/library.mjs';
import {CredentialVault} from '../src/secrets.mjs';

export async function seedDevelopment(sourceDir,destDir,{vaultFactory=dir=>new CredentialVault(dir)}={}){
  if(path.resolve(sourceDir).toLowerCase()===path.resolve(destDir).toLowerCase())throw Error('Development data must have its own directory.');
  const stateFile=path.join(destDir,'state.json');if(fs.existsSync(stateFile))return {created:false,credentials:0,warnings:0};
  const source=readJSON(path.join(sourceDir,'state.json'),{}),library=new Library(structuredClone(readLibraryCatalog(sourceDir,source)||{sources:[],items:[]}),null).data();
  const windowsPath=value=>{
    if(typeof value!=='string')return value;
    if(value.startsWith('/data/')){const resolved=path.resolve(sourceDir,value.slice(6));if(!resolved.toLowerCase().startsWith(path.resolve(sourceDir).toLowerCase()+path.sep))throw Error('Invalid container media path.');return resolved;}
    return value;
  };
  for(const s of library.sources){
    s.online=null;delete s.error;
    if(s.type==='smb'&&s.caseInsensitiveIds===undefined){
      const item=library.items.find(item=>item.sourceId===s.id),value=item?`${s.id}/${item.path}`:'';
      const digest=text=>createHash('sha256').update(text).digest('hex').slice(0,24);
      s.caseInsensitiveIds=item?digest(value)!==item.id&&digest(value.toLowerCase())===item.id:process.platform==='win32';
    }
    if(s.type!=='smb'){s.path=windowsPath(s.path);if(process.platform==='win32'&&s.path?.startsWith('/')){s.enabled=false;s.error='This container path is unavailable on Windows.';}}
  }
  for(const item of library.items){const changed=windowsPath(item.path);if(changed!==item.path){item.path=changed;item.id=createHash('sha256').update(`${item.sourceId}/${item.path}`.toLowerCase()).digest('hex').slice(0,24);}item.online=null;}
  // Copy library preferences only. Browser/device keys and IR control of the Pi
  // are intentionally not part of the independent development environment.
  writeJSON(stateFile,{version:1,power:true,settings:{fullscreen:false,zipCode:source.settings?.zipCode||''},library});
  const entries=readJSON(path.join(sourceDir,'private','credentials.json'),{}),target=vaultFactory(destDir);let credentials=0,warnings=0;
  for(const s of library.sources.filter(s=>s.type==='smb')){
    const record=entries[s.id];if(!record)continue;
    try{
      let password;
      if(record.format==='aes-gcm'){
        const key=fs.readFileSync(path.join(sourceDir,'private','device.key'));
        const decipher=createDecipheriv('aes-256-gcm',key,Buffer.from(record.iv,'base64'));
        decipher.setAAD(Buffer.from(s.id));decipher.setAuthTag(Buffer.from(record.tag,'base64'));
        password=JSON.parse(Buffer.concat([decipher.update(Buffer.from(record.data,'base64')),decipher.final()]).toString('utf8')).password;
      }else password=await vaultFactory(sourceDir).get(s.id);
      await target.set(s.id,password);credentials++;
    }catch{warnings++;}
  }
  return {created:true,credentials,warnings,media:library.items.length};
}
if(process.argv[1]&&path.resolve(process.argv[1])===fileURLToPath(import.meta.url)){
  const [source,dest]=process.argv.slice(2);if(!source||!dest)throw Error('Pass production data and separate development data paths.');
  const result=await seedDevelopment(source,dest);
  console.log(result.created?`Created independent development library (${result.media} videos); ${result.credentials} share logins protected for this Windows user.`:'Using existing development library.');
  if(result.warnings)console.log('Re-enter unavailable share passwords in the development Library page.');
}
