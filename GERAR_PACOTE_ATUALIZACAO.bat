@echo off
setlocal
cd /d "%~dp0"
title Prof.Control - Gerar pacote de atualizacao 1.2.5

echo ==========================================
echo   Prof.Control - Pacote de atualizacao
echo ==========================================
echo.
where py >nul 2>nul
if errorlevel 1 (
 echo Python nao encontrado. Instale Python 3.10+.
 pause
 exit /b 1
)

if not exist ".build-venv\Scripts\python.exe" (
 py -3 -m venv .build-venv
 if errorlevel 1 goto erro
)
call ".build-venv\Scripts\activate.bat"

echo [1/5] Instalando dependencias...
python -m pip install --upgrade pip
python -m pip install -r "calculador_notas_escolares\requirements.txt"
python -m pip install pyinstaller
if errorlevel 1 goto erro

echo [2/5] Limpando compilacoes anteriores...
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
if not exist output mkdir output

echo [3/5] Gerando icone e empacotando Prof.Control...
python "assets\create_icon.py"
if errorlevel 1 goto erro
pyinstaller --noconfirm --clean --windowed --onedir ^
 --name "Prof.Control" ^
 --icon "assets\profcontrol.ico" ^
 --collect-all customtkinter ^
 --collect-all reportlab ^
 --collect-all openpyxl ^
 --add-data "calculador_notas_escolares\fonts;fonts" ^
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

echo [5/5] Gerando ZIP com os arquivos no formato esperado pelo atualizador...
if exist "output\ProfControl_1.2.5_update.zip" del /q "output\ProfControl_1.2.5_update.zip"
powershell -NoProfile -ExecutionPolicy Bypass -Command "Compress-Archive -Path 'dist\Prof.Control\*' -DestinationPath 'output\ProfControl_1.2.5_update.zip' -CompressionLevel Optimal -Force"
if errorlevel 1 goto erro

echo.
echo SUCESSO! Pacote criado em:
echo output\ProfControl_1.2.5_update.zip
echo.
echo ATENCAO: teste primeiro em uma copia do banco e da instalacao.
echo Depois publique o ZIP como arquivo de uma GitHub Release e atualize latest.json
echo com a URL direta do arquivo e o SHA-256 calculado.
pause
exit /b 0

:erro
echo.
echo ERRO ao gerar o pacote. Leia as mensagens acima.
pause
exit /b 1
