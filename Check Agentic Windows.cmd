@echo off
call "%~dp0deploy\Start Agentic Flake Searcher.cmd" --source --check
if errorlevel 1 exit /b 1
if not "%~1"=="--no-pause" pause
