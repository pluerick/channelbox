[CmdletBinding()]
param([switch]$Update,[switch]$TV,[string]$Pi='channelbox.local')
$ErrorActionPreference='Stop'
if($Update){& (Join-Path $PSScriptRoot 'Update-Pi.ps1');return}
if($TV){Start-Process "http://${Pi}:8778/";return}
& (Join-Path $PSScriptRoot 'Start-Dev.ps1')
Start-Process 'http://localhost:8780/'
