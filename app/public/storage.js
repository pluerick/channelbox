// The folder browser uses the same API in Windows development and on the Pi.
let storageFolder=null;
async function refreshStorage(){
  try{
    const data=await api('storage'),usb=$('source-type').value==='usb';
    const roots=data.roots.filter(root=>!usb||root.kind==='usb');
    $('storage-roots').innerHTML=roots.map((root,index)=>`<option value="${esc(root.path)}">${esc(root.label)} — ${esc(root.path)}</option>`).join('');
    $('storage-message').textContent=data.warnings.join(' ')||(!roots.length?'No matching drives found. Connect a USB drive and refresh.':'Choose a drive, then open a folder.');
    $('storage-folders').innerHTML='';storageFolder=null;
  }catch(error){$('storage-message').textContent=error.message;}
}
async function browseStorage(folder){
  if(!folder)return;
  try{
    const data=await api('storage?path='+encodeURIComponent(folder));storageFolder=data.path;
    $('storage-message').textContent=data.path;
    $('storage-folders').innerHTML=(data.parent?`<button type="button" class="quiet" data-folder="${esc(data.parent)}">↑ Parent folder</button>`:'')+
      data.folders.map(entry=>`<button type="button" class="quiet" data-folder="${esc(entry.path)}">📁 ${esc(entry.name)}</button>`).join('');
  }catch(error){$('storage-message').textContent=error.message;}
}
$('refresh-storage').addEventListener('click',()=>void refreshStorage());
$('open-storage').addEventListener('click',()=>void browseStorage($('storage-roots').value));
$('storage-folders').addEventListener('click',event=>{const folder=event.target.closest('[data-folder]');if(folder)void browseStorage(folder.dataset.folder);});
$('choose-storage').addEventListener('click',()=>{if(storageFolder)$('source-path').value=storageFolder;else $('source-path').value=$('storage-roots').value||'';});
$('source-type').addEventListener('change',()=>{if($('source-type').value!=='smb')void refreshStorage();});
