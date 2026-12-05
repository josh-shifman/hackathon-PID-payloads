@echo off
setlocal
where py >nul 2>nul
if errorlevel 1 goto python
py -3 "%~dp0desktop\app.py"
goto end
:python
python "%~dp0desktop\app.py"
:end
if errorlevel 1 pause
