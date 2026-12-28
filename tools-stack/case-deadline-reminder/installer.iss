; Inno Setup 6 安装包脚本
; 由 build_windows.bat 在 PyInstaller 打包完成后调用：
;   ISCC.exe installer.iss
; 产物：dist\CaseDeadlineReminder-Setup-1.5.exe

#define MyAppName "案件期限提醒"
#define MyAppVersion "1.5"
#define MyAppPublisher "CaseDeadlineReminder"
#define MyAppExeName "CaseDeadlineReminder.exe"

[Setup]
AppId=CaseDeadlineReminder
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\CaseDeadlineReminder
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=dist
OutputBaseFilename=CaseDeadlineReminder-Setup-{#MyAppVersion}
SetupIconFile=assets\app.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
MinVersion=10.0
CloseApplications=yes
RestartApplications=no
VersionInfoVersion=1.5.0.0
VersionInfoProductName={#MyAppName}
VersionInfoProductVersion=1.5
VersionInfoDescription={#MyAppName} 安装程序

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务："; Flags: unchecked

[Files]
Source: "dist\CaseDeadlineReminder\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "docs\CaseDeadlineReminder-使用说明.pdf"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "docs\案件期限提醒-操作指南.pdf"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "README.md"; DestDir: "{app}\docs"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "立即启动 {#MyAppName}"; Flags: nowait postinstall skipifsilent

; 说明：卸载时默认保留 %USERPROFILE%\CaseDeadlineReminder 下的用户数据（data.db / rules.json / config.json），
; 防止误删案件期限数据。如需彻底清理，请在卸载后手动删除该目录。
