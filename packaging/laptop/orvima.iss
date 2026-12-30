; Installs for this person only, so it never asks for an administrator.
#ifndef Version
  #define Version "0.0.0"
#endif
[Setup]
AppId={{6E1B7C0B-6B0E-4B7E-9C39-0F1F0A7B8311}
AppName=Orvima
AppVersion={#Version}
AppPublisher=Orvima
AppPublisherURL=https://orvima.in
DefaultDirName={localappdata}\Programs\Orvima
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir=dist
OutputBaseFilename=Orvima-Setup-{#Version}
SetupIconFile=build\orvima.ico
UninstallDisplayIcon={app}\Orvima.exe
UninstallDisplayName=Orvima
Compression=lzma2/fast
SolidCompression=yes
LZMANumBlockThreads=2
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Tasks]
Name: desktop; Description: "Put Orvima on the desktop"

[InstallDelete]
; Files of an older version must not be mixed with the new ones.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\Orvima\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\Orvima"; Filename: "{app}\Orvima.exe"
Name: "{userdesktop}\Orvima"; Filename: "{app}\Orvima.exe"; Tasks: desktop

[Run]
Filename: "{app}\Orvima.exe"; Description: "Open Orvima"; Flags: nowait postinstall skipifsilent

[Registry]
; Written by the app when "Start with Windows" is ticked. Taken away with it.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "Orvima"; ValueType: none; Flags: uninsdeletevalue dontcreatekey

[UninstallRun]
; Only the copy being removed: `orvima serve` is an orvima.exe too, and so is a copy in another folder.
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -NonInteractive -Command ""Get-Process Orvima -ErrorAction SilentlyContinue | Where-Object {{ $_.Path -eq (Join-Path (Get-Location).Path 'Orvima.exe') } | ForEach-Object {{ taskkill /PID $_.Id /T /F }"""; WorkingDir: "{app}"; Flags: runhidden; RunOnceId: "CloseOrvima"
