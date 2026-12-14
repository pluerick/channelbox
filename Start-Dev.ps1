[CmdletBinding()]
param([switch]$Restart,[switch]$Stop,[switch]$CheckOnly,[switch]$IfRunning)
$ErrorActionPreference='Stop'
$cbDevRoot=$PSScriptRoot
$cbDevServer=Join-Path $cbDevRoot 'app'
$cbDevData=Join-Path $cbDevRoot 'dev-data'
$cbDevUrl='http://127.0.0.1:8780'
$cbDevExpectedVersion=(Get-Content -LiteralPath (Join-Path $cbDevServer 'package.json') -Raw | ConvertFrom-Json).version
function Get-CbDevHealth {
    try {
        $cbDevRequest=[Net.HttpWebRequest]::Create("$cbDevUrl/api/health")
        $cbDevRequest.Proxy=$null;$cbDevRequest.Timeout=1200
        $cbDevResponse=$cbDevRequest.GetResponse()
        try{$cbDevReader=[IO.StreamReader]::new($cbDevResponse.GetResponseStream());try{return ($cbDevReader.ReadToEnd()|ConvertFrom-Json)}finally{$cbDevReader.Dispose()}}finally{$cbDevResponse.Dispose()}
    }catch{return $null}
}
function Send-CbDevCommand {
    param([string]$Action)
    $cbDevRequest=[Net.HttpWebRequest]::Create("$cbDevUrl/api/dev/$Action")
    $cbDevRequest.Proxy=$null;$cbDevRequest.Timeout=2000;$cbDevRequest.Method='POST';$cbDevRequest.ContentType='application/json'
    $cbDevBytes=[Text.Encoding]::UTF8.GetBytes('{}');$cbDevRequest.ContentLength=$cbDevBytes.Length
    $cbDevStream=$cbDevRequest.GetRequestStream();try{$cbDevStream.Write($cbDevBytes,0,$cbDevBytes.Length)}finally{$cbDevStream.Dispose()}
    try {
        $cbDevResponse=$cbDevRequest.GetResponse()
        $cbDevResponse.Dispose()
        return $true
    } catch {
        $cbDevFailure=$_.Exception
        while($cbDevFailure.InnerException){$cbDevFailure=$cbDevFailure.InnerException}
        if($cbDevFailure.Response -and [int]$cbDevFailure.Response.StatusCode -eq 404){return $false}
        throw
    }
}
function Stop-CbDev {
    $cbDevHealth=Get-CbDevHealth
    if(-not $cbDevHealth){return}
    if($cbDevHealth.application -ne 'channelbox' -or $cbDevHealth.mode -ne 'windows-dev'){throw 'Port 8780 belongs to another service. No process was stopped.'}
    if(-not (Send-CbDevCommand 'stop')){throw 'This preview does not support stopping from the launcher.'}
    for($cbDevAttempt=0;$cbDevAttempt -lt 30;$cbDevAttempt++){if(-not (Get-CbDevHealth)){return};Start-Sleep -Milliseconds 250}
    throw 'Development server is still stopping. Try again shortly.'
}
function Restart-CbDevChild {
    param($PreviousHealth)
    if(-not (Send-CbDevCommand 'restart')){return $false}
    $cbDevDeadline=[DateTime]::UtcNow.AddSeconds(20)
    do {
        Start-Sleep -Milliseconds 250
        $cbDevCurrent=Get-CbDevHealth
        if($cbDevCurrent -and $cbDevCurrent.mode -eq 'windows-dev' -and $cbDevCurrent.version -eq $cbDevExpectedVersion -and $cbDevCurrent.pid -ne $PreviousHealth.pid){
            Write-Host "PC preview $cbDevExpectedVersion is refreshed: http://localhost:8780"
            return $true
        }
    }while([DateTime]::UtcNow -lt $cbDevDeadline)
    throw "PC preview did not restart on version $cbDevExpectedVersion. Check dev-data\channelbox.log."
}
if($Stop){Stop-CbDev;Write-Host 'ChannelBox development preview stopped.';return}
$cbDevHealth=Get-CbDevHealth
if($IfRunning -and -not $cbDevHealth){Write-Host "PC preview is stopped. Its next start will use $cbDevExpectedVersion.";return}
if($cbDevHealth){
    if($cbDevHealth.application -ne 'channelbox' -or $cbDevHealth.mode -ne 'windows-dev'){throw 'Port 8780 belongs to another service.'}
    if($CheckOnly){Write-Host "Running PC preview $($cbDevHealth.version); installed source $cbDevExpectedVersion.";return}
    if(-not $Restart -and $cbDevHealth.version -eq $cbDevExpectedVersion){Write-Host "PC preview $cbDevExpectedVersion is ready: http://localhost:8780";return}
    Write-Host "Refreshing PC preview $($cbDevHealth.version) to $cbDevExpectedVersion."
    if($cbDevHealth.version -notlike '0.4.*' -and (Restart-CbDevChild $cbDevHealth)){return}
    Stop-CbDev
}
$cbDevNode=(Get-Command node.exe -ErrorAction SilentlyContinue).Source
if(-not $cbDevNode){throw 'Node.js 22 or later is required.'}
$cbDevLegacy=Join-Path (Split-Path $cbDevRoot -Parent) 'channelbox'
$cbDevMpv=Join-Path $cbDevRoot 'tools\mpv.exe'
if($env:CHANNELBOX_MPV){$cbDevMpv=$env:CHANNELBOX_MPV}
if(-not (Test-Path -LiteralPath $cbDevMpv)){$cbDevMpv=Join-Path $cbDevLegacy 'tools\mpv.exe'}
if(-not (Test-Path -LiteralPath $cbDevMpv)){$cbDevMpv=(Get-Command mpv.exe -ErrorAction SilentlyContinue).Source}
if(-not $cbDevMpv){throw 'mpv is missing. Install mpv or set CHANNELBOX_MPV to its executable.'}
$cbDevSource=Join-Path $cbDevRoot 'server-data'
if(-not (Test-Path -LiteralPath (Join-Path $cbDevSource 'state.json'))){$cbDevSource=Join-Path $cbDevLegacy 'runtime'}
& $cbDevNode (Join-Path $cbDevServer 'scripts\seed-dev.mjs') $cbDevSource $cbDevData
if($LASTEXITCODE -ne 0){throw 'Could not prepare the independent development library.'}
if($CheckOnly){Write-Host 'Development library and video tools are ready.';return}
$cbDevOverrides=@{
    CHANNELBOX_DEV='1';CHANNELBOX_DEVICE='0';CHANNELBOX_HOST='127.0.0.1';CHANNELBOX_PORT='8780';CHANNELBOX_DATA=$cbDevData;CHANNELBOX_MPV=$cbDevMpv
}
$cbDevRclone=Join-Path $cbDevRoot 'tools\rclone.exe'
if(Test-Path -LiteralPath $cbDevRclone){$cbDevOverrides.CHANNELBOX_RCLONE=$cbDevRclone}

$cbDevPrevious=@{}
try{
    foreach($cbDevKey in $cbDevOverrides.Keys){$cbDevPrevious[$cbDevKey]=[Environment]::GetEnvironmentVariable($cbDevKey,'Process');[Environment]::SetEnvironmentVariable($cbDevKey,$cbDevOverrides[$cbDevKey],'Process')}
    $cbDevStarted=Start-Process -FilePath $cbDevNode -ArgumentList @('"'+(Join-Path $cbDevServer 'src\supervisor.mjs')+'"') -WorkingDirectory $cbDevServer -WindowStyle Hidden -PassThru -RedirectStandardError (Join-Path $cbDevData 'supervisor-error.log')
}finally{foreach($cbDevKey in $cbDevPrevious.Keys){[Environment]::SetEnvironmentVariable($cbDevKey,$cbDevPrevious[$cbDevKey],'Process')}}
for($cbDevAttempt=0;$cbDevAttempt -lt 50;$cbDevAttempt++){
    $cbDevHealth=Get-CbDevHealth
    if($cbDevHealth -and $cbDevHealth.mode -eq 'windows-dev' -and $cbDevHealth.version -eq $cbDevExpectedVersion){
        Write-Host "ChannelBox Dev $($cbDevHealth.version): http://localhost:8780"
        Write-Host 'Video opens in the ChannelBox Dev window. The Pi runs its own independent app on port 8778.'
        return
    }
    if($cbDevStarted.HasExited){break}
    Start-Sleep -Milliseconds 300
}
$cbDevLog=Join-Path $cbDevData 'channelbox.log'
if(Test-Path -LiteralPath $cbDevLog){Get-Content -LiteralPath $cbDevLog -Tail 12|Write-Host}
throw "Development preview did not respond. Check $cbDevLog."
