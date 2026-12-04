#define MyAppName "Prof.Control"
#define MyAppVersion "1.2.2"
#define MyAppPublisher "Prof.Control"
#define MyAppExeName "Prof.Control.exe"

[Setup]
AppId={{8D3FBC9E-9C2B-4C0C-ACF5-41A5C6A12F31}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\Prof.Control
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=admin
OutputDir=..\output
OutputBaseFilename=ProfControl_Setup
SetupIconFile=..\assets\profcontrol.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "desktopicon"; Description: "Criar atalho na Área de Trabalho"; GroupDescription: "Atalhos:"; Flags: checkedonce

[Dirs]
Name: "{localappdata}\Prof.Control"; Flags: uninsneveruninstall
Name: "{localappdata}\Prof.Control\backups"; Flags: uninsneveruninstall

[Files]
Source: "..\dist\Prof.Control\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Abrir Prof.Control"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
; Não apagar dados pessoais em LocalAppData.
