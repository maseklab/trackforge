@echo off
setlocal EnableDelayedExpansion
chcp 65001 >nul 2>&1
rem Python for TrackForge: winget first, then the installer from python.org (only with a valid signature of the Python Software
rem Foundation). Installed for this user only, without administrator rights. Started by TrackForge.exe when no Python 3.10+ is found.
title TrackForge
set "CS="
for /f "delims=" %%L in ('powershell -NoProfile -ExecutionPolicy Bypass -Command "if ([Globalization.CultureInfo]::CurrentUICulture.TwoLetterISOLanguageName -in @('cs','sk')) { 'cs' }" 2^>nul') do set "CS=%%L"
echo.
if defined CS (
    echo   TrackForge potřebuje Python a v tomto počítači není.
    echo   Teď se stáhne z internetu a nainstaluje, jen pro vás a bez práv správce.
) else (
    echo   TrackForge needs Python and it is not on this computer.
    echo   It is now downloaded from the internet and installed, only for you and without administrator rights.
)
echo.
where winget.exe >nul 2>&1
if !ERRORLEVEL! NEQ 0 goto :download
winget.exe install --id Python.Python.3.13 --exact --source winget --scope user --accept-source-agreements --accept-package-agreements
if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" exit /b 0

:download
set "TF_INST=%TEMP%\trackforge-python.exe"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; $base='https://www.python.org/ftp/python/'; $out=$env:TF_INST; $vers=@(); try { $html=(Invoke-WebRequest -UseBasicParsing -Uri $base -TimeoutSec 30).Content; $vers=@([regex]::Matches($html,'href=.(3\.13\.[0-9]+)/') | ForEach-Object { [version]$_.Groups[1].Value } | Sort-Object -Descending -Unique | Select-Object -First 6) } catch { }; $vers += [version]'3.12.10'; foreach ($v in $vers) { $u=$base+$v+'/python-'+$v+'-amd64.exe'; try { Invoke-WebRequest -UseBasicParsing -Uri $u -OutFile $out -TimeoutSec 900; $s=Get-AuthenticodeSignature -LiteralPath $out; if ($s.Status -eq 'Valid' -and $s.SignerCertificate.Subject -match '(^|,\s*)O=(\x22)?Python Software Foundation\2(,|$)') { Write-Host ('Python '+$v); exit 0 } } catch { }; Remove-Item -LiteralPath $out -Force -ErrorAction SilentlyContinue }; exit 1"
if !ERRORLEVEL! NEQ 0 goto :failed
start /wait "" "%TF_INST%" /passive InstallAllUsers=0 PrependPath=0 Include_test=0 Include_tcltk=1 Include_pip=1
set "RC=!ERRORLEVEL!"
del "%TF_INST%" >nul 2>&1
if "!RC!"=="0" exit /b 0

:failed
echo.
if defined CS (
    echo   Python se nepodařilo nainstalovat. Nainstalujte ho z https://www.python.org/downloads/ ^(3.10 nebo novější^)
    echo   a spusťte TrackForge znovu.
) else (
    echo   Python could not be installed. Install it from https://www.python.org/downloads/ ^(3.10 or newer^)
    echo   and start TrackForge again.
)
echo.
pause
exit /b 1
