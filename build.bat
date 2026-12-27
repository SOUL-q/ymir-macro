@echo off
setlocal
cd /d "%~dp0"

set "VERSION="
if exist "ymir\version.txt" set /p VERSION=<"ymir\version.txt"
if not defined VERSION set "VERSION=unknown"
echo === Building ymir %VERSION% ===

rem Check everything is here before touching the old build
set "MISSING="
for %%f in ("main.py" "ymir\version.txt" "change.md" "credit.md" "README.md" "image\ymir.ico" "guides\." "built in\.") do (
    if not exist "%%~f" (
        echo Missing: %%~f
        set "MISSING=1"
    )
)
if defined MISSING goto :failed

echo Installing build tools and libraries...
python -m pip install --upgrade pyinstaller opencv-python numpy mss keyboard pydirectinput
if errorlevel 1 goto :failed

echo Cleaning old builds...
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
if exist ymir.spec del ymir.spec
if exist main.spec del main.spec

echo Building ymir.exe...
python -m PyInstaller --onefile --noconsole --clean --name ymir --icon "image\ymir.ico" ^
    --add-data "image;image" ^
    --add-data "ymir\version.txt;ymir" ^
    --add-data "guides;guides" ^
    --add-data "built in;built in" ^
    --add-data "change.md;." ^
    --add-data "credit.md;." ^
    --add-data "README.md;." ^
    main.py
if errorlevel 1 goto :failed
if not exist "dist\ymir.exe" goto :failed

echo Writing SHA-1 and SHA-256 checksums...
call :checksum SHA1 sha1
if errorlevel 1 goto :failed
call :checksum SHA256 sha256
if errorlevel 1 goto :failed
> "dist\version.txt" echo %VERSION%

echo.
echo Done! ymir %VERSION% is in the dist folder:
echo   ymir.exe, ymir.exe.sha1, ymir.exe.sha256, version.txt
echo.
type "dist\ymir.exe.sha1"
pause
exit /b 0

:failed
echo.
echo Build failed. Check the messages above.
pause
exit /b 1

rem %1 = certutil algorithm, %2 = file extension
:checksum
set "HASH="
for /f "skip=1 delims=" %%h in ('certutil -hashfile "dist\ymir.exe" %1') do if not defined HASH set "HASH=%%h"
if not defined HASH exit /b 1
set "HASH=%HASH: =%"
> "dist\ymir.exe.%2" echo %HASH% *ymir.exe
exit /b 0