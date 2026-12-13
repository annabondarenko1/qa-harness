@echo off
setlocal
chcp 65001 >nul
set "PYTHONIOENCODING=utf-8"
cd /d "%~dp0"
set "py=.venv\Scripts\python.exe"
"%py%" tests\cart.py lint || goto fail
"%py%" tests\cart.py replay || goto fail
"%py%" tests\negative.py || goto fail
"%py%" tests\ui_known_bad.py || goto fail
echo.
echo Offline checks passed.
if /i "%~1"=="offline" exit /b 0
choice /m "Run fresh tests on demo.yupe.ru"
if errorlevel 2 exit /b 0
"%py%" tests\cart.py live || goto fail
"%py%" tests\cart.py gate || goto fail
pause
exit /b 0
:fail
echo Check failed. See the error above.
pause
exit /b 1
