param([int]$Port = 8001, [switch]$SetupOnly, [switch]$SkipOperatorSetup)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if (!(Test-Path .venv/Scripts/python.exe)) {
    if (Get-Command py -ErrorAction SilentlyContinue) { py -3.12 -m venv .venv }
    if (!(Test-Path .venv/Scripts/python.exe)) { python -m venv .venv }
    if ($LASTEXITCODE -ne 0) { throw 'Install Python 3.12 and run this script again.' }
}
$python = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
& $python -c 'import django, cryptography, reportlab, openpyxl, PIL, django_otp, argon2, qrcode, waitress'
if ($LASTEXITCODE -ne 0) {
    & $python -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
}
New-Item -ItemType Directory -Path data -Force | Out-Null
$keyFile = Join-Path $PSScriptRoot 'data/runtime-keys.json'
if (!(Test-Path -LiteralPath $keyFile)) {
    if ((Test-Path -LiteralPath 'data/fleet.sqlite3') -and (Get-Item -LiteralPath 'data/fleet.sqlite3').Length -gt 0) { throw 'Restore runtime-keys.json before opening an existing database.' }
    $keys = & $python -c 'import json,secrets; from cryptography.fernet import Fernet; print(json.dumps(dict(secret=secrets.token_urlsafe(64), data=Fernet.generate_key().decode())))'
    if ($LASTEXITCODE -ne 0) { throw 'Key generation failed.' }
    New-Item -ItemType File -Path $keyFile -Value $keys | Out-Null
}
$keys = Get-Content -LiteralPath $keyFile -Raw | ConvertFrom-Json
$env:TMS_DATA_DIR = Join-Path $PSScriptRoot 'data'
$env:TMS_SECRET_KEY = $keys.secret
$env:TMS_DATA_KEY = $keys.data
& $python manage.py migrate --noinput
if ($LASTEXITCODE -ne 0) { throw 'Database migration failed.' }
if (!$SkipOperatorSetup -or $SetupOnly) {
    & $python manage.py ensure_operator
    if ($LASTEXITCODE -ne 0) { throw 'Administrator setup failed.' }
}
if ($SetupOnly) { return }
Write-Host "IESCO Transport is available at http://127.0.0.1:$Port/"
& $python -m waitress --listen="127.0.0.1:$Port" tms.wsgi:application



