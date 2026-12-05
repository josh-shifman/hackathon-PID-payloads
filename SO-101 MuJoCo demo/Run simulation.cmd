@echo off
setlocal
cd /d "%~dp0"
if exist "MuJoCo Runner.exe" (
  "MuJoCo Runner.exe" --project "." %*
) else (
  python run_sim.py --project "." %*
)
if errorlevel 1 pause
