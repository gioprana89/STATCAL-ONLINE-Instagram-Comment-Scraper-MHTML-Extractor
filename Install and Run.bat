@echo off
setlocal EnableExtensions

set "APP_DIR=%~dp0"
set "VENV_DIR=%APP_DIR%.venv"
set "VENV_PY=%VENV_DIR%\Scripts\python.exe"
set "REQUIREMENTS=%APP_DIR%requirements.txt"
set "MAIN_FILE=%APP_DIR%main.py"

pushd "%APP_DIR%" || goto :folder_error
title STATCAL ONLINE - Instagram Comment Scraper ^& MHTML Extractor

echo ============================================================
echo STATCAL ONLINE - Instagram Comment Scraper and MHTML Extractor
echo ============================================================
echo.

if not exist "%MAIN_FILE%" (
  echo ERROR: main.py was not found in:
  echo %APP_DIR%
  goto :error
)
if not exist "%REQUIREMENTS%" (
  echo ERROR: requirements.txt was not found in:
  echo %APP_DIR%
  goto :error
)

where py >nul 2>nul
if not errorlevel 1 (
  set "PY_CMD=py -3"
  goto :python_found
)
where python >nul 2>nul
if not errorlevel 1 (
  set "PY_CMD=python"
  goto :python_found
)

echo ERROR: Python was not found.
echo Install Python 3.10 or newer and select Add Python to PATH.
goto :error

:python_found
%PY_CMD% -c "import sys; print('Python version:', sys.version.split()[0]); raise SystemExit(0 if sys.version_info >= (3,10) else 1)"
if errorlevel 1 (
  echo ERROR: Python 3.10 or newer is required.
  goto :error
)

if exist "%VENV_DIR%" if not exist "%VENV_PY%" (
  echo Removing an incomplete virtual environment...
  rmdir /s /q "%VENV_DIR%"
)

if not exist "%VENV_PY%" (
  echo Creating the Python virtual environment...
  %PY_CMD% -m venv "%VENV_DIR%"
  if errorlevel 1 goto :venv_error
)

if not exist "%VENV_PY%" goto :venv_error

echo Updating pip, setuptools, and wheel...
"%VENV_PY%" -m pip install --upgrade pip setuptools wheel
if errorlevel 1 goto :error

echo Installing required packages...
"%VENV_PY%" -m pip install -r "%REQUIREMENTS%"
if errorlevel 1 goto :error

echo Installing Chromium for live Instagram extraction...
"%VENV_PY%" -m playwright install chromium
if errorlevel 1 goto :error

echo Starting STATCAL ONLINE...
"%VENV_PY%" -m streamlit run "%MAIN_FILE%"
set "EXIT_CODE=%ERRORLEVEL%"
popd
exit /b %EXIT_CODE%

:venv_error
echo ERROR: The Python virtual environment could not be created correctly.
echo Expected executable: %VENV_PY%
goto :error

:folder_error
echo ERROR: The application folder could not be opened.
pause
exit /b 1

:error
echo.
echo Installation or startup failed. Review the message above.
echo Helpful commands: py -0p, python --version, where python
popd
pause
exit /b 1
