# TubeFab - install the Fusion add-in for the current Windows user (no admin rights needed).
# Copies the TubeFab folder next to this script into Fusion's add-ins folder.
# Your die library (%APPDATA%\TubeFab\dies.json) is never touched.
param([switch]$Uninstall, [switch]$Quiet)
$ErrorActionPreference = "Stop"

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$src = Join-Path $here "TubeFab"
$addins = Join-Path $env:APPDATA "Autodesk\Autodesk Fusion 360\API\AddIns"
$dest = Join-Path $addins "TubeFab"

function Done($msg) {
    Write-Host ""
    Write-Host $msg -ForegroundColor Green
    if (-not $Quiet) { Read-Host "Press Enter to close" | Out-Null }
}

if (Get-Process -Name "Fusion360" -ErrorAction SilentlyContinue) {
    Write-Host "Fusion is running. It will pick up TubeFab the next time it starts." -ForegroundColor Yellow
}

if ($Uninstall) {
    if (Test-Path $dest) {
        Remove-Item -Recurse -Force $dest
        Done "TubeFab add-in removed. (Your die library in %APPDATA%\TubeFab was kept.)"
    } else {
        Done "TubeFab add-in is not installed."
    }
    exit 0
}

if (-not (Test-Path (Join-Path $src "TubeFab.manifest"))) {
    Write-Host "Can't find the TubeFab folder next to this installer. Unzip the whole download first." -ForegroundColor Red
    if (-not $Quiet) { Read-Host "Press Enter to close" | Out-Null }
    exit 1
}

$version = (Get-Content (Join-Path $src "TubeFab.manifest") -Raw | ConvertFrom-Json).version
New-Item -ItemType Directory -Force -Path $addins | Out-Null
if (Test-Path $dest) {
    $old = "unknown"
    try { $old = (Get-Content (Join-Path $dest "TubeFab.manifest") -Raw | ConvertFrom-Json).version } catch {}
    Write-Host "Replacing TubeFab $old with $version"
    Remove-Item -Recurse -Force $dest
}
Copy-Item -Recurse -Force $src $dest
Get-ChildItem -Path $dest -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force

Done ("TubeFab $version installed to:`n  $dest`n`n" +
      "Start (or restart) Fusion. TubeFab loads automatically: look for the TUBEFAB panel on the`n" +
      "Design > Solid tab. If it does not appear: Utilities > Add-Ins > Scripts and Add-Ins >`n" +
      "TubeFab > Run (tick 'Run on Startup').")
