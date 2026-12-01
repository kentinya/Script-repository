# ExcelCurve Studio V2.2 — 车辆信号分析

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


## V2.1：14 英寸笔记本紧凑界面
- 小屏幕默认最大化，左侧数据设置折叠，保留 VIN 快速切换；多工作表时展开设置。
- 整行点击勾选；搜索支持多个关键词（空格或逗号分隔），搜索后回车切换当前结果，方向键移动列表，空格勾选。
- “仅看已选”可快速查看/取消已绘制的信号；“全选结果”仅选中筛选出的信号。
- 默认勾选后自动刷新曲线，可关闭自动绘图并批量选择后手动刷新。已缩放的时间窗口尽量保留。
- 独立子图标题右侧显示当前光标 A、B、差值；未锁定双光标时可直接悬停预览实际样本。长名称或文本可在完整数值表查看。
- 顶部时间栏显示 A/B 和时间差；鼠标预览时间另行显示，提示中可查看完整日期。
- 数值表默认收起，点击“数值表”或 F3 展开，完整显示 A/B、差值和鼠标预览值；叠加模式自动展开。没有采样值时显示 —，不插值。
- Ctrl+F 搜索，F2 显示/隐藏信号库，F3 显示/隐藏数值表；曲线获得焦点后左右方向键逐样点移动当前光标。
- 自动构建包含 1024×600 窗口尺寸、搜索、勾选、双光标读数、预览及显示切换的烟雾测试。真实高 DPI 笔记本显示效果需以实际使用为准。


## V2.2：纵轴与加载体验
- 数字纵轴直接显示实际值，避免偏移量/科学计数法（极大、极小数值除外）；恒定值留出合理显示空间，0/1 信号仅使用 0、1 刻度。
- ON/OFF 等布尔文本状态采用 OFF 在下、ON 在上的固定顺序；长状态标签在刻度上适度截断，完整状态仍见数值表。
- 默认各纵轴独立缩放；“Y 自适应”按当前可见的时间范围调整数值纵轴。右键数字曲线可适应当前时间范围、全部数据或手动输入上下限；“全局”恢复全局范围。
- 读取 Excel/CSV 时使用独立线程，显示当前阶段、动态进度条、已用时。文件读取本身无法准确获取百分比，因此用动态条；时间解析及信号展开按真实已处理行数显示。初始绘图阶段仍在 UI 线程执行，大数据量时可能暂时减慢界面响应。
- 新增信号解析时也显示进度；保留 V2.1 的小屏、信号搜索和曲线读数功能。
