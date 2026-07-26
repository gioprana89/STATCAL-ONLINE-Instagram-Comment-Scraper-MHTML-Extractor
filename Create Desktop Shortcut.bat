@echo off
setlocal
set "APP_DIR=%~dp0"
set "TARGET=%APP_DIR%Run App.bat"
set "SHORTCUT=%USERPROFILE%\Desktop\STATCAL Instagram Comment Extractor.lnk"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws=New-Object -ComObject WScript.Shell; $s=$ws.CreateShortcut('%SHORTCUT%'); $s.TargetPath='%TARGET%'; $s.WorkingDirectory='%APP_DIR%'; $s.IconLocation='%APP_DIR%app_icon.ico'; $s.Save()"
if errorlevel 1 (
  echo Failed to create the desktop shortcut.
  pause
  exit /b 1
)
echo Desktop shortcut created successfully.
pause
