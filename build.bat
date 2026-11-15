@echo off
setlocal
cd /d "%~dp0"

echo ==== ymir build ====

rem Set to --uac-admin if your macro must control windows running as admin.
rem Leave empty for fewer antivirus flags.
set ADMIN_FLAG=

if not exist "main.py" (
    echo main.py not found next to build.bat
    pause
    exit /b 1
)
if not exist "image\" (
    echo The "image" folder was not found next to build.bat
    pause
    exit /b 1
)
if not exist "version.txt" (
    echo version.txt not found next to build.bat
    pause
    exit /b 1
)

echo Creating clean build environment...
if exist ".buildenv" rmdir /s /q ".buildenv"
python -m venv .buildenv
call ".buildenv\Scripts\activate.bat"

python -m pip install --upgrade pip
python -m pip install pyinstaller mss opencv-python numpy pydirectinput keyboard
if errorlevel 1 (
    echo Could not install the requirements.
    pause
    exit /b 1
)

echo Building...
python -m PyInstaller --noconfirm --clean --onefile --windowed --noupx %ADMIN_FLAG% ^
    --name ymir ^
    --icon "image\ymir.ico" ^
    --version-file "version.txt" ^
    --add-data "image;image" ^
    --add-data "change.md;." ^
    --add-data "guides;guides" ^
    main.py
if errorlevel 1 (
    echo Build failed.
    pause
    exit /b 1
)

echo.
echo Done! Your exe is in the "dist" folder: dist\ymir.exe
echo (The "image" folder is bundled inside it. Stats are saved in Documents\Ymir Macro.)
pause
