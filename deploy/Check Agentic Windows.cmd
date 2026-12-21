@echo off
call "%~dp0Start Agentic Flake Searcher.cmd" --check
if errorlevel 1 exit /b 1
if not "%~1"=="--no-pause" pause
