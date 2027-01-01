@echo off
setlocal EnableDelayedExpansion
chcp 65001 >nul 2>&1
rem Removes TrackForge from this computer: the program, its libraries and tools, the shortcut and starting with Windows. Films are
rem never touched. Settings and the queue stay unless you say otherwise. Python stays too.
if not "%~1"=="--moved" (
    copy /y "%~f0" "%TEMP%\Uninstall_TrackForge.bat" >nul
    start "TrackForge" cmd /d /c ""%TEMP%\Uninstall_TrackForge.bat" --moved "%~dp0." %1"
    exit /b 0
)
for %%I in ("%~2") do set "ROOT=%%~fI"
title TrackForge
set "CS="
for /f "delims=" %%L in ('powershell -NoProfile -ExecutionPolicy Bypass -Command "if ([Globalization.CultureInfo]::CurrentUICulture.TwoLetterISOLanguageName -in @('cs','sk')) { 'cs' }" 2^>nul') do set "CS=%%L"
if not exist "%ROOT%\app\windows\run.pyw" (
    echo TrackForge: "%ROOT%" ?
    pause
    exit /b 1
)
set "ALL="
if "%~3"=="--silent" goto :go
echo.
if defined CS (
    echo   Odinstalovat TrackForge? Filmy zůstanou, jak jsou.
    choice /c AN /n /m "  [A]no / [N]e: "
) else (
    echo   Uninstall TrackForge? Your films stay as they are.
    choice /c YN /n /m "  [Y]es / [N]o: "
)
if !ERRORLEVEL! NEQ 1 exit /b 0
if defined CS (
    choice /c AN /n /m "  Smazat i nastavení, frontu a seznam filmů? [A]no / [N]e: "
) else (
    choice /c YN /n /m "  Also delete the settings, the queue and the list of films? [Y]es / [N]o: "
)
if !ERRORLEVEL! EQU 1 set "ALL=1"

:go
rem Only processes of this installation: started from its folder or from its libraries
set "TF_ROOT=%ROOT%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$a=(Join-Path $env:TF_ROOT 'app\'); $b=(Join-Path $env:LOCALAPPDATA 'TrackForge\'); Get-CimInstance Win32_Process | Where-Object { $_.ProcessId -ne $PID -and $_.CommandLine -and ($_.CommandLine.IndexOf($a,[StringComparison]::OrdinalIgnoreCase) -ge 0 -or $_.CommandLine.IndexOf($b+'env-',[StringComparison]::OrdinalIgnoreCase) -ge 0) } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1
timeout /t 2 /nobreak >nul
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v TrackForge /f >nul 2>&1
reg delete "HKCU\Software\Classes\SystemFileAssociations\.mkv\shell\TrackForge" /f >nul 2>&1
reg delete "HKCU\Software\Classes\Directory\shell\TrackForge" /f >nul 2>&1
del "%APPDATA%\Microsoft\Windows\Start Menu\Programs\TrackForge.lnk" >nul 2>&1
for %%D in (app app.old app.new app.bad) do if exist "%ROOT%\%%D" rmdir /s /q "%ROOT%\%%D"
for %%F in (TrackForge.exe TrackForge.exe.old README.txt README.txt.old LICENSE VERSION Uninstall_TrackForge.bat Uninstall_TrackForge.bat.old) do if exist "%ROOT%\%%F" del /q "%ROOT%\%%F"
rem the folder itself only when nothing else is in it
rmdir "%ROOT%" >nul 2>&1
for /d %%D in ("%LOCALAPPDATA%\TrackForge\env-*") do rmdir /s /q "%%D"
if exist "%LOCALAPPDATA%\TrackForge\tools" rmdir /s /q "%LOCALAPPDATA%\TrackForge\tools"
del "%LOCALAPPDATA%\TrackForge\shortcut" "%LOCALAPPDATA%\TrackForge\open.json" "%LOCALAPPDATA%\TrackForge\running.json" "%LOCALAPPDATA%\TrackForge\run.lock" >nul 2>&1
if defined ALL rmdir /s /q "%LOCALAPPDATA%\TrackForge"
if "%~3"=="--silent" exit /b 0
echo.
if defined CS (echo   Hotovo. Python v počítači zůstal.) else (echo   Done. Python stays on the computer.)
echo.
pause
exit /b 0
