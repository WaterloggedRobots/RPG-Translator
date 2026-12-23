@echo off
rem Drag a game folder (the one with Game.exe) onto this file.
if "%~1"=="" (
  echo Drag the game's folder onto this file.
  pause
  exit /b 1
)
set "PYTHONPATH=%~dp0..;%PYTHONPATH%"
py -3 -m rpgtl translate "%~1"
pause
