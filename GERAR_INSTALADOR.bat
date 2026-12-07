@echo off
setlocal
cd /d "%~dp0"
title Prof.Control - Criar instalador

echo ==========================================
echo       Prof.Control - Instalador
echo ==========================================
echo.
where py >nul 2>nul
if errorlevel 1 (
 echo Python nao encontrado. Instale Python 3.10+:
 echo https://www.python.org/downloads/windows/
 pause
 exit /b 1
)

if not exist ".build-venv\Scripts\python.exe" (
 py -3 -m venv .build-venv
 if errorlevel 1 goto erro
)
call ".build-venv\Scripts\activate.bat"

echo [1/4] Instalando dependencias...
python -m pip install --upgrade pip
python -m pip install -r "calculador_notas_escolares\requirements.txt"
python -m pip install pyinstaller
if errorlevel 1 goto erro

echo [2/4] Limpando compilacoes anteriores...
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
if exist output rmdir /s /q output
mkdir output

echo [3/4] Gerando icone e empacotando aplicativo...
python "assets\create_icon.py"
if errorlevel 1 goto erro
pyinstaller --noconfirm --clean --windowed --onedir ^
 --name "Prof.Control" ^
 --icon "assets\profcontrol.ico" ^
 --collect-all customtkinter ^
 --collect-all reportlab ^
 --collect-all openpyxl ^
 --add-data "calculador_notas_escolares\fonts;fonts" ^
 --add-data "assets\profcontrol.ico;." ^
 --distpath dist --workpath build ^
 "calculador_notas_escolares\app.py"
if errorlevel 1 goto erro

echo [4/5] Compilando auxiliar de atualizacao...
pyinstaller --noconfirm --clean --onefile --console ^
 --name "ProfControlUpdater" ^
 "calculador_notas_escolares\updater.py"
if errorlevel 1 goto erro
copy /Y "dist\ProfControlUpdater.exe" "dist\Prof.Control\ProfControlUpdater.exe" >nul
if errorlevel 1 goto erro

echo [5/5] Criando Setup.exe com Inno Setup...
set "ISCC=%ProgramFiles(x86)%\Inno Setup 7\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles%\Inno Setup 7\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" (
 echo Nao encontrei o compilador do Inno Setup 7 ou 6.
 echo Abra o atalho Inno Setup Compiler, clique em Propriedades
 echo e confira o caminho do arquivo ISCC.exe.
 echo O aplicativo empacotado esta em dist\Prof.Control
 pause
 exit /b 0
)
echo Compilador encontrado: "%ISCC%"
"%ISCC%" "installer\ProfControl.iss"
if errorlevel 1 goto erro
echo.
echo SUCESSO! Arquivo criado: output\ProfControl_Setup.exe
echo Consulte GITHUB_ATUALIZACOES.txt para publicar futuras versoes.
pause
exit /b 0

:erro
echo.
echo Ocorreu um erro. Leia as mensagens acima.
pause
exit /b 1
