@echo off
cd /d "%~dp0"
start "Local Voice Input" ".venv\Scripts\pythonw.exe" -E -s -m voice_input
