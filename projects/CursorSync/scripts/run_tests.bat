@echo off
setlocal
set "ROOT=%~dp0.."
set "PYTHONPATH=%ROOT%\src"
python -m unittest discover -s "%ROOT%\tests" -v
exit /b %ERRORLEVEL%
