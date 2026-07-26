@echo off
setlocal EnableExtensions
set "APP_DIR=%~dp0"
set "VENV_PY=%APP_DIR%.venv\Scripts\python.exe"
set "MAIN_FILE=%APP_DIR%main.py"
pushd "%APP_DIR%" || goto :error
title STATCAL ONLINE - Instagram Comment Scraper ^& MHTML Extractor
if not exist "%VENV_PY%" (
  echo The virtual environment was not found.
  echo Run Install and Run.bat first.
  goto :error
)
if not exist "%MAIN_FILE%" (
  echo main.py was not found.
  goto :error
)
"%VENV_PY%" -m streamlit run "%MAIN_FILE%"
set "EXIT_CODE=%ERRORLEVEL%"
popd
exit /b %EXIT_CODE%
:error
popd
pause
exit /b 1
