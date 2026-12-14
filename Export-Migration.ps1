[CmdletBinding()]
param([string]$SourceData)
$ErrorActionPreference='Stop'
# Windows PowerShell can evaluate parameter defaults before PSScriptRoot is set.
# Resolve the default only after entering the script body.
$cbExportRoot=$PSScriptRoot
if([string]::IsNullOrWhiteSpace($cbExportRoot)){$cbExportRoot=Split-Path -Parent $MyInvocation.MyCommand.Path}
if([string]::IsNullOrWhiteSpace($SourceData)){$SourceData=Join-Path $cbExportRoot 'server-data'}
$cbMigrationRoot=Join-Path $cbExportRoot ('migration-export-'+[guid]::NewGuid().ToString('N'))
$cbMigration=Join-Path $cbMigrationRoot 'migration'
New-Item -ItemType Directory -Path $cbMigration | Out-Null
& node.exe (Join-Path $cbExportRoot 'app\scripts\export-device.mjs') $SourceData $cbMigration
if($LASTEXITCODE -ne 0){throw 'Migration export failed. The existing catalog was not changed.'}
$cbOutput=Join-Path $cbExportRoot 'channelbox-migration.tar.gz'
& tar.exe -czf $cbOutput -C $cbMigrationRoot migration
if($LASTEXITCODE -ne 0){throw 'Migration archive creation failed.'}
Write-Host "Migration archive: $cbOutput"
Write-Host 'This archive includes the saved share credentials and IR bindings. Transfer it directly to your Pi.'
