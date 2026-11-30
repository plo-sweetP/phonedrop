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

# Use the Python launcher (same Python as start.bat) in windowless mode.
$pyw = (Get-Command pyw -ErrorAction SilentlyContinue).Source
if ($pyw) {
    $target = $pyw
    $prefix = '-3 '
} else {
    $python = (Get-Command python -ErrorAction Stop).Source
    $target = Join-Path (Split-Path $python) 'pythonw.exe'
    if (-not (Test-Path $target)) { $target = $python }
    $prefix = ''
}

$shell = New-Object -ComObject WScript.Shell
$s = $shell.CreateShortcut($lnk)
$s.TargetPath = $target
$s.Arguments = $prefix + '"' + (Join-Path $PSScriptRoot 'phonedrop.py') + '" --no-browser'
$s.WorkingDirectory = $PSScriptRoot
$s.Description = 'PhoneDrop - receive photos from iPhone'
$s.Save()
Write-Host "PhoneDrop will start automatically at login ($lnk)."
Write-Host 'To see the QR code any time, open http://localhost:8765/pair'
