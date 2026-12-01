; Job-Auto Studio — Modern 3-Step Windows Installer (Inno Setup 6)
#ifndef MyAppVersion
  #define MyAppVersion "2.3.0"
#endif

[Setup]
AppId={{7B6C8F41-4D2E-4A9A-9E6F-8F3A2B1C9D4E}
AppName=Job-Auto Studio
AppVersion={#MyAppVersion}
AppVerName=Job-Auto Studio {#MyAppVersion}
AppPublisher=Aditya Oryza Mahendra
AppPublisherURL=https://adityaoryza.my.id
AppSupportURL=https://adityaoryza.my.id
AppUpdatesURL=https://github.com/adityaoryza/job-auto/releases
DefaultDirName={autopf}\JobAutoStudio
DefaultGroupName=Job-Auto Studio
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
DisableWelcomePage=yes
DisableDirPage=auto
DisableProgramGroupPage=yes
DisableReadyPage=yes
WizardStyle=modern
SetupIconFile=assets\app.ico
WizardImageFile=assets\wizard_large.bmp
WizardSmallImageFile=assets\wizard_small.bmp
WizardImageStretch=yes
Compression=lzma2/ultra64
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=.
OutputBaseFilename=JobAutoStudio-Setup
UninstallDisplayIcon={app}\JobAutoStudio.exe
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Messages]
BeveledLabel=Job-Auto Studio · Aditya Oryza · adityaoryza.my.id

[Tasks]
Name: "desktopicon"; Description: "Create a &Desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "dist\JobAutoStudio\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Job-Auto Studio"; Filename: "{app}\JobAutoStudio.exe"
Name: "{group}\Website (adityaoryza.my.id)"; Filename: "https://adityaoryza.my.id"
Name: "{group}\Uninstall Job-Auto Studio"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Job-Auto Studio"; Filename: "{app}\JobAutoStudio.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\JobAutoStudio.exe"; Description: "Launch Job-Auto Studio"; Flags: nowait postinstall skipifsilent
