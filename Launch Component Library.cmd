@echo off
setlocal
if exist "%~dp0.venv\Scripts\python.exe" (
  "%~dp0.venv\Scripts\python.exe" -c "import tkinter, mujoco" >nul 2>nul
  if not errorlevel 1 goto project
)
where py >nul 2>nul
if errorlevel 1 goto python
py -3 "%~dp0desktop\app.py" %*
goto end
:project
"%~dp0.venv\Scripts\python.exe" "%~dp0desktop\app.py" %*
goto end
:python
python "%~dp0desktop\app.py" %*
:end
if errorlevel 1 pause
