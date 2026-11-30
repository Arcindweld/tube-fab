# Builds TubeFab-<version>-Setup.exe from the Windows bundle zip.  Uses only what ships with
# Windows 10/11: the .NET Framework C# compiler (csc.exe).  Nothing to download or install.
#   powershell -ExecutionPolicy Bypass -File installer\windows\build_setup.ps1 -Bundle dist\TubeFab-0.5.0-Windows.zip
# The Setup (TubeFabSetup.cs) asks once, installs the Fusion add-in and the standalone app for
# the current user (no admin) with the bundle's install.ps1, and offers to start TubeFab.
param([Parameter(Mandatory = $true)][string]$Bundle, [string]$OutDir, [string]$Source)
$ErrorActionPreference = "Stop"

$Bundle = (Resolve-Path $Bundle).Path
if (-not $OutDir) { $OutDir = Split-Path $Bundle }
if (-not $Source) { $Source = Join-Path $PSScriptRoot "TubeFabSetup.cs" }
$name = [IO.Path]::GetFileNameWithoutExtension($Bundle)            # TubeFab-0.5.0-Windows
if ($name -notmatch '^TubeFab-(\d+)\.(\d+)\.(\d+)-Windows$') { throw "expected TubeFab-<x.y.z>-Windows.zip, got $name" }
$ver = "$($Matches[1]).$($Matches[2]).$($Matches[3])"
$target = Join-Path (Resolve-Path $OutDir).Path "TubeFab-$ver-Setup.exe"

$csc = Join-Path $env:WINDIR "Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path $csc)) { $csc = Join-Path $env:WINDIR "Microsoft.NET\Framework\v4.0.30319\csc.exe" }
if (-not (Test-Path $csc)) { throw ".NET Framework 4 C# compiler not found" }
$fw = Split-Path $csc

$work = Join-Path $env:TEMP ("tubefab_setup_build_" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $work | Out-Null
try {
    Copy-Item $Bundle (Join-Path $work "payload.zip")
    Copy-Item $Source (Join-Path $work "TubeFabSetup.cs")
    # the app icon from the bundle, for the Setup's own icon
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $z = [IO.Compression.ZipFile]::OpenRead($Bundle)
    try {
        $e = $z.Entries | Where-Object { $_.FullName -like "*/app/web/icon.ico" } | Select-Object -First 1
        if ($e) { [IO.Compression.ZipFileExtensions]::ExtractToFile($e, (Join-Path $work "icon.ico")) }
    } finally { $z.Dispose() }
    $info = @"
using System.Reflection;
[assembly: AssemblyTitle("TubeFab Setup")]
[assembly: AssemblyDescription("Installs the TubeFab Fusion add-in and standalone app")]
[assembly: AssemblyCompany("Arc Industries Welding")]
[assembly: AssemblyProduct("TubeFab")]
[assembly: AssemblyCopyright("Copyright (c) 2026 Arc Industries Welding. MIT License.")]
[assembly: AssemblyVersion("$ver.0")]
[assembly: AssemblyFileVersion("$ver.0")]
"@
    [IO.File]::WriteAllText((Join-Path $work "AssemblyInfo.cs"), $info, [Text.Encoding]::ASCII)

    $cargs = @("/nologo", "/target:winexe", "/optimize+", "/platform:anycpu",
              "/out:$work\setup.exe",
              "/resource:$work\payload.zip,payload.zip",
              "/reference:System.Windows.Forms.dll", "/reference:System.Drawing.dll",
              "/reference:$fw\System.IO.Compression.dll", "/reference:$fw\System.IO.Compression.FileSystem.dll")
    if (Test-Path "$work\icon.ico") { $cargs += "/win32icon:$work\icon.ico" }
    $cargs += @("$work\TubeFabSetup.cs", "$work\AssemblyInfo.cs")
    $log = & $csc @cargs 2>&1 | Out-String
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path "$work\setup.exe")) { throw "C# compile failed:`n$log" }
    Move-Item -Force "$work\setup.exe" $target
    Write-Host ("Built {0} ({1:N1} MB)" -f $target, ((Get-Item $target).Length / 1MB))
} finally {
    Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue
}
