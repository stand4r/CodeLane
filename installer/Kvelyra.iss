#define MyAppName "Kvelyra"
; Single source of truth: the VERSION file in the project root. Bump it only
; there — the About dialog, updater and this installer all read that number.
#define MyAppVersion Trim(FileRead(FileOpen("..\VERSION")))
#define MyAppPublisher "Kvelyra Development Team"
#define MyAppURL "https://github.com/stand4r/CodeLane"
#define MyAppExeName "Kvelyra.exe"

#ifndef ReleaseBundle
  #define ReleaseBundle "..\dist\Kvelyra"
#endif

[Setup]
AppId={{8F9F3E2D-4C3B-4C77-92B1-518D245AC92E}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=..\installer_output
OutputBaseFilename=Kvelyra-Setup-v{#MyAppVersion}
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupIconFile=..\src\Kvelyra.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Uninstallable=yes
CloseApplications=yes

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#ReleaseBundle}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Registry]
; "Открыть с помощью" (per-user, no admin rights needed).
Root: HKCU; Subkey: "Software\Classes\Applications\Kvelyra"; ValueType: string; ValueName: "ApplicationName"; ValueData: "{#MyAppName}"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Applications\Kvelyra\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""
Root: HKCU; Subkey: "Software\Classes\Kvelyra.File\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""; Flags: uninsdeletekey
; Explorer context menu: any file, any folder, folder background.
Root: HKCU; Subkey: "Software\Classes\*\shell\Kvelyra"; ValueType: string; ValueName: "MUIVerb"; ValueData: "Открыть в Kvelyra"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\*\shell\Kvelyra\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""
Root: HKCU; Subkey: "Software\Classes\Directory\shell\Kvelyra"; ValueType: string; ValueName: "MUIVerb"; ValueData: "Открыть папку в Kvelyra"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Directory\shell\Kvelyra\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""
Root: HKCU; Subkey: "Software\Classes\Directory\Background\shell\Kvelyra"; ValueType: string; ValueName: "MUIVerb"; ValueData: "Открыть в Kvelyra"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Directory\Background\shell\Kvelyra\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%V"""
Root: HKCU; Subkey: "Software\Classes\*\OpenWithProgids"; ValueType: string; ValueName: "Kvelyra.File"; ValueData: ""; Flags: uninsdeletevalue

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[Code]
const
  UninstallKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall';

var
  RemovedUninstallers: TArrayOfString;

function WasRemoved(const FileName: String): Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 0 to GetArrayLength(RemovedUninstallers) - 1 do
    if CompareText(RemovedUninstallers[I], FileName) = 0 then
      Result := True;
end;

function RemoveLegacyFromRoot(const RootKey: Integer; var ErrorText: String): Boolean;
var
  Subkeys: TArrayOfString;
  I, ExeEnd, ExitCode: Integer;
  Key, Name, Command, FileName: String;
begin
  Result := True;
  if not RegGetSubkeyNames(RootKey, UninstallKey, Subkeys) then
    Exit;
  for I := 0 to GetArrayLength(Subkeys) - 1 do
  begin
    Key := UninstallKey + '\' + Subkeys[I];
    if not RegQueryStringValue(RootKey, Key, 'DisplayName', Name) then
      Continue;
    if not (CompareText(Name, 'PyScribe') = 0) and
       not (CompareText(Name, 'CodeLane') = 0) then
      Continue;
    if not RegQueryStringValue(RootKey, Key, 'UninstallString', Command) then
    begin
      ErrorText := 'Не найден деинсталлятор старой версии ' + Name + '.';
      Result := False;
      Exit;
    end;
    ExeEnd := Pos('.exe', LowerCase(Command));
    if ExeEnd = 0 then
    begin
      ErrorText := 'Неверный путь деинсталлятора ' + Name + '.';
      Result := False;
      Exit;
    end;
    FileName := RemoveQuotes(Trim(Copy(Command, 1, ExeEnd + 3)));
    if (Pos('unins', LowerCase(ExtractFileName(FileName))) <> 1) or
       not FileExists(FileName) then
    begin
      ErrorText := 'Деинсталлятор ' + Name + ' недоступен: ' + FileName;
      Result := False;
      Exit;
    end;
    if WasRemoved(FileName) then
      Continue;
    ExitCode := -1;
    if not Exec(FileName,
      '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS',
      '', SW_HIDE, ewWaitUntilTerminated, ExitCode) or (ExitCode <> 0) then
    begin
      ErrorText := 'Не удалось удалить ' + Name + '. Код завершения: ' + IntToStr(ExitCode);
      Result := False;
      Exit;
    end;
    SetArrayLength(RemovedUninstallers, GetArrayLength(RemovedUninstallers) + 1);
    RemovedUninstallers[GetArrayLength(RemovedUninstallers) - 1] := FileName;
  end;
end;

procedure RemoveLegacyShellEntries();
var
  I: Integer;
  Name: String;
begin
  for I := 0 to 1 do
  begin
    if I = 0 then Name := 'PyScribe' else Name := 'CodeLane';
    RegDeleteKeyIncludingSubkeys(HKCU, 'Software\Classes\Applications\' + Name);
    RegDeleteKeyIncludingSubkeys(HKCU, 'Software\Classes\' + Name + '.File');
    RegDeleteKeyIncludingSubkeys(HKCU, 'Software\Classes\*\shell\' + Name);
    RegDeleteKeyIncludingSubkeys(HKCU, 'Software\Classes\Directory\shell\' + Name);
    RegDeleteKeyIncludingSubkeys(HKCU, 'Software\Classes\Directory\Background\shell\' + Name);
    RegDeleteValue(HKCU, 'Software\Classes\*\OpenWithProgids', Name + '.File');
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if not RemoveLegacyFromRoot(HKCU, Result) then Exit;
  if not RemoveLegacyFromRoot(HKLM32, Result) then Exit;
  if not RemoveLegacyFromRoot(HKLM64, Result) then Exit;
  RemoveLegacyShellEntries();
end;
