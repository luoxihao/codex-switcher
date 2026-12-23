@echo off
setlocal

set "SCRIPT_DIR=%~dp0"
set "LIB_DIR=%CODEX_SWITCHER_LIB_DIR%"
if "%LIB_DIR%"=="" (
    if exist "%SCRIPT_DIR%..\..\..\src\codex_switcher\__main__.py" (
        for %%I in ("%SCRIPT_DIR%..\..\..\src") do set "LIB_DIR=%%~fI"
    ) else if exist "%LOCALAPPDATA%\codex-switcher\lib\codex_switcher\__main__.py" (
        set "LIB_DIR=%LOCALAPPDATA%\codex-switcher\lib"
    ) else (
        echo 错误：找不到 codex-switcher Python 核心目录，请重新运行 install.ps1。 1>&2
        exit /b 1
    )
)

set "PY_CMD="
if not "%CODEX_SWITCHER_PYTHON%"=="" (
    set "PY_CMD=%CODEX_SWITCHER_PYTHON%"
) else (
    where py >nul 2>&1 && set "PY_CMD=py -3"
    if not defined PY_CMD where python >nul 2>&1 && set "PY_CMD=python"
)
if not defined PY_CMD (
    echo 错误：未找到 Python 3（需要 3.8+）。可运行：winget install Python.Python.3.12 1>&2
    exit /b 1
)

if defined PYTHONPATH (
    set "PYTHONPATH=%LIB_DIR%;%PYTHONPATH%"
) else (
    set "PYTHONPATH=%LIB_DIR%"
)

%PY_CMD% -m codex_switcher %*
exit /b %ERRORLEVEL%
