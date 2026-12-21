@echo off
setlocal
set "HOSTPY="
if defined CONDA_PYTHON_EXE if exist "%CONDA_PYTHON_EXE%" set "HOSTPY=%CONDA_PYTHON_EXE%"
for %%D in ("%USERPROFILE%" "%LOCALAPPDATA%" "%ProgramData%" "%ProgramFiles%") do (
  for %%N in (miniconda3 miniforge3 anaconda3) do (
    if not defined HOSTPY if exist "%%~D\%%N\python.exe" set "HOSTPY=%%~D\%%N\python.exe"
  )
)
if not defined HOSTPY (
  where python.exe >nul 2>nul
  if errorlevel 1 (
    echo Install Miniconda first, then open this file again.
    echo https://www.anaconda.com/docs/getting-started/miniconda/install
    pause
    exit /b 1
  )
  set "HOSTPY=python.exe"
)
"%HOSTPY%" -I -u "%~dp0launcher.py" %*
if errorlevel 1 (
  echo Setup or launch failed. Check the messages above. Miniconda is required.
  pause
  exit /b 1
)
