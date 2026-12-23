@echo off
rem Start the game first, then drag a box around its text window.
set "PYTHONPATH=%~dp0..;%PYTHONPATH%"
py -3 -m rpgtl overlay --select
pause
