@echo off
REM ===================================================================
REM  Build Windows — dossier dist\GestionCommerciale\ (onedir)
REM  A copier/distribuer EN ENTIER (le dossier, pas le seul .exe).
REM ===================================================================
setlocal EnableExtensions
cd /d "%~dp0"

echo [1/4] Preparation de l'environnement virtuel...
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -c "import pip" 1>nul 2>nul
    if errorlevel 1 (
        echo Venv corrompu detecte — recreation...
        rmdir /s /q .venv
    )
)
if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
    if errorlevel 1 (
        echo ERREUR : impossible de creer .venv
        pause
        exit /b 1
    )
)

echo [2/4] Installation des dependances...
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
if errorlevel 1 (
    echo ERREUR : pip casse dans le venv. Suppression et nouvel essai...
    call deactivate 2>nul
    rmdir /s /q .venv
    python -m venv .venv
    call .venv\Scripts\activate.bat
    python -m ensurepip --upgrade
    python -m pip install --upgrade pip
    if errorlevel 1 (
        echo ERREUR : pip toujours inutilisable. Reinstallez Python 3.
        pause
        exit /b 1
    )
)
python -m pip install -r requirements.txt
if errorlevel 1 (
    echo ERREUR : echec pip install -r requirements.txt
    pause
    exit /b 1
)
python -c "import PyInstaller; import PySide6; print('deps OK', PyInstaller.__version__)"
if errorlevel 1 (
    echo ERREUR : PyInstaller / PySide6 absents apres install.
    pause
    exit /b 1
)

echo [3/5] Generation de version_info.txt (metadonnees editeur/version)...
python scripts\make_version_info.py
if errorlevel 1 (
    echo ERREUR : generation de version_info.txt echouee.
    pause
    exit /b 1
)

echo [4/5] Generation de dist\GestionCommerciale\ (onedir)...
python -m PyInstaller gestion_app.spec --noconfirm
if errorlevel 1 (
    echo ERREUR : PyInstaller a echoue.
    pause
    exit /b 1
)

echo [5/5] Verification...
python scripts\verify_exe_modules.py dist\GestionCommerciale
if errorlevel 1 (
    echo ERREUR : build incomplet. Ne pas distribuer.
    pause
    exit /b 1
)

echo.
echo === TERMINE ===
echo Copiez TOUT LE DOSSIER :
echo   dist\GestionCommerciale\
echo (l'exe seul ne suffit plus — le sous-dossier _internal est necessaire)
echo En cas de fermeture immediate : exclusion antivirus, ou
echo %%APPDATA%%\GestionCommerciale\startup_error.log
pause
endlocal
