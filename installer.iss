; LQA Studio Windows 安装器（Inno Setup 6）
; 用法: ISCC.exe /DAppVer=<APP_VER> installer.iss  （先跑 python build.py 生成 dist\LQA Studio）

#ifndef AppVer
  ; 版本号由构建传入：ISCC.exe /DAppVer=1.8.425 installer.iss
  ; 不传就是 0.0.0，宁可显示得明显不对，也不要留一个过期版本号骗人
  #define AppVer "0.0.0"
#endif

[Setup]
AppName=LQA Studio
AppVersion={#AppVer}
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
