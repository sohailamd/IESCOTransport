param(
    [Parameter(Mandatory=$true)][ValidateSet('create','verify','restore')][string]$Action,
    [Parameter(Mandatory=$true)][string]$Path,
    [string]$Destination
)
$ErrorActionPreference = 'Stop'
$Path = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Path)
if ($Destination) { $Destination = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Destination) }
Set-Location -LiteralPath $PSScriptRoot
$keys = Get-Content -LiteralPath 'data/runtime-keys.json' -Raw | ConvertFrom-Json
$env:TMS_DATA_DIR = Join-Path $PSScriptRoot 'data'
$env:TMS_SECRET_KEY = $keys.secret
$env:TMS_DATA_KEY = $keys.data
$parameters = @($Action,$Path)
if ($Destination) { $parameters += @('--destination',$Destination) }
& ./.venv/Scripts/python.exe manage.py fleet_backup @parameters
exit $LASTEXITCODE

