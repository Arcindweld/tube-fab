; TubeFab Windows installer (Inno Setup 6).  Built by .github/workflows/release.yml:
;   iscc /DAppVersion=0.5.0 /DSrcRoot=<repo> /DAppDist=<pyinstaller dist\TubeFab> installer\windows\TubeFab.iss
; Per-user install, no admin rights: the Fusion add-in goes to Fusion's add-ins folder, the
; standalone app to %LOCALAPPDATA%\Programs\TubeFab.  The die library (%APPDATA%\TubeFab) is kept
; on uninstall.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef SrcRoot
  #define SrcRoot "..\.."
#endif
#ifndef AppDist
  #define AppDist SrcRoot + "\dist\TubeFab"
#endif

[Setup]
AppId={{B6E2D8A4-3C71-4F0B-9E25-7A1C4D93F6B2}
AppName=TubeFab
AppVersion={#AppVersion}
AppVerName=TubeFab {#AppVersion}
AppPublisher=Arc Industries Welding
DefaultDirName={localappdata}\Programs\TubeFab
DefaultGroupName=TubeFab
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
OutputDir={#SrcRoot}\dist
OutputBaseFilename=TubeFab-{#AppVersion}-Windows-Setup
SetupIconFile={#SrcRoot}\standalone\web\icon.ico
UninstallDisplayIcon={app}\TubeFab.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
LicenseFile={#SrcRoot}\LICENSE
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Types]
Name: "full"; Description: "Fusion add-in and standalone app"
Name: "addin"; Description: "Fusion add-in only"
Name: "app"; Description: "Standalone app only (no Fusion needed)"
Name: "custom"; Description: "Custom"; Flags: iscustom

[Components]
Name: "addin"; Description: "TubeFab add-in for Autodesk Fusion"; Types: full addin custom
Name: "app"; Description: "TubeFab standalone app (auto cage from a scan, no Fusion needed)"; Types: full app custom

[Files]
Source: "{#SrcRoot}\TubeFab\*"; DestDir: "{userappdata}\Autodesk\Autodesk Fusion 360\API\AddIns\TubeFab"; \
  Components: addin; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "__pycache__,*.pyc"
Source: "{#AppDist}\*"; DestDir: "{app}"; Components: app; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; a clean add-in folder on upgrade (removed modules must not linger)
Type: filesandordirs; Name: "{userappdata}\Autodesk\Autodesk Fusion 360\API\AddIns\TubeFab"; Components: addin

[UninstallDelete]
Type: filesandordirs; Name: "{userappdata}\Autodesk\Autodesk Fusion 360\API\AddIns\TubeFab"

[Icons]
Name: "{group}\TubeFab"; Filename: "{app}\TubeFab.exe"; Components: app
Name: "{userdesktop}\TubeFab"; Filename: "{app}\TubeFab.exe"; Components: app; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Desktop shortcut for the standalone app"; Components: app

[Run]
Filename: "{app}\TubeFab.exe"; Description: "Start TubeFab now"; Components: app; Flags: nowait postinstall skipifsilent

[Messages]
FinishedLabel=TubeFab is installed.%n%nFusion add-in: start (or restart) Fusion and look for the TUBEFAB panel on the Design > Solid tab.%n%nStandalone app: Start menu > TubeFab.
