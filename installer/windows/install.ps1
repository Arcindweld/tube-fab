# TubeFab - Windows install / uninstall for the current user (no admin rights needed).
#
#   Fusion add-in   -> %APPDATA%\Autodesk\Autodesk Fusion 360\API\AddIns\TubeFab
#   Standalone app  -> %LOCALAPPDATA%\Programs\TubeFab  (+ Start menu and desktop shortcuts, and an
#                      entry in Settings > Apps so it can be removed like any other program)
#
# Installs whatever is next to this script: the TubeFab folder (add-in) and/or the app folder.
# Your die library (%APPDATA%\TubeFab\dies.json) and exported files are never touched.
#
#   -Gui   no console: Windows message boxes (used by TubeFab-Setup.exe and Settings > Apps)
#   -Quiet no prompts at all (scripted installs)
param([switch]$Uninstall, [switch]$Quiet, [switch]$Gui)
$ErrorActionPreference = "Stop"
if ($Gui) { Add-Type -AssemblyName System.Windows.Forms }
$script:notes = @()
trap {
    if ($Gui) {
        [System.Windows.Forms.MessageBox]::Show("TubeFab could not finish:`n`n$($_.Exception.Message)",
            "TubeFab", "OK", "Error") | Out-Null
    } else { Write-Host $_ -ForegroundColor Red; if (-not $Quiet) { Read-Host "Press Enter to close" | Out-Null } }
    exit 1
}

$here     = Split-Path -Parent $MyInvocation.MyCommand.Path
$addinSrc = Join-Path $here "TubeFab"
$appSrc   = Join-Path $here "app"
$addins   = Join-Path $env:APPDATA "Autodesk\Autodesk Fusion 360\API\AddIns"
$addinDst = Join-Path $addins "TubeFab"
$appDst   = Join-Path $env:LOCALAPPDATA "Programs\TubeFab"
$startLnk = Join-Path ([Environment]::GetFolderPath("Programs")) "TubeFab.lnk"
$deskLnk  = Join-Path ([Environment]::GetFolderPath("Desktop")) "TubeFab.lnk"
$uninstKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\TubeFab"

function Pause-End {
    if ($Gui) {
        [System.Windows.Forms.MessageBox]::Show(($script:notes -join "`n"), "TubeFab", "OK", "Information") | Out-Null
    } elseif (-not $Quiet) { Read-Host "Press Enter to close" | Out-Null }
}
function Say($msg, $color = "Gray") { $script:notes += $msg; if (-not $Gui) { Write-Host $msg -ForegroundColor $color } }
function Version-Of($dir) {
    $m = Join-Path $dir "TubeFab.manifest"
    # not ConvertFrom-Json: Windows PowerShell 5.1 rejects the manifest's empty "" key (Fusion format)
    if (Test-Path $m) {
        $hit = [regex]::Match((Get-Content $m -Raw), '"version"\s*:\s*"([^"]+)"')
        if ($hit.Success) { return $hit.Groups[1].Value }
    }
    $v = Join-Path $dir "VERSION.txt"
    if (Test-Path $v) { return (Get-Content $v -Raw).Trim() }
    return "unknown"
}
function Stop-App {
    # the standalone app runs as python.exe from its own folder; stop it so files can be replaced
    Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($appDst, "OrdinalIgnoreCase") } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

if ($Uninstall) {
    $did = @()
    if (Test-Path $addinDst) { Remove-Item -Recurse -Force $addinDst; $did += "Fusion add-in" }
    if (Test-Path $appDst) {
        Stop-App
        # this script may be running from inside $appDst: remove everything but ourselves, then
        # schedule the folder for removal once we exit
        Get-ChildItem $appDst | Where-Object { $_.Name -ne "install.ps1" } | Remove-Item -Recurse -Force
        Start-Process -WindowStyle Hidden cmd.exe -ArgumentList "/c ping -n 3 127.0.0.1 >nul & rmdir /s /q `"$appDst`""
        $did += "standalone app"
    }
    foreach ($l in @($startLnk, $deskLnk)) { if (Test-Path $l) { Remove-Item -Force $l } }
    if (Test-Path $uninstKey) { Remove-Item -Recurse -Force $uninstKey }
    if ($did.Count) { Say ("Removed: " + ($did -join ", ") + ". Your die library in %APPDATA%\TubeFab was kept.") Green }
    else { Say "TubeFab is not installed." Yellow }
    Pause-End
    exit 0
}

$haveAddin = Test-Path (Join-Path $addinSrc "TubeFab.manifest")
$haveApp   = Test-Path (Join-Path $appSrc "tubefab_app.py")
if (-not ($haveAddin -or $haveApp)) {
    Say "Can't find the TubeFab files next to this installer. Unzip the whole download first, then run it again." Red
    Pause-End
    exit 1
}
if (Get-Process -Name "Fusion360" -ErrorAction SilentlyContinue) {
    Say "Fusion is running. It will pick up the TubeFab add-in the next time it starts." Yellow
}

$lines = @()
if ($haveAddin) {
    $v = Version-Of $addinSrc
    New-Item -ItemType Directory -Force -Path $addins | Out-Null
    if (Test-Path $addinDst) { Say ("Replacing the add-in " + (Version-Of $addinDst) + " with $v"); Remove-Item -Recurse -Force $addinDst }
    Copy-Item -Recurse -Force $addinSrc $addinDst
    Get-ChildItem -Path $addinDst -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
    $lines += "Fusion add-in $v  ->  $addinDst"
    $lines += "   Start (or restart) Fusion: TUBEFAB panel on the Design > Solid tab."
}
if ($haveApp) {
    $v = Version-Of $appSrc
    if (Test-Path $appDst) { Stop-App; Remove-Item -Recurse -Force $appDst }
    New-Item -ItemType Directory -Force -Path (Split-Path $appDst) | Out-Null
    Copy-Item -Recurse -Force $appSrc $appDst
    Copy-Item -Force (Join-Path $here "install.ps1") (Join-Path $appDst "install.ps1")
    $py = Join-Path $appDst "python\pythonw.exe"
    $icon = Join-Path $appDst "web\icon.ico"
    $sh = New-Object -ComObject WScript.Shell
    foreach ($l in @($startLnk, $deskLnk)) {
        $s = $sh.CreateShortcut($l)
        $s.TargetPath = $py
        $s.Arguments = "`"$appDst\tubefab_app.py`""
        $s.WorkingDirectory = $appDst
        $s.IconLocation = "$icon,0"
        $s.Description = "TubeFab - auto roll cage from a scan"
        $s.Save()
    }
    New-Item -Force -Path $uninstKey | Out-Null
    $u = "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$appDst\install.ps1`" -Uninstall -Gui"
    $props = @{ DisplayName = "TubeFab"; DisplayVersion = $v; Publisher = "Arc Industries Welding";
                DisplayIcon = $icon; InstallLocation = $appDst; UninstallString = $u; NoModify = 1; NoRepair = 1 }
    foreach ($k in $props.Keys) {
        $type = if ($props[$k] -is [int]) { "DWord" } else { "String" }
        New-ItemProperty -Force -Path $uninstKey -Name $k -Value $props[$k] -PropertyType $type | Out-Null
    }
    $lines += "Standalone app $v  ->  $appDst"
    $lines += "   Start menu > TubeFab (or the desktop shortcut). Remove it in Settings > Apps."
}
if ($Gui) {
    $msg = "TubeFab is installed.`n`n"
    if ($haveAddin) { $msg += "Fusion add-in: start (or restart) Fusion and look for the TUBEFAB panel on the Design > Solid tab.`n`n" }
    if ($haveApp) {
        $msg += "Standalone app: Start menu > TubeFab, or the TubeFab icon on your desktop.`n`nStart TubeFab now?"
        if ([System.Windows.Forms.MessageBox]::Show($msg, "TubeFab", "YesNo", "Information") -eq "Yes") {
            Start-Process -FilePath (Join-Path $appDst "python\pythonw.exe") -ArgumentList "`"$appDst\tubefab_app.py`"" -WorkingDirectory $appDst
        }
    } else {
        [System.Windows.Forms.MessageBox]::Show($msg, "TubeFab", "OK", "Information") | Out-Null
    }
    exit 0
}
Write-Host ""
Say "TubeFab installed:" Green
$lines | ForEach-Object { Say "  $_" }
Pause-End
