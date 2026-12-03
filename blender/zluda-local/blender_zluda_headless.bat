@echo off
setlocal
if not defined ZLUDA_EXE set "ZLUDA_EXE=C:\Users\USUARIO\Downloads\zluda\zluda.exe"
if not defined BLENDER_EXE set "BLENDER_EXE=C:\Program Files\Blender Foundation\Blender 4.4\blender.exe"

if not exist "%ZLUDA_EXE%" (
    echo [ERROR] ZLUDA no encontrado en: "%ZLUDA_EXE%" 1>&2
    exit /b 1
)
if not exist "%BLENDER_EXE%" (
    echo [ERROR] Blender no encontrado en: "%BLENDER_EXE%" 1>&2
    exit /b 1
)

"%ZLUDA_EXE%" -- "%BLENDER_EXE%" %*
exit /b %ERRORLEVEL%
