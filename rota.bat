@echo off
rem Church Rota launcher (Windows).
rem
rem On first run it:
rem   1. finds uv (https://docs.astral.sh/uv/), or downloads it into .uv\,
rem   2. uses uv to create .venv with a supported Python (3.11 or later, see
rem      PY_RANGE), downloading one into .uv\python\ if the machine has none,
rem   3. installs the app and its dependencies into .venv.
rem After that it just runs the app. Nothing is installed outside this folder,
rem apart from uv's download cache.
rem
rem Set ROTA_PYTHON to the path of a particular Python 3.11+ to use that one.
setlocal EnableExtensions
set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"
set "VENV=%ROOT%\.venv"
set "VPY=%VENV%\Scripts\python.exe"
set "UVDIR=%ROOT%\.uv"
set "STAMP=%VENV%\.rota-installed"
rem Python versions to use. The upper bound is the newest Python that all the
rem dependencies (notably OR-Tools) publish builds for; raise it when they catch up.
rem Keep this value in quotes wherever it is used: < and > are special in batch files.
set "PY_RANGE=>=3.11,<3.15"
set "PY_REQUEST=%PY_RANGE%"
if defined ROTA_PYTHON set "PY_REQUEST=%ROTA_PYTHON%"
rem Pythons uv downloads go here, so everything stays inside the project folder.
set "UV_PYTHON_INSTALL_DIR=%UVDIR%\python"

if exist "%VPY%" goto :install

call :find_uv
if not defined UV call :download_uv
if not defined UV (
    echo Couldn't download uv, which Church Rota uses to set up Python. 1>&2
    echo Check your internet connection, or install uv yourself: 1>&2
    echo   https://docs.astral.sh/uv/getting-started/installation/ 1>&2
    exit /b 1
)
echo First run: creating a virtual environment with a supported Python ... 1>&2
"%UV%" venv --quiet --seed --python "%PY_REQUEST%" "%VENV%"
if errorlevel 1 (
    if exist "%VENV%" rmdir /s /q "%VENV%"
    echo Couldn't create the virtual environment. 1>&2
    exit /b 1
)

:install
"%VPY%" -c "import hashlib, os, sys; want = hashlib.sha256(open(sys.argv[1], 'rb').read()).hexdigest(); have = open(sys.argv[2]).read().strip() if os.path.exists(sys.argv[2]) else ''; sys.exit(0 if want == have else 1)" "%ROOT%\pyproject.toml" "%STAMP%"
if not errorlevel 1 goto :run
echo Installing Church Rota and its dependencies (this can take a minute) ... 1>&2
call :find_uv
if defined UV (
    "%UV%" pip install --quiet --python "%VPY%" -e "%ROOT%"
) else (
    "%VPY%" -m pip install --quiet -e "%ROOT%"
)
if errorlevel 1 (
    rem Start again from scratch next time rather than keep a broken environment.
    rmdir /s /q "%VENV%"
    echo Installing the dependencies failed (see above^). Check your internet connection 1>&2
    echo and run the command again. 1>&2
    exit /b 1
)
"%VPY%" -c "import hashlib, sys; open(sys.argv[2], 'w').write(hashlib.sha256(open(sys.argv[1], 'rb').read()).hexdigest())" "%ROOT%\pyproject.toml" "%STAMP%"

:run
"%VPY%" -m churchrota %*
exit /b %ERRORLEVEL%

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
echo Downloading uv (used to set up Python^) into %UVDIR% ... 1>&2
rem The official installer, told to install into .uv\bin and not to change PATH.
powershell -NoProfile -ExecutionPolicy ByPass -Command "$env:UV_UNMANAGED_INSTALL = '%UVDIR%\bin'; irm https://astral.sh/uv/install.ps1 | iex" 1>&2
call :find_uv
if defined UV goto :eof
rem Fallback: any Python with pip can fetch uv into .uv (not into that Python).
for %%P in (py python) do (
    if not defined UV (
        %%P -m pip install --quiet --target "%UVDIR%" uv >nul 2>&1 && call :find_uv
    )
)
goto :eof
