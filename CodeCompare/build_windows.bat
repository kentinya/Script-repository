@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (set "PY=python") else (set "PY=py -3.12")
%PY% -m pip install -r requirements-build.txt || goto failed
%PY% -m unittest -v test_engine test_smart test_alignment test_rte || goto failed
%PY% -c "import PySide6, pygments" || goto failed
set QT_QPA_PLATFORM=offscreen
%PY% -m unittest -v test_qt_smoke || goto failed
%PY% -m PyInstaller --noconfirm --clean --onefile --windowed --noupx --name CodeCompare --collect-all pygments --add-data "examples;examples" main.py || goto failed
start "" /wait "%~dp0dist\CodeCompare.exe" --smoke-test
if errorlevel 1 goto failed
set QT_QPA_PLATFORM=
echo Built: %~dp0dist\CodeCompare.exe
exit /b 0
:failed
echo Build or test failed.
pause
exit /b 1
