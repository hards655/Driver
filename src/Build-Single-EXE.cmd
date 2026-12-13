@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul || (echo Install Python 3.12 x64 on this BUILD PC only. & goto fail)
where go >nul 2>nul || (echo Install Go on this BUILD PC only. & goto fail)
py -3.12 -m venv .buildenv || goto fail
".buildenv\Scripts\python.exe" -m pip --isolated install --index-url https://pypi.org/simple -r requirements-build.txt || goto fail
".buildenv\Scripts\python.exe" build.py || goto fail
echo.
echo Single file created in dist. Python and Go are NOT needed on the destination PC.
pause
exit /b 0
:fail
echo Build failed. See the messages above.
pause
exit /b 1
