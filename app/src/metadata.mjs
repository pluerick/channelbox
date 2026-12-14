import path from 'node:path';
const clean = value => typeof value === 'string' ? value.replace(/[\x00-\x1f]/g, ' ').trim().slice(0,240) : '';
const TV_FOLDER = /^(?:tv|television|tv[\s._-]*(?:shows|series))$/i;

function mediaPath(value) {
  let file = value || '';
  if (/^[a-z][a-z0-9+.-]*:\/\//i.test(file)) {
    try { file = new URL(file).pathname; } catch {}
  }
  file = file.replaceAll('\\', '/');
  try { file = decodeURIComponent(file); } catch {}
  return file;
}

function seriesFromPath(file) {
  const folders = mediaPath(file).split('/').filter(Boolean).slice(0, -1);
  const season = folders.findLastIndex(folder => /^(?:(?:season|series)[\s._-]*|s)\d{1,3}\b/i.test(folder));
  if (season > 0 && !TV_FOLDER.test(folders[season - 1])) return clean(folders[season - 1]);
  const root = folders.findLastIndex(folder => TV_FOLDER.test(folder));
  return root >= 0 && root + 1 < folders.length ? clean(folders[root + 1]) : '';
}

function seriesIdentity(name) {
  return name.normalize('NFKC').toLocaleLowerCase('en-US')
    .replace(/['\u2019]/g, '').replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
}

function collectionFromFilename(file) {
  const filename = path.posix.basename(mediaPath(file));
  const match = filename.match(/^(.*?)\s+[-\u2013]\s+(?:Movie|Film|Special|OVA)\s+\d+[a-z]?(?=$|[\W_])/i);
  return clean(match?.[1]);
}

export function filenameTitle(item) {
  let name = path.posix.basename(mediaPath(item.remotePath || item.path));
  name = name.replace(/\.(?:mp4|mkv|avi|mov|m4v|ts|m2ts|webm|mpg|mpeg|wmv)$/i, '');
  name = clean(name.replace(/[._]+/g, ' ').replace(/\s+/g, ' '));
  return name || clean(item.title) || 'Untitled video';
}
export function metadataFromTags(tags = {}, file = '') {
  const t = Object.fromEntries(Object.entries(tags).map(([k,v]) => [k.toLowerCase(), clean(String(v))]));
  const filename=path.posix.basename(mediaPath(file));
  const match = filename.match(/^(.*?)(?:[\s._-]+|^)S(\d{1,3})[\s._-]*E(\d{1,4})(?=$|[\W_])/i)
    || filename.match(/^(.*?)(?:[\s._-]+|^)(\d{1,2})x(\d{1,3})(?=$|[\W_])/i);
  const show = t.show || t.tvshow || t.series || t.series_name || (match ? match[1].replace(/[._-]+/g,' ').trim() : '');
  const number=values=>values.filter(v=>v!==undefined&&v!==null&&v!=='').map(Number).find(n=>Number.isInteger(n)&&n>=0)??null;
  const season = number([t.season_number,t.season,match?.[2]]);
  const episode = number([t.episode_sort,t.episode_id,t.episode,match?.[3]]);
  const title = t.title || '';
  return { metadataVersion:1, metadata:{show,title,season,episode,year:(t.date||t.year||'').match(/\d{4}/)?.[0]||null,source:title || t.show || t.tvshow || t.series ? 'tags' : match ? 'filename' : 'none'} };
}
export function mediaMetadata(item) {
  const file = item.remotePath || item.path || '';
  const inferred = metadataFromTags({},file).metadata;
  const m = item.metadata || inferred;
  const show=clean(m.show), title=clean(m.title);
  const hasSeason=Number.isInteger(m.season),hasEpisode=Number.isInteger(m.episode);
  const code=hasEpisode ? `${hasSeason ? 'S'+String(m.season).padStart(2,'0') : ''}E${String(m.episode).padStart(2,'0')}` : '';
  const displayTitle=show ? [show,code,title && title !== show ? title : ''].filter(Boolean).join(' - ') : title || filenameTitle(item);
  const fileKey=String(item.path || item.id).replaceAll('\\','/').replace(/\/+$/,'');
  // Cached entries can have empty metadata even though the filename identifies
  // the episode. Infer grouping at selection time so no media rescan is needed.
  const collection = collectionFromFilename(file);
  const folderSeries = seriesFromPath(file);
  const series = show || inferred.show || collection || folderSeries;
  const identity = seriesIdentity(series);
  const season = hasSeason ? m.season : inferred.season;
  const episode = hasEpisode ? m.episode : inferred.episode;
  const movieFolder = mediaPath(file).split('/').slice(0,-1).some(folder => /^(?:movies?|films?)$/i.test(folder));
  const television = !collection && Boolean(show || inferred.show || Number.isInteger(episode) || (folderSeries && !movieFolder));
  const contentKey=identity&&Number.isInteger(season)&&Number.isInteger(episode)?`episode:${identity}/${season}/${episode}`:!show&&title?`movie:${title.toLowerCase()}/${m.year||''}`:null;
  return {displayTitle,contentKey,mediaType:television ? 'tv' : 'movie',seriesKey:identity ? 'show:'+identity : 'file:'+fileKey,
    fileKey:/^smb:|^[a-z]:\//i.test(fileKey) ? fileKey.toLowerCase() : fileKey};
}
