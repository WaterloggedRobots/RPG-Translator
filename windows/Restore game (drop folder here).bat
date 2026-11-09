@echo off
if "%~1"=="" (
  echo Drag the game's folder onto this file.
  pause
  exit /b 1
)
set "PYTHONPATH=%~dp0..;%PYTHONPATH%"
py -3 -m rpgtl restore "%~1"
pause
