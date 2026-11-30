@echo off
rem Removes the TubeFab add-in from Fusion. Your die library is kept.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" -Uninstall
