[CmdletBinding()]
param([string]$Pi='channelbox.local')
$ErrorActionPreference='Stop'
# Retirement is last: require an installed and connected standalone device.
try{$cbDevice=Invoke-RestMethod -Uri "http://${Pi}:8778/agent/status" -TimeoutSec 5}
catch{throw 'The standalone Pi is not reachable. Finish its installation before removing the old Docker server.'}
if(-not $cbDevice.standalone -or -not $cbDevice.connected -or -not $cbDevice.displayReady -or $cbDevice.version -ne '0.5.24'){
    throw 'The Pi has not confirmed standalone 0.5.24. The Docker server was left running.'
}
$cbContainers=@(& docker.exe ps -aq --filter 'label=com.docker.compose.project=channelbox-thinclient')
if($LASTEXITCODE -ne 0){throw 'Docker did not allow access to its engine.'}
$cbImages=@()
foreach($cbContainer in $cbContainers){
    $cbInfo=(& docker.exe inspect $cbContainer | ConvertFrom-Json)[0]
    if($LASTEXITCODE -ne 0 -or $cbInfo.Config.Labels.'com.docker.compose.project' -ne 'channelbox-thinclient' -or $cbInfo.Config.Labels.'com.docker.compose.service' -ne 'server'){
        throw 'Unexpected project container. No further containers were removed.'
    }
    $cbImages+= $cbInfo.Image
}
foreach($cbContainer in $cbContainers){
    & docker.exe rm -f $cbContainer
    if($LASTEXITCODE -ne 0){throw 'Could not remove the old ChannelBox container.'}
}
foreach($cbImage in ($cbImages|Select-Object -Unique)){
    # Without --force Docker protects any other containers using this image.
    $cbPreference=$ErrorActionPreference
    try{$ErrorActionPreference='Continue'; & docker.exe image rm $cbImage; $cbImageExit=$LASTEXITCODE}
    finally{$ErrorActionPreference=$cbPreference}
    if($cbImageExit -ne 0){Write-Warning 'The old image is still referenced by Docker; its container has been removed.'}
}
$cbNetworks=@(& docker.exe network ls -q --filter 'label=com.docker.compose.project=channelbox-thinclient')
if($LASTEXITCODE -ne 0){throw 'Could not list the old project networks.'}
foreach($cbNetwork in $cbNetworks){
    $cbInfo=(& docker.exe network inspect $cbNetwork | ConvertFrom-Json)[0]
    if($LASTEXITCODE -ne 0){throw 'Could not inspect the old project network.'}
    if($cbInfo.Labels.'com.docker.compose.project' -eq 'channelbox-thinclient' -and @($cbInfo.Containers.PSObject.Properties).Count -eq 0){
        & docker.exe network rm $cbNetwork
        if($LASTEXITCODE -ne 0){throw 'Could not remove the unused project network.'}
    }
}
Write-Host 'Retired the ChannelBox Docker server. Existing catalog/credential backups were retained.'
