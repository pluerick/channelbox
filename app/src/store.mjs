import fs from 'node:fs';
import path from 'node:path';

export function readJSON(file, fallback) {
  if (!fs.existsSync(file)) return fallback;
  try { return JSON.parse(fs.readFileSync(file, 'utf8')); }
  catch (error) { throw new Error(`Cannot read ${file}. Restore its .bak copy before starting. ${error.message}`); }
}

export function readLibraryCatalog(dataDir, state = {}) {
  const catalog = readJSON(path.join(dataDir, 'catalog.json'), null);
  if (!catalog) return state.library;
  return {
    ...(state.library || {}),
    sources: state.library?.sources ?? catalog.sources ?? [],
    items: catalog.items ?? state.library?.items ?? [],
    rejected: catalog.rejected ?? state.library?.rejected ?? [],
  };
}

export function writeJSON(file, value, { backup = true, sync = true } = {}) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const tmp = `${file}.tmp`;
  const fd = fs.openSync(tmp, 'w', 0o600);
  try {
    fs.writeFileSync(fd, JSON.stringify(value, null, 2));
    if (sync) fs.fsyncSync(fd);
  }
  finally { fs.closeSync(fd); }
  if (backup && fs.existsSync(file)) fs.copyFileSync(file, `${file}.bak`);
  fs.renameSync(tmp, file);
}
