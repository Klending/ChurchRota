@echo off
rem Builds the Church Rota Windows installer on this PC.
rem
rem Double-click it, or run it from a command prompt. It:
rem   1. finds uv (as rota.bat does: on PATH, or in .uv\, downloading it if needed),
rem   2. makes a throwaway build environment in build\venv with Python 3.13,
rem   3. installs Church Rota with its build tools (PyInstaller, pywebview),
rem   4. builds the program folder dist\ChurchRota with PyInstaller,
rem   5. runs the built program's self-test,
rem   6. compiles dist\ChurchRotaSetup-<version>.exe with Inno Setup, if installed.
rem
rem The Google client file (google_client.json or client_secret_*.json in the project
rem folder) is bundled into the installer, so only share the installer with people who
rem may use that Google project. The public releases on GitHub are built by
rem .github/workflows/release.yml with this script. build\ and dist\ are git-ignored.
rem
rem Set ROTA_BUILD_NOPAUSE=1 to skip the "press a key" at the end.
setlocal EnableExtensions
set "ROOT=%~dp0..\.."
for %%R in ("%ROOT%") do set "ROOT=%%~fR"
set "UVDIR=%ROOT%\.uv"
set "UV_PYTHON_INSTALL_DIR=%UVDIR%\python"
set "BUILD=%ROOT%\build"
set "BVENV=%BUILD%\venv"
set "BPY=%BVENV%\Scripts\python.exe"
set "DIST=%ROOT%\dist"
set "APPDIR=%DIST%\ChurchRota"
rem Python for the build: within PY_RANGE of the launchers, with wheels for all dependencies.
set "BUILD_PYTHON=3.13"

call :find_uv
if not defined UV call :download_uv
if not defined UV (
    echo Couldn't find or download uv. Install it: https://docs.astral.sh/uv/getting-started/installation/ 1>&2
    goto :fail
)

echo [1/5] Making a fresh build environment in %BVENV% ...
if exist "%BVENV%" rmdir /s /q "%BVENV%"
"%UV%" venv --quiet --python %BUILD_PYTHON% "%BVENV%" || goto :fail

echo [2/5] Installing Church Rota and the build tools ...
"%UV%" pip install --quiet --python "%BPY%" "%ROOT%[build]" || goto :fail

"%BPY%" -c "import tomllib, sys; print(tomllib.load(open(sys.argv[1], 'rb'))['project']['version'])" "%ROOT%\pyproject.toml" > "%BUILD%\version.txt" || goto :fail
set /p VERSION=<"%BUILD%\version.txt"
if not defined VERSION goto :fail
echo     Version %VERSION%

echo [3/5] Building the program with PyInstaller ...
"%BPY%" -m PyInstaller --noconfirm --clean --log-level WARN --distpath "%DIST%" --workpath "%BUILD%\pyinstaller" "%ROOT%\packaging\ChurchRota.spec" || goto :fail

echo [4/5] Running the built program's self-test ...
set "SELFTEST_LOG=%BUILD%\self-test.log"
if exist "%SELFTEST_LOG%" del "%SELFTEST_LOG%"
start "" /wait "%APPDIR%\ChurchRota.exe" --self-test --log "%SELFTEST_LOG%"
set "SELFTEST_EXIT=%ERRORLEVEL%"
if exist "%SELFTEST_LOG%" type "%SELFTEST_LOG%"
if not "%SELFTEST_EXIT%"=="0" (
    echo The self-test failed ^(exit code %SELFTEST_EXIT%^). 1>&2
    goto :fail
)

echo [5/5] Making the installer with Inno Setup ...
call :find_iscc
if not defined ISCC (
    echo.
    echo Inno Setup isn't installed, so no installer was made. The program itself is ready in
    echo   %APPDIR%
    echo To make the installer, install Inno Setup 6 ^(free^), for example with
    echo   winget install JRSoftware.InnoSetup
    echo or from https://jrsoftware.org/isdl.php, then run this script again.
    goto :done
)
"%ISCC%" /Q "/DAppVersion=%VERSION%" "/DSourceDir=%APPDIR%" "/O%DIST%" "%~dp0ChurchRota.iss" || goto :fail
echo.
echo Done: %DIST%\ChurchRotaSetup-%VERSION%.exe
echo It contains the Google client file from the project folder, if there was one: share it only with people who may use that Google project.
goto :done

:fail
echo.
echo The build failed (see above). 1>&2
if not defined ROTA_BUILD_NOPAUSE pause
exit /b 1

:done
if not defined ROTA_BUILD_NOPAUSE pause
exit /b 0

rem ----- subroutines -----

:find_uv
set "UV="
if exist "%UVDIR%\bin\uv.exe" (set "UV=%UVDIR%\bin\uv.exe" & goto :eof)
if exist "%UVDIR%\Scripts\uv.exe" (set "UV=%UVDIR%\Scripts\uv.exe" & goto :eof)
for /f "delims=" %%U in ('where uv 2^>nul') do (
    if not defined UV set "UV=%%U"
)
goto :eof

:download_uv
echo Downloading uv into %UVDIR% ...
powershell -NoProfile -ExecutionPolicy ByPass -Command "$env:UV_UNMANAGED_INSTALL = '%UVDIR%\bin'; irm https://astral.sh/uv/install.ps1 | iex"
call :find_uv
goto :eof

:find_iscc
set "ISCC="
for /f "delims=" %%I in ('where ISCC 2^>nul') do (
    if not defined ISCC set "ISCC=%%I"
)
if defined ISCC goto :eof
for %%D in ("%LOCALAPPDATA%\Programs\Inno Setup 6" "%ProgramFiles(x86)%\Inno Setup 6" "%ProgramFiles%\Inno Setup 6") do (
    if not defined ISCC if exist "%%~D\ISCC.exe" set "ISCC=%%~D\ISCC.exe"
)
goto :eof
