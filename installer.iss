#define AppName "System Boost"
#define AppPublisher "Felipe Grolla"
#define AppExeName "System Boost.exe"
#define AppRepoURL "https://github.com/Grolla05/System_Boost"
; Silent update (backend/updater.py, Enter on the "ATUALIZAÇÃO DISPONÍVEL!!" screen):
;   SystemBoost-Setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /UPDATE

[Setup]
AppId={{E7E3BE91-8A42-4E2F-9D62-79EA83D1A021}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisherURL={#AppRepoURL}
AppSupportURL={#AppRepoURL}/issues
AppUpdatesURL={#AppRepoURL}/releases
AppPublisher={#AppPublisher}
DefaultDirName={autopf}\System Boost
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=admin
OutputDir={#SourceDir}
OutputBaseFilename=SystemBoost-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName={#AppName}
Uninstallable=yes

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "{#SourceDir}\System Boost.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\System Boost"; Filename: "{app}\{#AppExeName}"
Name: "{autodesktop}\System Boost"; Filename: "{app}\{#AppExeName}"

[Run]
; Launched through the desktop shortcut with shellexec: postinstall entries run as the original,
; unelevated user, and the exe requires Administrator (--uac-admin), so a direct CreateProcess
; would fail with error 740.
Filename: "{autodesktop}\System Boost.lnk"; Description: "Iniciar o System Boost"; Flags: postinstall shellexec nowait skipifsilent
; Auto-update (/UPDATE): the app quit so its exe could be replaced; reopen it. This setup is
; already elevated (launched by the elevated app), so a direct start satisfies --uac-admin.
Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; Check: EhAtualizacao; Flags: nowait

[Code]
function TemParam(Nome: String): Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), '/' + Nome) = 0 then begin
      Result := True;
      exit;
    end;
end;

// /UPDATE: silent setup launched by the app itself (backend/updater.py)
function EhAtualizacao: Boolean;
begin
  Result := TemParam('UPDATE');
end;

// The app launches this setup and quits right away; wait (up to 60 s) for its exe to be
// released, or the copy over "System Boost.exe" would fail on a locked file.
function InitializeSetup: Boolean;
var
  ResultCode: Integer;
begin
  Result := True;
  if EhAtualizacao then
    Exec('powershell.exe', '-NoProfile -ExecutionPolicy Bypass -Command "Wait-Process -Name ''System Boost'' -Timeout 60 -ErrorAction SilentlyContinue"',
      '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

// Versions up to 0.1.0 installed per user; that copy must not survive next to this one.
procedure CurStepChanged(CurStep: TSetupStep);
var
  OldUninstaller: String;
  ResultCode: Integer;
begin
  if CurStep = ssInstall then
  begin
    OldUninstaller := ExpandConstant('{localappdata}\Programs\System Boost\unins000.exe');
    if FileExists(OldUninstaller) then
      Exec(OldUninstaller, '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  end;
end;

// Runs before the files go away: the exe is what knows how to restore the saved values.
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  ResultCode: Integer;
begin
  if (CurUninstallStep = usUninstall) and not UninstallSilent
    and FileExists(ExpandConstant('{localappdata}\WinCleaner\tweaks_state.json'))
    and (MsgBox('Desfazer os ajustes aplicados pelo System Boost antes de remover?', mbConfirmation, MB_YESNO) = IDYES) then
  begin
    if not Exec(ExpandConstant('{app}\{#AppExeName}'), 'undo --all', '', SW_SHOW, ewWaitUntilTerminated, ResultCode)
      or (ResultCode <> 0) then
      MsgBox('Alguns ajustes não foram desfeitos. Depois de remover, restaure-os pelas configurações do Windows.', mbError, MB_OK);
  end;
end;
