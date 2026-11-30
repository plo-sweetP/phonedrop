# Starts PhoneDrop silently (no window) every time you log in to Windows.
# Run again with -Remove to undo.
param([switch]$Remove)

$startup = [Environment]::GetFolderPath('Startup')
$lnk = Join-Path $startup 'PhoneDrop.lnk'

if ($Remove) {
    if (Test-Path $lnk) { Remove-Item $lnk; Write-Host 'PhoneDrop removed from startup.' }
    else { Write-Host 'PhoneDrop was not in startup.' }
    return
}

$python = (Get-Command python -ErrorAction Stop).Source
$pythonw = Join-Path (Split-Path $python) 'pythonw.exe'
if (-not (Test-Path $pythonw)) { $pythonw = $python }

$shell = New-Object -ComObject WScript.Shell
$s = $shell.CreateShortcut($lnk)
$s.TargetPath = $pythonw
$s.Arguments = '"' + (Join-Path $PSScriptRoot 'phonedrop.py') + '" --no-browser'
$s.WorkingDirectory = $PSScriptRoot
$s.Description = 'PhoneDrop - receive photos from iPhone'
$s.Save()
Write-Host "PhoneDrop will start automatically at login ($lnk)."
Write-Host 'To see the QR code any time, open http://localhost:8765/pair'
