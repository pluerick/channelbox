const $ = id => document.getElementById(id);
let state, catalogue = [], page = 0, mediaLimit = 100, activeTab = 'remote', clockOffset = 0, toastTimer, librarySignature = '';
let editingSource = null;
let renderedVersion = null;
let irBusy = false, irSelected = null, controlEpoch = 0;
let tailscaleState = null, tailscaleBusy = false;
const IR_ACTIONS = ['power','up','down','last','guide','subtitles',...Array.from({length:10},(_,i)=>'digit-'+i)];
const irName = action => ({power:'Power','new-lineup':'Fresh lineup',up:'Channel up',down:'Channel down',last:'Last channel',guide:'TV Guide',subtitles:'Subtitles (CC)'}[action] || 'Digit '+action.slice(-1));
let remoteOnly = (typeof location !== 'undefined' && (location.pathname === '/remote' || /(?:^|[?&])view=remote(?:&|$)/.test(location.search || '')));
function applyRemoteOnly() {
  if (typeof document !== 'undefined' && document.body?.classList) document.body.classList.toggle('remote-only', remoteOnly);
  if ($('mobile-remote-bar')) $('mobile-remote-bar').hidden = !remoteOnly;
  if ($('remote-only-toggle')) $('remote-only-toggle').textContent = remoteOnly ? 'Full view' : 'Phone remote';
  if (remoteOnly && activeTab !== 'remote') {
    activeTab = 'remote';
    document.querySelectorAll('.tab').forEach(b => b.classList.toggle('active', b.dataset.tab === 'remote'));
    document.querySelectorAll('.panel').forEach(panel => { panel.hidden = panel.id !== 'remote'; });
  }
  if (typeof history !== 'undefined' && history.replaceState && typeof location !== 'undefined') {
    const target = remoteOnly ? '/remote' : '/';
    if (location.pathname !== target) history.replaceState(null, '', target);
  }
}
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const clock = seconds => { seconds = Math.max(0, Math.floor(seconds || 0)); const h = Math.floor(seconds / 3600); return `${h ? `${h}:` : ''}${String(Math.floor(seconds / 60) % 60).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`; };
function toast(message) { $('toast').textContent = message; $('toast').hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => { $('toast').hidden = true; }, 5500); }
async function api(endpoint, data) {
  const response = await fetch(`/api/${endpoint}`, data === undefined ? { cache: 'no-store' } : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) });
  const result = await response.json();
  if (!response.ok) throw Error(result.error || 'Request failed.');
  return result;
}
async function action(action, channel) {
  const epoch = ++controlEpoch;
  if(state && state.power && (action==='up'||action==='down'||action==='tune')) {
    state.selected = action==='tune' ? channel : ((state.selected-1+(action==='up'?1:-1)+200)%200)+1;
    state.current = state.channels[state.selected-1]; render();
  }
  try { const result = await api('control', { action, channel }); if(epoch===controlEpoch){state=result;render();} }
  catch (e) { toast(e.message); }
}
function progress(p) { return p ? Math.min(p.duration, Math.max(0, (Date.now() + clockOffset - p.startsAt) / 1000)) : 0; }
function renderClock() {
  $('screen-time').textContent = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  if (!state) return;
  const current = state.current;
  $('progress').style.width = state.power && current ? `${current.duration ? progress(current) / current.duration * 100 : 0}%` : '0';
  $('elapsed').textContent = state.power && current ? clock(progress(current)) : '--:--';
  $('duration').textContent = state.power && current ? clock(current.duration) : '--:--';
  document.querySelectorAll('[data-clock]').forEach(el => {
    const channel = state.channels[Number(el.dataset.clock) - 1];
    if (channel.kind==='video') el.textContent = `${clock(progress(channel))} / ${clock(channel.duration)}`;
  });
}
function render() {
  if (!state) return;
  if(renderedVersion && renderedVersion!==state.version){location.reload();return;}
  renderedVersion=state.version;
  const development=state.environment==='development';
  if($('build-version')) $('build-version').textContent=(development?'DEV v':'v')+state.version;
  $('screen-label').textContent=development?'WINDOWS PREVIEW':'HDMI OUTPUT';
  if($('playback-help'))$('playback-help').textContent=development?'Video plays in the ChannelBox Dev window on this PC.':'These controls operate the TV connected to your Pi. The Pi plays H.264 files directly from USB, SD card, or SMB.';
  if($('network-help'))$('network-help').textContent=development?'This development preview is controlled from this PC at http://localhost:8780/.':'The Pi runs independently. Keep your phone on the same Wi-Fi network.';
  clockOffset = state.now - Date.now();
  $('connection').textContent = 'Device connected'; $('connection').parentElement.classList.add('online');
  const current = state.current, on = state.power;
  $('digit-buffer').textContent = state.keypad ? state.keypad.padEnd(Number(state.keypad[0]) > 2 ? 2 : 3,'_') : '---';
  if ($('mobile-channel')) $('mobile-channel').textContent = String(state.selected).padStart(3, '0');
  if ($('mobile-title')) $('mobile-title').textContent = on && current ? current.title : 'Standby';
  if ($('mobile-dot')) $('mobile-dot').classList.toggle('live', on);
  if(document.activeElement!==$('zip-code')) $('zip-code').value = state.settings?.zipCode || '';
  const music = state.guideMusic || {};
  if ($('guide-music-status')) $('guide-music-status').textContent = music.configured ? `Active track: ${music.filename || 'guide-music.mp3'}` : 'No background music uploaded.';
  if ($('guide-music-remove')) $('guide-music-remove').hidden = !music.configured;
  const musicVol = Number.isFinite(music.volume) ? music.volume : 100;
  if ($('guide-music-volume') && document.activeElement !== $('guide-music-volume')) $('guide-music-volume').value = String(musicVol);
  if ($('guide-music-volume-value') && document.activeElement !== $('guide-music-volume')) $('guide-music-volume-value').textContent = `${musicVol}%`;
  if ($('update-status')) $('update-status').textContent = `Installed version: v${state.version}`;
  $('fullscreen').hidden = state.player.backend === 'local-pi';
  $('on-air').textContent = on ? '● ON AIR' : 'STANDBY'; $('on-air').classList.toggle('live', on);
  $('screen').classList.toggle('standby', !on); $('channel-number').textContent = String(state.selected).padStart(3, '0');
  $('screen-kicker').textContent = on ? `YOU’RE WATCHING · CH ${String(state.selected).padStart(3, '0')}` : 'READY WHEN YOU ARE';
  $('title').textContent = on && current ? current.title : 'Your collection, on the air.';
  $('screen-description').textContent = !on ? 'Press power to resume your lineup.' : current?.kind==='empty' ? 'Add more approved videos to fill this channel.' : current?.kind==='guide' ? 'Your live lineup, weather, and headlines.' : 'Already in progress. The other channels keep going.';
  $('video-info').textContent = on && current ? `${current.width || '?'} × ${current.height || '?'} · ${(current.codec || '').toUpperCase()} · ${state.player.backend.toUpperCase()}` : 'Video plays on the connected screen';
  $('power').classList.toggle('on', on); $('power-label').textContent = on ? 'Turn off' : 'Turn on';
  const subsOn = Boolean(state.subtitles);
  if ($('subtitles-toggle')) {
    $('subtitles-toggle').classList.toggle('active', subsOn);
    $('subtitles-toggle').setAttribute?.('aria-pressed', String(subsOn));
  }
  if ($('system-power-controls')) $('system-power-controls').hidden = development;
  renderTailscale();
  $('welcome').hidden = state.mediaCount > 0 && !state.demo.running;
  $('make-demo').hidden=!development; $('make-demo').disabled = state.demo.running; $('make-demo').textContent = state.demo.running ? 'Making test signals…' : 'Create demo clips';
  const error = state.error || state.player.error || state.demo.error || (state.player.backend === 'missing' ? 'Video player missing. Install mpv, then restart ChannelBox.' : state.player.backend === 'simulation' ? 'Simulation mode: clocks work, but no video is being played.' : '');
  $('playback-error').hidden = !error; $('playback-error').textContent = error;
  renderGuide(); renderClock(); renderIr();
  $('scan-status').hidden = !state.scan.running && !state.scan.errors.length;
  $('scan-status').textContent = state.scan.running ? `Scanning · ${state.scan.checked} videos checked · ${state.scan.current}` : state.scan.errors.slice(0, 4).join('\n');
  $('rescan').disabled = state.scan.running; $('rescan').textContent = state.scan.running ? 'Scanning…' : 'Rescan sources';
  if ($('stop-scan')) {
    $('stop-scan').hidden = !state.scan.running;
    if (!state.scan.running) { $('stop-scan').disabled = false; $('stop-scan').textContent = 'Stop scan'; }
  }
  const urls = development?['http://localhost:8780/']:state.controlUrls?.length ? state.controlUrls : state.addresses.map(ip => `http://${ip}:${location.port || '80'}`);
  $('addresses').innerHTML = urls.filter(url => /^https?:\/\//.test(url)).map(url => {
    const clean = url.replace(/\/$/, '');
    return `<a class="address" href="${esc(url)}">${esc(url)}</a><a class="address" href="${esc(clean + '/remote')}">${esc(clean + '/remote')} (Phone remote)</a>`;
  }).join('') || '<p>No LAN address detected.</p>';
  const rows = [['App software', state.version], ['Display software', state.player.receiverVersion || 'Not reported'], ['Player', state.player.backend], ['Decoder',state.player.decoder||'Automatic'], ['Status', state.player.connected ? 'Connected' : 'Idle / disconnected'], ['Approved videos', state.approvedCount], ['H.264 videos', state.mediaCount], ['Skipped files', state.rejectedCount||0], ['Metadata scanner', state.tools.ffprobe ? 'Ready' : 'ffprobe missing'], ['Test clip generator', state.tools.ffmpeg ? 'Ready' : 'ffmpeg missing'], ['Network shares', state.tools.rclone ? 'Ready' : 'Run setup to add SMB support']];
  if (Number.isFinite(state.player.cpuTempC)) rows.push(['Pi temperature', `${state.player.cpuTempC.toFixed(1)} °C (${Math.round(state.player.cpuTempC * 9 / 5 + 32)} °F)`]);
  if (Number.isFinite(state.player.wifiSignalDbm)) rows.push(['Wi-Fi signal', `${state.player.wifiSignalDbm} dBm`]);
  if(development)rows.splice(1,1,['Environment','Windows development preview']);
  if(!development){const i=rows.findIndex(row=>row[0]==='Test clip generator');if(i>=0)rows.splice(i,1);}
  $('diagnostics').innerHTML = rows.map(([label, value]) => `<div><dt>${esc(label)}</dt><dd>${esc(value)}</dd></div>`).join('');
  const signature = JSON.stringify([state.scan.running, state.scan.finished, state.mediaCount, state.approvedCount, state.sources]);
  if (activeTab === 'library' && signature !== librarySignature) { librarySignature = signature; void loadLibrary(); }
}
function irKey(action, text) {
  return `<button type="button" data-ir-learn="${action}" aria-label="Learn ${irName(action)}"><span>${text}</span><small id="ir-code-${action}">Not assigned</small></button>`;
}
$('ir-handset').innerHTML = `<div class="ir-top">${irKey('power','&#x23FB;')}<div class="ir-rocker">${irKey('up','CH +')}${irKey('down','CH -')}</div></div><div class="number-pad">${[1,2,3,4,5,6,7,8,9,0].map(n=>irKey('digit-'+n,n)).join('')}</div><div class="ir-extras">${irKey('last','LAST')}${irKey('guide','GUIDE')}${irKey('subtitles','CC')}</div>`;
function renderIr() {
  const ir=state?.ir; $('ir-setup').hidden=!ir; if(!ir)return;
  $('ir-enabled').checked=ir.enabled; $('ir-enabled').disabled=irBusy;
  if ($('ir-body')) $('ir-body').hidden = !ir.enabled;
  $('ir-status').textContent=!ir.enabled?'IR is off. Saved assignments are kept.':ir.error||(ir.ready?'Receiver ready. Click a remote button to teach it.':'Waiting for the Pi IR receiver.');
  for(const action of IR_ACTIONS){
    const binding=ir.bindings[action],button=document.querySelector(`[data-ir-learn="${action}"]`);
    button.disabled=irBusy||!ir.enabled||!ir.ready||Boolean(ir.learning);
    button.classList.toggle('assigned',Boolean(binding));button.classList.toggle('listening',ir.learning?.action===action);
    button.classList.toggle('selected',irSelected===action);
    $('ir-code-'+action).textContent=ir.learning?.action===action?'Listening...':binding?'Assigned':'Not assigned';
    button.title=binding?binding.label:'Click to learn '+irName(action);
  }
  $('ir-learning').hidden=!ir.learning;
  if(ir.learning){const seconds=Math.max(0,Math.ceil((ir.learning.expiresAt-Date.now()-clockOffset)/1000));$('ir-prompt').textContent=`Press ${irName(ir.learning.action)} on the physical remote. ${seconds}s remaining.`;}
  $('ir-cancel').disabled=irBusy;
  $('ir-selection-label').textContent=irSelected?irName(irSelected)+': '+(ir.bindings[irSelected]?.label||'Not assigned'):'Select a button to learn it.';
  $('ir-forget-selected').disabled=irBusy||!irSelected||!ir.bindings[irSelected]||Boolean(ir.learning);
  if ($('ir-restore-defaults')) $('ir-restore-defaults').disabled=irBusy||!ir.enabled||Boolean(ir.learning);
  $('ir-result').textContent=ir.message;
  const signal=ir.lastSignal;
  $('ir-last').textContent=signal&&Date.now()+clockOffset-signal.at<12000?`Last signal: ${signal.label}${signal.action?' - '+irName(signal.action):''}`:'';
}
async function irSetting(data) {
  irBusy = true; renderIr();
  try { state.ir = await api('ir', data); }
  catch (error) { toast(error.message); }
  finally { irBusy = false; renderIr(); }
}
$('ir-enabled').addEventListener('change', event => { void irSetting({operation:'enable',enabled:event.target.checked}); });
$('ir-cancel').addEventListener('click', () => { void irSetting({operation:'cancel'}); });
$('ir-setup').addEventListener('click', event => {
  const learn = event.target.closest('[data-ir-learn]'), forget = event.target.closest('[data-ir-forget]');
  if (learn) { irSelected=learn.dataset.irLearn; void irSetting({operation:'learn',action:irSelected}); }
  if (forget) void irSetting({operation:'forget',action:forget.dataset.irForget});
});
$('ir-forget-selected').addEventListener('click',()=>{if(irSelected)void irSetting({operation:'forget',action:irSelected});});
$('ir-restore-defaults')?.addEventListener('click',()=>{void irSetting({operation:'defaults'});});
function renderGuide() {
  const start = page * 20;
  $('guide-page').textContent = `${String(start + 1).padStart(3, '0')}—${String(start + 20).padStart(3, '0')}`;
  const html = state.channels.slice(start, start + 20).map(c => `<button class="channel-card ${c.kind==='empty' ? 'untuned' : ''} ${state.selected === c.channel ? 'selected' : ''}" data-channel="${c.channel}" aria-label="Tune channel ${c.channel}"><span class="ch">${String(c.channel).padStart(3, '0')}</span><span><strong>${esc(c.title || 'Untitled video')}</strong><small ${c.kind!=='video' ? '' : `data-clock="${c.channel}"`}>${c.kind==='guide'?'TV GUIDE':c.kind==='empty'?'NO UNIQUE FILE AVAILABLE':`${clock(progress(c))} / ${clock(c.duration)}`}</small></span></button>`).join('');
  // Retain focus while the one-second status refresh updates the guide.
  const focused = document.activeElement?.dataset.channel;
  $('guide').innerHTML = html;
  if (focused) $('guide').querySelector(`[data-channel="${focused}"]`)?.focus({ preventScroll: true });
}
async function poll() {
  const epoch=controlEpoch;
  try { const result=await api('status'); if(epoch===controlEpoch){state=result;render();} }
  catch (e) { $('connection').textContent = 'Device unavailable'; $('connection').parentElement.classList.remove('online'); }
  if (activeTab === 'device' && tailscaleState?.state === 'NeedsLogin' && !tailscaleBusy) void refreshTailscale();
}
function renderTailscale() {
  const card = $('tailscale-card');
  if (!card) return;
  const development = state?.environment === 'development';
  const supported = tailscaleState ? tailscaleState.supported !== false : !development;
  card.hidden = development || !supported;
  if (card.hidden) return;
  const ts = tailscaleState || {};
  const statusEl = $('tailscale-status');
  const authBox = $('tailscale-auth-box');
  const authLink = $('tailscale-auth-link');
  const browserBtn = $('tailscale-browser');
  const refreshBtn = $('tailscale-refresh');
  const disconnectBtn = $('tailscale-disconnect');
  const keyInput = $('tailscale-authkey');
  const keyBtn = $('tailscale-connect-key');
  const safeAuthUrl = typeof ts.authUrl === 'string' && ts.authUrl.startsWith('https://login.tailscale.com/') ? ts.authUrl : '';
  if (statusEl) {
    if (!tailscaleState) statusEl.textContent = 'Checking Tailscale status…';
    else if (!ts.installed) statusEl.textContent = 'Tailscale is not installed on this Pi yet. Run Software update to install it.';
    else if (ts.connected) {
      const label = [ts.ip, ts.dnsName || ts.hostname].filter(Boolean).join(' · ');
      statusEl.textContent = `Connected · ${label}${ts.tailnet ? ` (${ts.tailnet})` : ''}`;
    } else if (ts.state === 'NeedsLogin' && safeAuthUrl) {
      statusEl.textContent = 'Waiting for browser sign-in…';
    } else if (ts.state === 'NeedsLogin') {
      statusEl.textContent = 'Ready to sign in to Tailscale.';
    } else {
      statusEl.textContent = 'Not connected.';
    }
  }
  if (authBox && authLink) {
    authBox.hidden = !safeAuthUrl || Boolean(ts.connected);
    if (safeAuthUrl && !ts.connected) {
      authLink.href = safeAuthUrl;
      authLink.textContent = safeAuthUrl;
    }
  }
  const usable = Boolean(tailscaleState && ts.installed);
  if (browserBtn) {
    browserBtn.hidden = Boolean(ts.connected);
    browserBtn.disabled = tailscaleBusy || !usable;
  }
  if (refreshBtn) refreshBtn.disabled = tailscaleBusy;
  if (disconnectBtn) {
    disconnectBtn.hidden = !ts.connected && ts.state !== 'NeedsLogin';
    disconnectBtn.disabled = tailscaleBusy || !usable;
  }
  if (keyInput) keyInput.disabled = tailscaleBusy || !usable;
  if (keyBtn) keyBtn.disabled = tailscaleBusy || !usable;
}
async function refreshTailscale() {
  try {
    tailscaleState = await api('tailscale');
    renderTailscale();
  } catch (e) {
    if ($('tailscale-result')) $('tailscale-result').textContent = e.message;
  }
}
async function loadLibrary() {
  try {
    const result = await api('library'); catalogue = result.items;
    $('sources').innerHTML = result.sources.map(s => `<div class="source"><div><strong>${esc(s.path)}</strong>${s.type === 'smb' ? `<small>SMB &middot; ${esc(s.domain ? s.domain + '\\' + s.username : s.username)} &middot; ${s.passwordSaved ? 'Password saved' : 'Password needed'}</small>` : ''}<small>${s.online === false ? 'Unavailable: ' + esc(s.error || '') : s.online ? 'Connected' : 'Waiting for scan'}</small></div><div class="source-actions"><label><input type="checkbox" data-source-approve="${s.id}" ${s.approved ? 'checked' : ''}> Approve folder</label>${s.type === 'smb' || s.path.startsWith('\\\\') ? `<button class="quiet" data-source-edit="${s.id}">${s.type === 'smb' ? 'Connection settings' : 'Use explicit login'}</button>` : ''}<button class="quiet" data-source-remove="${s.id}" aria-label="Remove source">Remove</button></div></div>`).join('');
    renderMedia();
  } catch (e) { toast(e.message); }
}
function renderMedia() {
  const query = $('search').value.toLowerCase(), items = catalogue.filter(m => `${m.title} ${m.path}`.toLowerCase().includes(query));
  $('library-count').textContent = catalogue.length;
  $('media-list').innerHTML = items.slice(0, mediaLimit).map(m => `<div class="media-row"><div><strong>${esc(m.title)}</strong><small>${esc(m.error || m.path)}</small></div><span class="meta ${m.allowed ? 'allowed' : ''}">${m.allowed ? '● APPROVED' : '○ EXCLUDED'}<br>${clock(m.duration)} · ${esc((m.codec || '?').toUpperCase())}</span><select data-media="${m.id}" aria-label="Approval for ${esc(m.title)}"><option value="null" ${m.approval === null || m.approval === undefined ? 'selected' : ''}>Follow folder</option><option value="true" ${m.approval === true ? 'selected' : ''}>Always approve</option><option value="false" ${m.approval === false ? 'selected' : ''}>Always exclude</option></select></div>`).join('') || '<div class="empty">No videos here yet. Add a source above, then let the scan finish.</div>';
  $('more-media').hidden = items.length <= mediaLimit;
}
document.querySelectorAll('[data-tab]').forEach(button => button.addEventListener('click', () => {
  activeTab = button.dataset.tab;
  document.querySelectorAll('.tab').forEach(b => b.classList.toggle('active', b === button));
  document.querySelectorAll('.panel').forEach(panel => { panel.hidden = panel.id !== activeTab; });
  if (activeTab === 'library') {void loadLibrary();if(typeof refreshStorage==='function')void refreshStorage();}
  if (activeTab === 'device') {void refreshTailscale();}
}));
document.querySelectorAll('[data-digit]').forEach(button=>button.addEventListener('click',()=>void action('digit-'+button.dataset.digit)));
$('last-channel')?.addEventListener('click',()=>void action('last'));
$('guide-channel').addEventListener('click',()=>void action('guide'));
$('subtitles-toggle')?.addEventListener('click',()=>void action('subtitles'));
$('weather-settings').addEventListener('submit',async event=>{event.preventDefault();try{await api('settings',{zipCode:$('zip-code').value});$('weather-result').textContent='ZIP code saved. Forecast is refreshing.';}catch(e){$('weather-result').textContent=e.message;}});
$('guide-music-upload')?.addEventListener('click', () => { $('guide-music-file')?.click(); });
$('guide-music-file')?.addEventListener('change', async event => {
  const file = event.target?.files?.[0];
  if (!file) return;
  if (file.size > 20 * 1024 * 1024) {
    if ($('guide-music-result')) $('guide-music-result').textContent = 'File exceeds the 20 MB limit.';
    event.target.value = '';
    return;
  }
  if ($('guide-music-upload')) $('guide-music-upload').disabled = true;
  if ($('guide-music-result')) $('guide-music-result').textContent = `Uploading ${file.name}…`;
  try {
    const response = await fetch('/api/guide-music', {
      method: 'POST',
      headers: { 'Content-Type': 'audio/mpeg', 'X-ChannelBox-Filename': encodeURIComponent(file.name).replace(/%[0-9A-F]{2}/g, c => decodeURIComponent(c)).replace(/[^\x20-\x7e]/g, '_') },
      body: file,
    });
    const result = await response.json();
    if (!response.ok) throw Error(result.error || 'Upload failed.');
    if (state) { state.guideMusic = result.guideMusic; render(); }
    if ($('guide-music-result')) $('guide-music-result').textContent = 'TV Guide music saved.';
  } catch (e) {
    if ($('guide-music-result')) $('guide-music-result').textContent = e.message;
  } finally {
    if ($('guide-music-upload')) $('guide-music-upload').disabled = false;
    event.target.value = '';
  }
});
$('guide-music-remove')?.addEventListener('click', async () => {
  if ($('guide-music-remove')) $('guide-music-remove').disabled = true;
  try {
    const result = await api('guide-music/remove', {});
    if (state) { state.guideMusic = result.guideMusic; render(); }
    if ($('guide-music-result')) $('guide-music-result').textContent = 'TV Guide music removed.';
  } catch (e) {
    if ($('guide-music-result')) $('guide-music-result').textContent = e.message;
  } finally {
    if ($('guide-music-remove')) $('guide-music-remove').disabled = false;
  }
});
$('guide-music-volume')?.addEventListener('input', () => {
  if ($('guide-music-volume-value')) $('guide-music-volume-value').textContent = `${$('guide-music-volume').value}%`;
});
$('guide-music-volume')?.addEventListener('change', async () => {
  const volume = Number($('guide-music-volume').value);
  if ($('guide-music-volume-value')) $('guide-music-volume-value').textContent = `${volume}%`;
  try {
    const result = await api('guide-music/volume', { volume });
    if (state) { state.guideMusic = result.guideMusic; render(); }
    if ($('guide-music-result')) $('guide-music-result').textContent = `Hold music volume set to ${result.guideMusic.volume}%.`;
  } catch (e) {
    if ($('guide-music-result')) $('guide-music-result').textContent = e.message;
  }
});
let updateInstalling = false;
$('update-check')?.addEventListener('click', async () => {
  if (updateInstalling) return;
  if ($('update-check')) $('update-check').disabled = true;
  if ($('update-install')) $('update-install').hidden = true;
  if ($('update-result')) $('update-result').textContent = 'Checking GitHub for updates…';
  try {
    const info = await api('update/check', {});
    if (info.updateAvailable) {
      if ($('update-install')) $('update-install').hidden = !info.canInstall;
      if ($('update-result')) {
        $('update-result').textContent = info.canInstall
          ? `Update available: v${info.latest} (installed v${info.current}).`
          : `Update available: v${info.latest} (install from the Raspberry Pi web page).`;
      }
    } else if ($('update-result')) {
      $('update-result').textContent = `ChannelBox is up to date (v${info.current}).`;
    }
  } catch (e) {
    if ($('update-result')) $('update-result').textContent = e.message;
  } finally {
    if ($('update-check')) $('update-check').disabled = false;
  }
});
$('update-install')?.addEventListener('click', async () => {
  if (updateInstalling) return;
  updateInstalling = true;
  const startingVersion = state?.version;
  if ($('update-check')) $('update-check').disabled = true;
  if ($('update-install')) $('update-install').disabled = true;
  if ($('update-result')) $('update-result').textContent = 'Starting update… ChannelBox will restart automatically.';
  try {
    await api('update/install', {});
    const deadline = Date.now() + 420000;
    let sawRestart = false;
    while (Date.now() < deadline) {
      await new Promise(resolve => setTimeout(resolve, 3000));
      try {
        const res = await fetch('/api/health', { cache: 'no-store' });
        if (res.ok) {
          const health = await res.json();
          if (sawRestart || (startingVersion && health.version && health.version !== startingVersion)) {
            location.reload();
            return;
          }
          const stRes = await fetch('/api/update/status', { cache: 'no-store' });
          if (stRes.ok) {
            const st = await stRes.json();
            if (st.message && $('update-result')) $('update-result').textContent = st.message;
            if (st.state === 'done') { location.reload(); return; }
            if (st.state === 'error') throw new Error(st.message || 'Update failed.');
          }
        } else {
          sawRestart = true;
        }
      } catch (err) {
        if (err && err.message && err.message !== 'Failed to fetch' && !/network/i.test(err.message)) {
          throw err;
        }
        sawRestart = true;
      }
    }
    throw new Error('Update timed out waiting for ChannelBox to restart.');
  } catch (e) {
    if ($('update-result')) $('update-result').textContent = e.message;
    updateInstalling = false;
    if ($('update-check')) $('update-check').disabled = false;
    if ($('update-install')) $('update-install').disabled = false;
  }
});
$('power').addEventListener('click', () => action('power'));
$('up').addEventListener('click', () => action('up'));
$('down').addEventListener('click', () => action('down'));
$('new-lineup').addEventListener('click', () => { toast('Schedule wiped. Starting a fresh lineup…'); void action('new-lineup'); });
async function sendSystemPower(powerAction) {
  if ($('system-reboot')) $('system-reboot').disabled = true;
  if ($('system-poweroff')) $('system-poweroff').disabled = true;
  if ($('system-power-result')) {
    $('system-power-result').textContent = powerAction === 'poweroff'
      ? 'Shutting down safely — wait for the green Pi LED to stop blinking before unplugging.'
      : 'Rebooting Pi… Your channels will return in about 30 seconds.';
  }
  try {
    await api('system/power', { action: powerAction });
  } catch (e) {
    if ($('system-power-result')) $('system-power-result').textContent = e.message;
    if ($('system-reboot')) $('system-reboot').disabled = false;
    if ($('system-poweroff')) $('system-poweroff').disabled = false;
  }
}
$('system-reboot')?.addEventListener('click', () => { void sendSystemPower('reboot'); });
$('system-poweroff')?.addEventListener('click', () => { void sendSystemPower('poweroff'); });
$('tailscale-refresh')?.addEventListener('click', () => { void refreshTailscale(); });
$('tailscale-browser')?.addEventListener('click', async () => {
  if (tailscaleBusy) return;
  tailscaleBusy = true; renderTailscale();
  if ($('tailscale-result')) $('tailscale-result').textContent = 'Starting Tailscale sign-in…';
  try {
    tailscaleState = await api('tailscale/connect', {});
    if ($('tailscale-result')) {
      $('tailscale-result').textContent = tailscaleState?.connected
        ? `Connected to Tailscale at ${tailscaleState.ip}.`
        : tailscaleState?.authUrl
          ? 'Open the sign-in link above to approve this Pi.'
          : 'Waiting for sign-in link. Click Refresh in a few seconds.';
    }
  } catch (e) {
    if ($('tailscale-result')) $('tailscale-result').textContent = e.message;
  } finally {
    tailscaleBusy = false; renderTailscale();
  }
});
$('tailscale-key-form')?.addEventListener('submit', async event => {
  event.preventDefault();
  if (tailscaleBusy) return;
  const authKey = ($('tailscale-authkey')?.value || '').trim();
  if (!authKey) {
    if ($('tailscale-result')) $('tailscale-result').textContent = 'Paste a Tailscale auth key (starts with tskey-).';
    return;
  }
  tailscaleBusy = true; renderTailscale();
  if ($('tailscale-result')) $('tailscale-result').textContent = 'Connecting with auth key…';
  try {
    tailscaleState = await api('tailscale/connect', { authKey });
    if ($('tailscale-authkey')) $('tailscale-authkey').value = '';
    if ($('tailscale-result')) $('tailscale-result').textContent = tailscaleState?.connected ? `Connected to Tailscale at ${tailscaleState.ip}.` : 'Tailscale updated.';
  } catch (e) {
    if ($('tailscale-result')) $('tailscale-result').textContent = e.message;
  } finally {
    tailscaleBusy = false; renderTailscale();
  }
});
$('tailscale-disconnect')?.addEventListener('click', async () => {
  if (tailscaleBusy) return;
  tailscaleBusy = true; renderTailscale();
  if ($('tailscale-result')) $('tailscale-result').textContent = 'Disconnecting from Tailscale…';
  try {
    tailscaleState = await api('tailscale/disconnect', {});
    if ($('tailscale-result')) $('tailscale-result').textContent = 'Disconnected from Tailscale.';
  } catch (e) {
    if ($('tailscale-result')) $('tailscale-result').textContent = e.message;
  } finally {
    tailscaleBusy = false; renderTailscale();
  }
});
$('remote-only-toggle')?.addEventListener('click', () => { remoteOnly = !remoteOnly; applyRemoteOnly(); });
$('exit-remote-only')?.addEventListener('click', () => { remoteOnly = false; applyRemoteOnly(); });
$('fullscreen').addEventListener('click', async () => { try { await api('fullscreen', {}); } catch (e) { toast(e.message); } });
$('guide').addEventListener('click', event => { const button = event.target.closest('[data-channel]'); if (button) void action('tune', Number(button.dataset.channel)); });
$('guide-prev').addEventListener('click', () => { page = (page + 9) % 10; renderGuide(); });
$('guide-next').addEventListener('click', () => { page = (page + 1) % 10; renderGuide(); });
function sourceFields() {
  const network = $('source-type').value === 'smb';
  $('storage-picker').hidden=network;
  $('source-type').disabled = Boolean(editingSource);
  $('network-fields').hidden = !network; $('source-username').required = network;
  $('source-path-label').textContent = network ? 'Share or folder path' : 'Folder or video file';
  $('source-path').placeholder = network ? '\\\\server\\media\\TV or smb://server/media/TV' : 'D:\\Movies or /mnt/media/TV';
  $('source-help').textContent = network ? 'Use a LAN or Tailscale share address, for example smb://192.168.1.100/Media or smb://100.x.y.z/channelbox-media.' : 'Choose a USB drive or SD-card folder, or enter a folder path on this device. Only H.264 video is indexed.';
  $('password-help').textContent = editingSource?.type === 'smb' && editingSource.passwordSaved ? 'A password is saved. Leave blank to keep it, enter a replacement, or select Use an empty password.' : 'Saved on this device. Your Windows network logins are not used.';
  $('source-password').disabled = $('source-empty-password').checked;
}
function resetSourceForm() {
  editingSource = null; $('source-form').reset(); $('save-source').textContent = 'Add source'; $('cancel-source').hidden = true; sourceFields();
}
function sourceData() {
  const data = { type: $('source-type').value==='usb'?'local':$('source-type').value, path: $('source-path').value, approved: $('approve-source').checked };
  if (editingSource) data.id = editingSource.id;
  if (data.type === 'smb') {
    data.username = $('source-username').value; data.domain = $('source-domain').value;
    if ($('source-empty-password').checked) data.password = '';
    else if ($('source-password').value || editingSource?.type !== 'smb' || !editingSource.passwordSaved) data.password = $('source-password').value;
  }
  return data;
}
function sourceResult(message, success = false) {
  $('source-result').textContent = message; $('source-result').hidden = false; $('source-result').classList.toggle('success', success);
}
$('source-type').addEventListener('change', () => { $('source-result').hidden = true; sourceFields(); });
$('source-empty-password').addEventListener('change', sourceFields);
$('source-form').addEventListener('input', () => { $('source-result').hidden = true; });
$('cancel-source').addEventListener('click', () => { resetSourceForm(); $('source-result').hidden = true; });
$('test-source').addEventListener('click', async () => {
  if (!$('source-form').reportValidity()) return;
  const data = sourceData(); $('source-fields').disabled = true; sourceResult('Testing connection...');
  try { const result = await api('source/test', data); sourceResult(result.message, true); }
  catch (e) { sourceResult(e.message); }
  finally { $('source-fields').disabled = false; sourceFields(); }
});
$('source-form').addEventListener('submit', async event => {
  event.preventDefault();
  const data = sourceData(); $('source-fields').disabled = true; sourceResult('Saving source...');
  try { await api('source', data); resetSourceForm(); sourceResult('Source saved. Scanning for videos...', true); await poll(); await loadLibrary(); }
  catch (e) { sourceResult(e.message); }
  finally { $('source-fields').disabled = false; sourceFields(); }
});
$('sources').addEventListener('change', async event => {
  if (!event.target.dataset.sourceApprove) return;
  try { await api('source', { id: event.target.dataset.sourceApprove, approved: event.target.checked }); await poll(); await loadLibrary(); }
  catch (e) { toast(e.message); await loadLibrary(); }
});
$('sources').addEventListener('click', async event => {
  const edit = event.target.dataset.sourceEdit;
  if (edit) {
    if ($('source-fields').disabled) return;
    const source = state.sources.find(s => s.id === edit); if (!source) return;
    editingSource = source; $('source-type').value = 'smb'; $('source-path').value = source.path;
    $('source-username').value = source.username || ''; $('source-domain').value = source.domain || '';
    $('source-password').value = ''; $('source-empty-password').checked = false; $('approve-source').checked = source.approved;
    $('save-source').textContent = 'Save connection'; $('cancel-source').hidden = false; $('source-result').hidden = true;
    sourceFields(); $('source-form').scrollIntoView({ behavior: 'smooth', block: 'center' }); $('source-username').focus(); return;
  }
  const id = event.target.dataset.sourceRemove; if (!id) return;
  try { await api('source', { id, remove: true }); if (editingSource?.id === id) resetSourceForm(); await poll(); await loadLibrary(); } catch (e) { toast(e.message); }
});
$('media-list').addEventListener('change', async event => {
  const id = event.target.dataset.media; if (!id) return;
  try { await api('approval', { id, approval: JSON.parse(event.target.value) }); await poll(); await loadLibrary(); }
  catch (e) { toast(e.message); await loadLibrary(); }
});
$('rescan').addEventListener('click', async () => { try { await api('scan', {}); await poll(); } catch (e) { toast(e.message); } });
$('stop-scan')?.addEventListener('click', async () => {
  $('stop-scan').disabled = true;
  $('stop-scan').textContent = 'Stopping…';
  try {
    await api('scan/stop', {});
    toast('Scan stopped. Progress so far was saved.');
    await poll();
    await loadLibrary();
  } catch (e) {
    toast(e.message);
    if ($('stop-scan')) { $('stop-scan').disabled = false; $('stop-scan').textContent = 'Stop scan'; }
  }
});
$('make-demo').addEventListener('click', async () => { try { await api('demo', {}); await poll(); } catch (e) { toast(e.message); } });
$('search').addEventListener('input', () => { mediaLimit = 100; renderMedia(); });
$('more-media').addEventListener('click', () => { mediaLimit += 100; renderMedia(); });
document.addEventListener('keydown', event => {
  if (event.repeat || !['ArrowUp', 'ArrowDown', 'p', 'P', 'l', 'L', 'g', 'G', 'c', 'C', '0','1','2','3','4','5','6','7','8','9'].includes(event.key) || event.target.closest('input,select,textarea')) return;
  event.preventDefault();
  const mapped = /^[0-9]$/.test(event.key) ? 'digit-' + event.key
    : event.key === 'ArrowUp' ? 'up'
    : event.key === 'ArrowDown' ? 'down'
    : event.key === 'l' || event.key === 'L' ? 'last'
    : event.key === 'g' || event.key === 'G' ? 'guide'
    : event.key === 'c' || event.key === 'C' ? 'subtitles'
    : 'power';
  void action(mapped);
});
sourceFields();
applyRemoteOnly();
void poll();
setInterval(() => { if (!document.hidden) void poll(); }, 3000);
setInterval(() => { if (!document.hidden) renderClock(); }, 500);
document.addEventListener('visibilitychange', () => { if (!document.hidden) { void poll(); renderClock(); } });
