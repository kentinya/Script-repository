# CodeCompare Qt — Workbench 界面优化版

Python / PySide6 桌面代码比较工具，面向 Windows 64 位。支持文件与目录比较、忽略注释、智能函数与 RTE 调用配对、位置/内容变化分离、双向合并、紧凑布局。

- [RTE 版详细说明](README_RTE.md)
- [历史版本说明](README_HISTORY.md)
- [Windows 构建记录](https://github.com/kentinya/Script-repository/actions/workflows/build-codecompare.yml)
- [Windows EXE Release](https://github.com/kentinya/Script-repository/releases/tag/codecompare-workbench-2026.12.08)（本次构建成功后出现）

## Workbench 界面更新

- 精简顶部操作栏，常用路径、比较、侧栏和专注功能直接可见，其他操作收进统一菜单。
- 采用统一线性图标、低干扰浅色/深色配色、无多余按钮边框、下划线式比较标签。
- 智能内容比较新增可折叠配对列表，文件侧栏不再重复展示位置差异块。
- 智能预览增加代码语法色、低对比行号和 Ctrl+滚轮统一缩放。
- F11 一键隐藏路径、侧栏及配对列表，退出恢复原显示状态；Ctrl+B 单独切换文件侧栏。
- 内置示例默认打开 PowerSource；比较引擎、合并算法和原始行号映射不变。
- CI Qt 测试同时输出 853×480 与 1280×720 实际运行窗口截图，见 Actions 的 `CodeCompare-Qt-previews` artifact。

## 使用

下载 Release 的 `CodeCompare.exe`，双击运行，无需安装 Python。EXE 未进行数字签名；首次启动可能较慢。源代码运行：Python 3.12 x64，`python -m pip install -r requirements.txt`，`python main.py`。

## 本地构建

Windows 安装 Python 3.12 x64 后双击 `build_windows.bat`。脚本安装构建依赖，执行核心与 Qt 测试，生成 `dist/CodeCompare.exe`，并验证 EXE 启动和 PowerSource 对齐。GitHub Actions 同样执行测试与单文件打包，提供 SHA256 校验值。

## 注意

示例为根据局部照片重建的测试样例，并非完整真实工程；智能比较不等于 C/C++ 编译语义验证，调用位置改变可能影响行为。合并确认后才写入源文件。
