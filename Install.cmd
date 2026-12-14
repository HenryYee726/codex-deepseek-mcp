@echo off
if /i "%~1"=="--no-gui" "%~dp0scripts\run.cmd" install --no-gui
"%~dp0scripts\run.cmd" install
