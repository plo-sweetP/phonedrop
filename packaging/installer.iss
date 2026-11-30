; Inno Setup script for PhoneDrop. Built by build.ps1 (which passes /DAppVersion=x.y.z).

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{61C7A3DF-D195-4A78-8270-9637BAEAC377}
AppName=PhoneDrop
AppVersion={#AppVersion}
AppVerName=PhoneDrop {#AppVersion}
AppPublisher=PhoneDrop
AppPublisherURL=https://github.com/plo-sweetP/phonedrop
AppSupportURL=https://github.com/plo-sweetP/phonedrop/issues
DefaultDirName={autopf}\PhoneDrop
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=PhoneDrop-Setup-{#AppVersion}
SetupIconFile=phonedrop.ico
UninstallDisplayIcon={app}\PhoneDrop.exe
UninstallDisplayName=PhoneDrop
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
CloseApplications=force

[Tasks]
Name: "startup"; Description: "Start PhoneDrop automatically when I sign in (recommended)"; GroupDescription: "Startup:"
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "firewallpublic"; Description: "Also allow on Wi-Fi networks set to Public (needed if your home network is marked Public)"; GroupDescription: "Network:"

[Files]
Source: "..\dist\PhoneDrop\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\PhoneDrop"; Filename: "{app}\PhoneDrop.exe"
Name: "{autodesktop}\PhoneDrop"; Filename: "{app}\PhoneDrop.exe"; Tasks: desktopicon
Name: "{autostartup}\PhoneDrop"; Filename: "{app}\PhoneDrop.exe"; Parameters: "--no-browser"; Tasks: startup

[Run]
; Let the iPhone reach PhoneDrop through Windows Firewall (replaces any older rule).
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""PhoneDrop"""; Flags: runhidden; StatusMsg: "Configuring Windows Firewall..."
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""PhoneDrop"" dir=in action=allow program=""{app}\PhoneDrop.exe"" enable=yes profile=private,domain"; Flags: runhidden; Tasks: not firewallpublic
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""PhoneDrop"" dir=in action=allow program=""{app}\PhoneDrop.exe"" enable=yes profile=any"; Flags: runhidden; Tasks: firewallpublic
Filename: "{app}\PhoneDrop.exe"; Description: "Open PhoneDrop now"; Flags: nowait postinstall skipifsilent
; In-app updates run the installer silently; start PhoneDrop again afterwards (as the normal user).
Filename: "{app}\PhoneDrop.exe"; Parameters: "--no-browser --updated"; Flags: nowait runasoriginaluser; Check: WizardSilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/f /im PhoneDrop.exe"; Flags: runhidden; RunOnceId: "StopPhoneDrop"
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""PhoneDrop"""; Flags: runhidden; RunOnceId: "RemoveFirewallRule"
