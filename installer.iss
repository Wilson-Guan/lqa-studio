; LQA Studio Windows 安装器（Inno Setup 6）
; 用法: iscc installer.iss  （需先跑 python build.py 生成 dist\LQA Studio）

[Setup]
AppName=LQA Studio
AppVersion=1.8.23
AppPublisher=xindong
DefaultDirName={autopf}\LQA Studio
DefaultGroupName=LQA Studio
OutputDir=installer
OutputBaseFilename=LQA-Studio-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
UninstallDisplayIcon={app}\LQA Studio.exe

[Files]
Source: "dist\LQA Studio\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\LQA Studio"; Filename: "{app}\LQA Studio.exe"
Name: "{autodesktop}\LQA Studio"; Filename: "{app}\LQA Studio.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务:"

[Run]
Filename: "{app}\LQA Studio.exe"; Description: "启动 LQA Studio"; Flags: nowait postinstall skipifsilent
