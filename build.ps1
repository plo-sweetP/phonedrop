# Builds dist\PhoneDrop-Setup-<version>.exe
#   1. PyInstaller turns phonedrop.py into a standalone PhoneDrop.exe (no Python needed)
#   2. Inno Setup wraps it in an installer
# Usage:  powershell -ExecutionPolicy Bypass -File build.ps1 [-Version 1.0.0] [-Python python]
param(
    [string]$Version,
    [string]$Python
)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

if (-not $Version) {
    $Version = (Select-String -Path phonedrop.py -Pattern '^VERSION = "(.+)"').Matches[0].Groups[1].Value
}
if (-not $Python) {
    $Python = if (Get-Command py -ErrorAction SilentlyContinue) { 'py -3' } else { 'python' }
}
$PyExe, $PyPre = $Python.Split(' ', 2)

function Invoke-Py([string[]]$PyArgs) {
    $all = @()
    if ($PyPre) { $all += $PyPre }
    & $PyExe ($all + $PyArgs)
    if ($LASTEXITCODE -ne 0) { throw "python $($PyArgs -join ' ') failed" }
}

Write-Host "== PhoneDrop $Version ==" -ForegroundColor Cyan
Invoke-Py @('-m', 'pip', 'install', '--disable-pip-version-check', '-q', '-r', 'requirements.txt', 'pyinstaller')
Invoke-Py @('icon.py')

Write-Host "== Building PhoneDrop.exe ==" -ForegroundColor Cyan
Invoke-Py @('-m', 'PyInstaller', '--noconfirm', '--clean', '--windowed',
    '--name', 'PhoneDrop',
    '--icon', 'packaging\phonedrop.ico',
    '--add-data', 'web;web',
    '--collect-all', 'pillow_heif',
    '--collect-all', 'zeroconf',
    '--collect-data', 'certifi',
    '--hidden-import', 'pystray._win32',
    '--distpath', 'dist', '--workpath', 'build',
    'phonedrop.py')

Write-Host "== Building installer ==" -ForegroundColor Cyan
$iscc = (Get-Command iscc -ErrorAction SilentlyContinue).Source
if (-not $iscc) {
    $iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
              "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
              "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $iscc) { throw "Inno Setup not found. Install it with:  winget install JRSoftware.InnoSetup" }
& $iscc /Q "/DAppVersion=$Version" packaging\installer.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }

Write-Host "Done: dist\PhoneDrop-Setup-$Version.exe" -ForegroundColor Green
