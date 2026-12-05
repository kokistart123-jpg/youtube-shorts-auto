@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === [1/3] prefecture ===
".venv\Scripts\python.exe" -m src.main --channel prefecture
echo.
echo === [2/3] creatures ===
".venv\Scripts\python.exe" -m src.main --channel creatures
echo.
echo === [3/3] aitech ===
".venv\Scripts\python.exe" -m src.main --channel aitech
echo.
echo === ALL 3 CHANNELS DONE ===
pause
