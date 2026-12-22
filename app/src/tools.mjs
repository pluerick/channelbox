import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { metadataFromTags } from './metadata.mjs';
export const exec = promisify(execFile);

export function findTool(name, root) {
  const suffix = process.platform === 'win32' ? '.exe' : '';
  const explicit = process.env[`CHANNELBOX_${name.toUpperCase()}`];
  const paths = [explicit, path.join(root, 'tools', name + suffix)];
  for (const dir of (process.env.PATH || '').split(path.delimiter)) paths.push(path.join(dir, name + suffix));
  return paths.filter(Boolean).find(p => fs.existsSync(p)) || null;
}

export async function probe(file, ffprobe, {background=false,signal}={}) {
  if (!ffprobe) throw new Error('ffprobe is missing. Run the Pi installer or add ffprobe to the Windows PATH.');
  const task = exec(ffprobe, ['-v', 'error', '-threads','1', '-show_entries',
    'format=duration:format_tags:stream=codec_type,codec_name,width,height:stream_tags', '-of', 'json', file],
    { timeout: 45000, maxBuffer: 1024 * 1024, windowsHide: true, ...(signal ? { signal } : {}) });
  if(background&&process.platform==='linux'&&task.child?.pid){
    try{os.setPriority(task.child.pid,10);}catch{} // Exit races need no retry.
  }
  const {stdout}=await task;
  const info = JSON.parse(stdout), video = info.streams?.find(s => s.codec_type === 'video');
  const duration = Number(info.format?.duration);
  if (!video || !Number.isFinite(duration) || duration <= 0.1) throw new Error('No video stream with a usable duration.');
  return { duration, codec: video.codec_name, width: video.width, height: video.height,
    ...metadataFromTags({ ...video.tags, ...info.format?.tags }, file) };
}
