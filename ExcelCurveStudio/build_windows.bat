@echo off
cd /d "%~dp0"
py -3.12 -m pip install -r requirements.txt || exit /b 1
py -3.12 generate_demo.py || exit /b 1
py -3.12 -m unittest -v test_core || exit /b 1
py -3.12 -m PyInstaller --noconfirm --clean --onefile --windowed --noupx --name ExcelCurveStudio --add-data "demo.xlsx;." --hidden-import openpyxl --hidden-import xlrd --hidden-import matplotlib.backends.backend_qtagg excel_curve_viewer.py || exit /b 1
echo Built dist\ExcelCurveStudio.exe
