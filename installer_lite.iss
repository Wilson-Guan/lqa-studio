; LQA Studio Lite（极速版）Windows 安装器（Inno Setup 6）
; 用法: iscc installer_lite.iss  （需先跑 python build.py --lite 生成 dist\LQA Studio Lite）

[Setup]
AppName=LQA Studio Lite
AppVersion=1.8.27
AppPublisher=xindong
DefaultDirName={autopf}\LQA Studio Lite
DefaultGroupName=LQA Studio Lite
OutputDir=installer
OutputBaseFilename=LQA-Studio-Lite-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
UninstallDisplayIcon={app}\LQA Studio Lite.exe

[Files]
Source: "dist\LQA Studio Lite\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\LQA Studio Lite"; Filename: "{app}\LQA Studio Lite.exe"
Name: "{autodesktop}\LQA Studio Lite"; Filename: "{app}\LQA Studio Lite.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务:"

[Run]
Filename: "{app}\LQA Studio Lite.exe"; Description: "启动 LQA Studio Lite"; Flags: nowait postinstall skipifsilent
