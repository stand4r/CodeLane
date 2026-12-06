@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo ===================================================
echo Kvelyra - Self-contained Windows Exe Build
echo ===================================================
echo.
echo Target executable will be windowless (no command prompt).
echo Python runtime and Qt dependencies will be bundled into dist\Kvelyra\.
echo Target PC does NOT need Python installed.
echo.

python -c "import sys; print('Build Python:', sys.version); sys.exit(sys.version_info[:3] < (3, 15, 2) or sys.version_info[:2] != (3, 15))"
if errorlevel 1 (
    echo [ERROR] Activate a Python 3.15.2 or newer 3.15 environment.
    goto :fail
)

python -m pip install -r requirements-optional.txt pyinstaller==6.22.3
if errorlevel 1 (
    echo [ERROR] Failed to verify or install PyInstaller.
    goto :fail
)

if not exist "src\Kvelyra.ico" (
    echo [ERROR] src\Kvelyra.ico not found.
    goto :fail
)

if not exist "Kvelyra.spec" (
    echo [ERROR] Kvelyra.spec not found.
    goto :fail
)

echo Cleaning previous build artifacts...
rmdir /s /q build 2>nul
rmdir /s /q dist 2>nul

echo.
echo Running PyInstaller with Kvelyra.spec...
python -m PyInstaller --noconfirm --clean Kvelyra.spec
if errorlevel 1 goto :fail

if not exist "dist\Kvelyra\Kvelyra.exe" (
    echo [ERROR] dist\Kvelyra\Kvelyra.exe was not created.
    goto :fail
)

echo.
echo ===================================================
echo BUILD SUCCESSFUL!
echo Output folder: %~dp0dist\Kvelyra\
echo Executable:    %~dp0dist\Kvelyra\Kvelyra.exe
echo ===================================================
echo.
echo Next step: run installer\build_installer.bat to generate Inno Setup installer.
pause
exit /b 0

:fail
echo.
echo [ERROR] BUILD FAILED. Check console output above for details.
pause
exit /b 1
