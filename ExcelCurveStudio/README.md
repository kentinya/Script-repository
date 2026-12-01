# ExcelCurve Studio V2 — 车辆信号分析

Windows 64 位单文件 EXE，无需安装 Python，离线使用。

## 下载与构建
打开仓库 [Actions](https://github.com/kentinya/Script-repository/actions/workflows/build-excelcurve-studio.yml)，选择成功的构建，在 Artifacts 下载 ExcelCurveStudio-Windows-x64，解压并双击 ExcelCurveStudio.exe。首次启动可能较慢；目前未进行代码签名。每次修改本目录自动构建，也可手动 Run workflow。

本地 Windows 构建（Python 3.12 x64）：
```powershell
cd ExcelCurveStudio
python -m pip install -r requirements.txt
python generate_demo.py
python -m unittest -v test_core
python -m PyInstaller --noconfirm --clean --onefile --windowed --noupx --name ExcelCurveStudio --add-data "demo.xlsx;." --hidden-import openpyxl --hidden-import xlrd --hidden-import matplotlib.backends.backend_qtagg excel_curve_viewer.py
```

## 使用方法
1. 打开 Excel/CSV（XLSX、XLS、XLSM、CSV），或点击演示数据。
2. 选择工作表、车辆 VIN、时间基准，搜索并勾选信号，点击绘制。
3. 点击或拖动光标 A；点击＋ B 添加第二个光标，显示时间差、数值差、状态变化；滚轮缩放，也可框选、平移。
4. 导出比较 CSV、复制比较结果或保存 PNG/SVG/PDF。

表头：车辆VIN码、采集时间、上报时间、信号名1、信号名2……
时间：2026-08-04 18:51:30。采用采集时间绘图，不使用上报时间。
支持标量数字、文本、数字数组与未加引号的 ON/OFF 数组。
默认按首样本 T 至 T+9s 展开十秒数据包；也可切换末样本或包结束时间。默认标量仅在采集时刻有值，可选择整包恒定假设。丢包断线，缺失值不补零；重复时间点以最后一个非空值为准。

## 隐私
所有车辆数据只在本机处理；GitHub 中仅包含代码及合成演示数据生成器。
