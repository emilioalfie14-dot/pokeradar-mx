@echo off
REM PokéRadar MX — instala la COMPRA ASISTIDA en Windows. Doble clic para correrlo.
REM Necesitas Google Chrome, Python 3 (python.org, marca "Add to PATH") y Git (git-scm.com).
set DIR=%USERPROFILE%\pokeradar
if exist "%DIR%\.git" (git -C "%DIR%" pull -q) else (git clone --depth 1 https://github.com/emilioalfie14-dot/pokeradar-mx "%DIR%")
python -m venv "%DIR%\.venv"
"%DIR%\.venv\Scripts\pip" install -q -r "%DIR%\requirements.txt" playwright
findstr /C:"NTFY_TOPIC" "%DIR%\.env" >nul 2>&1 || (
  set /p T=Pega tu tema de ntfy y Enter: 
  call echo NTFY_TOPIC=%%T%%>> "%DIR%\.env"
)
(echo @echo off& echo cd /d "%DIR%"& echo git pull -q& echo "%DIR%\.venv\Scripts\python" -m pokeradar comprador& echo pause) > "%USERPROFILE%\Desktop\PokeRadar Comprador.bat"
echo Se abrira Chrome: inicia sesion en Walmart, Liverpool y Gameplanet y vuelve aqui.
cd /d "%DIR%" && "%DIR%\.venv\Scripts\python" -m pokeradar comprador --login
echo Listo. Para activarlo: doble clic en "PokeRadar Comprador" en tu Escritorio y dejalo abierto.
pause
