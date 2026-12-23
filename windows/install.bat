@echo off
rem Installs rpgtl and the overlay's packages for the current user.
cd /d "%~dp0.."
py -3 -m pip install --user -e ".[overlay]"
if errorlevel 1 (
  echo.
  echo Install failed. Python 3.11 or newer from python.org is needed ^(tick "Add to PATH"^).
)
pause
