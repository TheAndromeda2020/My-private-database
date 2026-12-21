@echo off
setlocal
set "ROOT=%~dp0.."
set "PYTHONPATH=%ROOT%\src"
python -m PyInstaller --noconfirm --clean --windowed --onefile --name CursorSync --paths "%ROOT%\src" --distpath "%ROOT%\dist" --workpath "%ROOT%\build" --specpath "%ROOT%\packaging" "%ROOT%\packaging\cursor_sync_app.py"
exit /b %ERRORLEVEL%
