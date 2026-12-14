import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { exec, findTool } from '../src/tools.mjs';

export async function makeDemo(root, target = path.join(root, 'runtime', 'demo'), seconds = 90) {
  const ffmpeg = findTool('ffmpeg', root);
  if (!ffmpeg) throw new Error('ffmpeg is missing. Add it to the Windows PATH or use your own H.264 videos.');
  await fs.mkdir(target, { recursive: true });
  const definitions = [['Signal A - Amber', '0xd38b33', 220], ['Signal B - Ocean', '0x176e95', 330], ['Signal C - Moss', '0x47774b', 440]];
  for (const [name, color, frequency] of definitions) {
    const file = path.join(target, `${name}.mp4`);
    try { await fs.access(file); continue; } catch {}
    await exec(ffmpeg, ['-hide_banner', '-loglevel', 'error', '-y', '-f', 'lavfi', '-i',
      `color=c=${color}:s=1920x1080:r=24`, '-f', 'lavfi', '-i', `sine=frequency=${frequency}:sample_rate=44100`,
      '-t', String(seconds), '-af', 'volume=0.02', '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '30',
      '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '64k', '-movflags', '+faststart', file],
      { timeout: 180000, windowsHide: true, maxBuffer: 1024 * 1024 });
  }
  return target;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const root = path.resolve(fileURLToPath(new URL('..', import.meta.url)));
  makeDemo(root).then(dir => console.log(`Demo clips ready: ${dir}\nAdd this folder in the Library tab and approve it.`))
    .catch(e => { console.error(e.message); process.exitCode = 1; });
}
