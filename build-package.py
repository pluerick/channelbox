"""Build standalone source/Pi bundles, excluding all live data and credentials."""
from pathlib import Path
import io
import tarfile
import zipfile
ROOT=Path(__file__).resolve().parent
TAR=ROOT/'channelbox-standalone.tar.gz'
ZIP=ROOT.parent/'channelbox-thinclient-prototype.zip'
ROOT_FILES=('README.md','README-DEV.md','UPGRADE.md','IR-SETUP.md','NEW-DEVICE.md','LICENSE','ChannelBox.cmd','ChannelBox.ps1',
 'Start-Dev.ps1','Start-Dev.cmd','Stop-Dev.cmd','Update-Pi.ps1','Export-Migration.ps1','Retire-Docker.ps1','build-package.py','.gitignore')
def sources():
 for folder in ('app','pi','test'):
  for file in (ROOT/folder).rglob('*'):
   rel=file.relative_to(ROOT)
   if file.is_file() and not any(part in ('__pycache__','runtime','tools') for part in rel.parts) and file.suffix not in ('.pyc','.log'):
    yield file
def content(file):return file.read_text(encoding='utf-8').replace('\r\n','\n').encode('utf-8')
files=sorted(sources())
required=('app/package.json','app/src/server.mjs','app/scripts/configure-device.mjs',
 'app/scripts/make-demo.mjs','pi/agent.py','pi/guide_stream.py','pi/infrared.py','pi/channelbox-overlay.lua',
 'app/device/channelbox-guide.lua','pi/media-helper.py','pi/smb-helper.py','pi/prepare-ir.sh',
 'pi/wifi-setup.py','pi/ensure-identity.sh','pi/prepare-image.sh','pi/update-helper.py','pi/power-helper.py','pi/tailscale-helper.py')
packaged={file.relative_to(ROOT).as_posix() for file in files if 'test' not in file.relative_to(ROOT).parts}
missing=set(required)-packaged
if missing:raise SystemExit('Missing installation files: '+', '.join(sorted(missing)))
with tarfile.open(TAR,'w:gz') as archive:
 for file in files:
  if 'test' in file.relative_to(ROOT).parts:continue
  data=content(file);info=tarfile.TarInfo(file.relative_to(ROOT).as_posix())
  info.size=len(data);info.mode=0o755 if file.suffix=='.sh' or file.name in ('media-helper.py','smb-helper.py','wifi-setup.py','update-helper.py','power-helper.py','tailscale-helper.py') else 0o644
  archive.addfile(info,io.BytesIO(data))
with zipfile.ZipFile(ZIP,'w',zipfile.ZIP_DEFLATED) as archive:
 for file in [*(ROOT/name for name in ROOT_FILES),*files]:
  archive.writestr('channelbox-thinclient/'+file.relative_to(ROOT).as_posix(),content(file))
 archive.write(TAR,'channelbox-thinclient/'+TAR.name)
print(TAR)
print(ZIP)
