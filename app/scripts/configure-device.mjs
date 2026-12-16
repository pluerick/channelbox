import fs from 'node:fs';
import path from 'node:path';
import {randomBytes} from 'node:crypto';
import {fileURLToPath} from 'node:url';
import {readJSON,readLibraryCatalog,writeJSON} from '../src/store.mjs';
import {Library} from '../src/library.mjs';

export function configureDevice(dataDir,configFile,{decoder,hwdec,defaultButtons=false}={}){
  const stateFile=path.join(dataDir,'state.json'),catalogFile=path.join(dataDir,'catalog.json');
  const state=readJSON(stateFile,{}),config=readJSON(configFile,{});
  state.version=1;state.secret ||= randomBytes(32).toString('hex');
  state.deviceToken ||= randomBytes(32).toString('hex');state.pairingCode ||= randomBytes(6).toString('hex').toUpperCase();
  const normalized=new Library(readLibraryCatalog(dataDir,state),null).data();
  if(fs.existsSync(catalogFile)){
    const {items,rejected,...libraryState}=normalized;
    state.library=libraryState;
    writeJSON(catalogFile,{version:1,items,rejected});
  }else{
    state.library=normalized;
  }
  state.settings={...state.settings,fullscreen:true};
  writeJSON(stateFile,state);
  const next={...config,server:'http://127.0.0.1:8779',token:state.deviceToken,port:8778,buttons:config.buttons??defaultButtons};
  if(decoder!==undefined){if(decoder)next.decoder=decoder;else delete next.decoder;}
  if(hwdec)next.hwdec=hwdec;
  writeJSON(configFile,next);fs.chmodSync(configFile,0o600);
  return {version:'0.5.25',media:normalized.items.length,pairingCode:state.pairingCode};
}
if(process.argv[1]&&path.resolve(process.argv[1])===fileURLToPath(import.meta.url)){
  const[dataDir,configFile,decoder,hwdec,buttonsArg]=process.argv.slice(2);
  if(!dataDir||!configFile)throw Error('Pass data and display configuration paths.');
  const result=configureDevice(dataDir,configFile,{decoder,hwdec,defaultButtons:buttonsArg==='true'});
  console.log(`Local app ready: ${result.media} H.264 files. Phone pairing code: ${result.pairingCode}`);
}
