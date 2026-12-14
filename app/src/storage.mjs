import fs from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import {exec} from './tools.mjs';

export class Storage {
  constructor({platform=process.platform,home=os.homedir(),run=exec,discover}={}){
    Object.assign(this,{platform,home,run,discover});
  }
  async roots(){
    if(this.discover)return {roots:await this.discover(),warnings:[]};
    const roots=[],warnings=[];
    if(this.platform==='win32'){
      const script="Get-CimInstance Win32_LogicalDisk | Where-Object {$_.DriveType -in 2,3} | Select-Object DeviceID,VolumeName,DriveType | ConvertTo-Json -Compress";
      try{
        const {stdout}=await this.run('powershell.exe',['-NoProfile','-NonInteractive','-Command',script],{windowsHide:true,timeout:10000,maxBuffer:1048576});
        const value=JSON.parse(stdout||'[]');
        for(const disk of Array.isArray(value)?value:[value])roots.push({path:disk.DeviceID+'\\',kind:disk.DriveType===2?'usb':'local',label:disk.VolumeName||disk.DeviceID});
      }catch{warnings.push('Drive discovery failed. You can still enter a local folder path.');}
    }else{
      roots.push({path:path.join(this.home,'Media'),kind:'sd',label:'SD card — Media'},
        {path:this.home,kind:'sd',label:'SD card — home folder'});
      try{
        const helper=process.env.CHANNELBOX_MEDIA_HELPER||'/opt/channelbox/pi/media-helper.py';
        const {stdout}=await this.run('sudo',['-n',helper],{timeout:15000,maxBuffer:1048576});
        const devices=JSON.parse(stdout);roots.push(...devices.roots);warnings.push(...devices.warnings);
      }catch{warnings.push('USB discovery is unavailable. Run the Pi installer, or enter an already mounted folder path.');}
    }
    const available=[];
    for(const root of roots){try{if((await fs.stat(root.path)).isDirectory())available.push(root);}catch{}}
    return {roots:available,warnings};
  }
  async browse(requested){
    if(typeof requested!=='string'||requested.includes('\0')||!path.isAbsolute(requested))throw Error('Choose a device folder.');
    const {roots}=await this.roots(),real=await fs.realpath(requested);
    const allowed=await Promise.all(roots.map(async root=>{try{return await fs.realpath(root.path);}catch{return null;}}));
    const inside=allowed.some(root=>root&&(path.relative(root,real)===''||!path.relative(root,real).startsWith('..'+path.sep)&&!path.isAbsolute(path.relative(root,real))&&path.relative(root,real)!=='..'));
    if(!inside)throw Error('That folder is outside the available device drives.');
    const entries=await fs.readdir(real,{withFileTypes:true});
    const folders=entries.filter(entry=>entry.isDirectory()&&!entry.isSymbolicLink()&&!entry.name.startsWith('.'))
      .map(entry=>({name:entry.name,path:path.join(real,entry.name)})).sort((a,b)=>a.name.localeCompare(b.name));
    return {path:real,parent:allowed.includes(real)?null:path.dirname(real),folders:folders.slice(0,2000)};
  }
  async mounted(root){return (await this.roots()).roots.some(item=>item.kind==='usb'&&path.resolve(item.path)===path.resolve(root));}
  async classify(folder){
    const roots=(await this.roots()).roots;
    return roots.find(root=>{
      const relative=path.relative(root.path,folder);
      return root.kind==='usb'&&(relative===''||relative!=='..'&&!relative.startsWith('..'+path.sep)&&!path.isAbsolute(relative));
    });
  }
}
