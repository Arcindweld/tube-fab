@echo off
rem Installs the TubeFab add-in for Fusion (current user, no admin needed).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"
