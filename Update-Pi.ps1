[CmdletBinding()]
param([string]$Pi='channelbox.local',[string]$User='channelbox',[switch]$Migrate)
$ErrorActionPreference='Stop'
if($Pi -notmatch '^[a-zA-Z0-9.-]+$' -or $User -notmatch '^[a-z_][a-z0-9_-]*$'){throw 'Use a valid Pi hostname and login username.'}
$cbBundle=Join-Path $PSScriptRoot 'channelbox-standalone.tar.gz'
if(-not (Test-Path -LiteralPath $cbBundle)){throw 'Standalone installation bundle is missing.'}
$cbMigrate=$Migrate -or (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'server-data\state.json'))
if($cbMigrate){
    & (Join-Path $PSScriptRoot 'Export-Migration.ps1')
    & scp.exe $cbBundle (Join-Path $PSScriptRoot 'channelbox-migration.tar.gz') "${User}@${Pi}:~/"
}else{& scp.exe $cbBundle "${User}@${Pi}:~/"}
if($LASTEXITCODE -ne 0){throw 'Copy to the Pi failed. Check the Pi address and login.'}
$cbCommand='set -eu; umask 077; mkdir -p ~/channelbox-standalone; chmod 700 ~/channelbox-standalone; tar -xzf ~/channelbox-standalone.tar.gz -C ~/channelbox-standalone; '
if($cbMigrate){$cbCommand+='chmod 600 ~/channelbox-migration.tar.gz; tar -xzf ~/channelbox-migration.tar.gz -C ~/channelbox-standalone; '}
$cbCommand+='bash ~/channelbox-standalone/pi/install-standalone.sh'
& ssh.exe -t "${User}@${Pi}" $cbCommand
if($LASTEXITCODE -ne 0){throw 'The Pi installer did not finish. Its previous services and settings were backed up.'}
& (Join-Path $PSScriptRoot 'Start-Dev.ps1') -IfRunning -Restart
Write-Host "Pi installation finished. Check TV playback and http://${Pi}:8778 before retiring Docker."
