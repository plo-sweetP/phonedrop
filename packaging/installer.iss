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
; On an upgrade: keep the same folder and the options chosen last time.
UsePreviousAppDir=yes
UsePreviousTasks=yes
DisableDirPage=auto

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
; Right-click files in File Explorer -> Send to -> iPhone (PhoneDrop)
Name: "{usersendto}\iPhone (PhoneDrop)"; Filename: "{app}\PhoneDrop.exe"; Parameters: "--send"; IconFilename: "{app}\PhoneDrop.exe"

[Run]
; Let the iPhone reach PhoneDrop through Windows Firewall (replaces any older rule).
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""PhoneDrop"""; Flags: runhidden; StatusMsg: "Configuring Windows Firewall..."
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""PhoneDrop"" dir=in action=allow program=""{app}\PhoneDrop.exe"" enable=yes profile=private,domain"; Flags: runhidden; Tasks: not firewallpublic
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""PhoneDrop"" dir=in action=allow program=""{app}\PhoneDrop.exe"" enable=yes profile=any"; Flags: runhidden; Tasks: firewallpublic
Filename: "{app}\PhoneDrop.exe"; Description: "Open PhoneDrop now"; Flags: nowait postinstall skipifsilent
; In-app updates run the installer silently; start PhoneDrop again afterwards (as the normal user).
Filename: "{app}\PhoneDrop.exe"; Parameters: "--no-browser --updated"; Flags: nowait runasoriginaluser; Check: WizardSilent

[Code]
{ ---- Upgrade detection -------------------------------------------------------
  Windows records each install under the uninstall key for our AppId. If it's
  there, this is an upgrade (or reinstall/downgrade): say so, skip the questions
  answered last time, and label the buttons accordingly. }

const
  UninstallKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{61C7A3DF-D195-4A78-8270-9637BAEAC377}_is1';

var
  PrevVersion: String;
  Mode: String;           { '', 'upgrade', 'reinstall', 'downgrade' }
  UpgradePage: TOutputMsgWizardPage;

{ Compare dotted versions numerically: -1 if A < B, 0 if equal, 1 if A > B }
function CompareVersions(A, B: String): Integer;
var
  PA, PB, NA, NB: Integer;
begin
  Result := 0;
  while (Result = 0) and ((A <> '') or (B <> '')) do
  begin
    PA := Pos('.', A); PB := Pos('.', B);
    if PA = 0 then begin NA := StrToIntDef(A, 0); A := ''; end
    else begin NA := StrToIntDef(Copy(A, 1, PA - 1), 0); A := Copy(A, PA + 1, Length(A)); end;
    if PB = 0 then begin NB := StrToIntDef(B, 0); B := ''; end
    else begin NB := StrToIntDef(Copy(B, 1, PB - 1), 0); B := Copy(B, PB + 1, Length(B)); end;
    if NA < NB then Result := -1
    else if NA > NB then Result := 1;
  end;
end;

function InitializeSetup(): Boolean;
var
  Cmp: Integer;
begin
  Result := True;
  PrevVersion := '';
  Mode := '';
  if RegQueryStringValue(HKA, UninstallKey, 'DisplayVersion', PrevVersion) and (PrevVersion <> '') then
  begin
    Cmp := CompareVersions('{#AppVersion}', PrevVersion);
    if Cmp > 0 then Mode := 'upgrade'
    else if Cmp = 0 then Mode := 'reinstall'
    else Mode := 'downgrade';
    Log('Previous PhoneDrop install found: ' + PrevVersion + ' -> mode: ' + Mode);

    if (Mode = 'downgrade') and not WizardSilent() then
      Result := MsgBox('A newer version of PhoneDrop (' + PrevVersion + ') is already installed.' + #13#10#13#10 +
                       'Install the older version {#AppVersion} anyway?',
                       mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
  end
  else
    Log('No previous PhoneDrop install found: fresh install');
end;

procedure InitializeWizard();
var
  Title, Body: String;
begin
  if Mode = '' then Exit;
  if Mode = 'upgrade' then
  begin
    Title := 'Upgrade PhoneDrop';
    Body := 'PhoneDrop ' + PrevVersion + ' is installed on this PC.' + #13#10#13#10 +
            'Setup will upgrade it to version {#AppVersion}.' + #13#10#13#10 +
            'Your settings, iPhone pairing, save folder and received photos are kept, ' +
            'and the options you picked last time stay the same.';
  end
  else if Mode = 'reinstall' then
  begin
    Title := 'Reinstall PhoneDrop';
    Body := 'PhoneDrop {#AppVersion} is already installed on this PC.' + #13#10#13#10 +
            'Setup will reinstall it, which can fix a damaged install. ' +
            'Your settings, iPhone pairing, save folder and received photos are kept.';
  end
  else
  begin
    Title := 'Install an older PhoneDrop';
    Body := 'PhoneDrop ' + PrevVersion + ' is installed on this PC.' + #13#10#13#10 +
            'Setup will replace it with the older version {#AppVersion}. ' +
            'Your settings, iPhone pairing, save folder and received photos are kept.';
  end;
  UpgradePage := CreateOutputMsgPage(wpWelcome, Title,
    'PhoneDrop ' + PrevVersion + ' to {#AppVersion}', Body);
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  { On an upgrade the options were answered last time; they're reused automatically. }
  Result := (Mode <> '') and (PageID = wpSelectTasks);
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if Mode = '' then Exit;
  if CurPageID = wpReady then
  begin
    if Mode = 'upgrade' then WizardForm.NextButton.Caption := '&Upgrade'
    else if Mode = 'reinstall' then WizardForm.NextButton.Caption := '&Reinstall';
  end
  else if CurPageID = wpFinished then
  begin
    if Mode = 'upgrade' then
      WizardForm.FinishedLabel.Caption := 'PhoneDrop has been upgraded from ' + PrevVersion +
        ' to {#AppVersion}. Your settings and pairing were kept.'
    else
      WizardForm.FinishedLabel.Caption := 'PhoneDrop {#AppVersion} is installed. Your settings and pairing were kept.';
  end;
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo,
  MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
begin
  Result := '';
  if Mode = 'upgrade' then
    Result := 'Upgrade:' + NewLine + Space + 'PhoneDrop ' + PrevVersion + ' to {#AppVersion}' + NewLine + NewLine
  else if Mode = 'reinstall' then
    Result := 'Reinstall:' + NewLine + Space + 'PhoneDrop {#AppVersion}' + NewLine + NewLine
  else if Mode = 'downgrade' then
    Result := 'Replace with older version:' + NewLine + Space + 'PhoneDrop ' + PrevVersion + ' to {#AppVersion}' + NewLine + NewLine;
  Result := Result + MemoDirInfo + NewLine + NewLine + MemoTasksInfo;
end;

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/f /im PhoneDrop.exe"; Flags: runhidden; RunOnceId: "StopPhoneDrop"
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""PhoneDrop"""; Flags: runhidden; RunOnceId: "RemoveFirewallRule"
