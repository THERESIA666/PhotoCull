# PhotoCull 选片与调色助手

<p align="center">
  <strong>面向摄影师的高速本地选片 &amp; Lightroom 风格无损调色桌面软件</strong><br/>
  支持 <b>JPG / JPEG / PNG / NEF（尼康 RAW）</b> · 双级 16-bit 浮点代理渲染 · 5 种非 AI 精准局部蒙版 · 全自定义快捷键分拣
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Version-v1.1.1-2ecc71" alt="Version v1.1.1"/>
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white" alt="Python"/>
  <img src="https://img.shields.io/badge/GUI-PyQt6-41CD52?logo=qt&logoColor=white" alt="PyQt6"/>
  <img src="https://img.shields.io/badge/RAW-LibRaw%20(rawpy)-E67E22" alt="LibRaw"/>
  <img src="https://img.shields.io/badge/Platform-Windows-0078D6?logo=windows&logoColor=white" alt="Windows"/>
  <img src="https://img.shields.io/badge/License-MIT-blue" alt="MIT License"/>
</p>

<p align="center">
  📬 <b>联系方式（反馈 / 交流 / 合作）</b>：QQ <code>1004874101</code> · 📖 <a href="docs/HANDOFF.md">开发者与 AI Agent 交接文档</a>
</p>

---

## 界面预览

### 1. 高速选片、EXIF 曝光参数与多文件夹筛选
![选片与多文件夹筛选界面](docs/screenshots/cull_view.png)

### 2. Lightroom 风格无损调色与交互式局部蒙版
![调色与交互式蒙版界面](docs/screenshots/develop_masks_view.png)

---

## 核心特性

### 1. 极速多格式预览（JPG / JPEG / PNG / NEF）
- **双模式 NEF 解码**：默认直读尼康 `.NEF` 内嵌全尺寸预览并自动识别 EXIF 竖拍方向，配合多线程后台预加载与 LRU 缓存实现瞬时切图；需要检验传感器细节时可按 `Shift+D` 一键切换为 **LibRaw 全量精细解码**。
- **PNG 透明通道支持**：自动将带 Alpha 透明通道的 RGBA PNG 合成到暗房背景，无黑边与杂色。
- **专业看图体验**：双击或按 `Z` / `Space` 在「适应窗口」与「100% 像素级放大」间切换、滚轮定点缩放、拖拽平移、临时 90° 旋转（`R`）、单图/网格总览切换（`G`）、底部缩略图胶片条与全屏看图（`F11`）。

### 2. 曝光参数、实时直方图与溢出警告
- **三模式实时直方图**：顶部常驻 **RGB / 亮度 / 分色** 直方图，随调色滑块实时更新，并统计过曝与欠曝像素百分比。
- **完整 EXIF 解析**：突出展示光圈、快门、ISO、曝光补偿，同时读取相机型号、镜头型号、焦距（含等效焦距）、曝光模式、测光模式、白平衡、闪光灯、拍摄时间与分辨率。
- **高光/阴影溢出提示（`H`）**：在画布上以红色高亮过曝区域、蓝色高亮死黑区域；支持按 `I` 显示/隐藏左上角曝光 HUD 浮层。

### 3. 打分（1–5 星）、收藏、RAW+JPG 配对与 XMP 协同
- **无损元数据存储**：星级与收藏保存在本地 SQLite 数据库（`data/photocull.db`），不污染原图目录。
- **RAW+JPG 配对联动（`Shift+P`）**：可随时开关；开启时同目录同名 `.NEF` 与 `.JPG` 合并显示为 `NEF+JPG`，打分、收藏、调色、复制与移动自动同步处理两个文件；关闭则完全独立浏览。
- **Adobe XMP 伴随文件兼容**：可在设置中开启自动同步 `.xmp`，或一键批量导出筛选结果的 `.xmp`（含 `xmp:Rating`、`xmp:Label` 及 Camera Raw `crs:*` 基础曝光/影调参数），导入 **Lightroom / Bridge / Camera Raw** 即可直接继承。

### 4. 多文件夹联合筛选与批量分拣
- **多目录灵活组合**：支持同时打开多个文件夹，通过勾选框自由决定参与筛选的单个或几个目录（可选包含子文件夹）。
- **多维筛选与排序**：支持星级筛选（全部 / 多选指定星级 / `≥` 至少 / `=` 精确）、收藏状态、文件格式（`JPG` / `PNG` / `NEF`）、文件名关键词搜索及按名称/星级/修改时间/文件体积排序。
- **一键批量操作**：支持对当前筛选结果执行 **批量复制 / 批量移动 / 批量导出 XMP / 批量同步调色 / 批量导出成片**。

### 5. 全自定义快捷键 & 3 种快捷分拣使用方式
在 **⚙ 设置 / 快捷键**（`Ctrl+,`）中，所有内置动作与目标文件夹槽位均可绑定**单键或组合键**（如 `Ctrl+1`、`Shift+D`、`Alt+2`），点 `×` 或按 `Backspace` 可设为**不使用**，内置实时冲突提示。目标文件夹支持无限添加，并可在 **3 种使用方式** 间随时切换：
1. **全局复制/移动切换（默认推荐）**：每个目标文件夹设 1 个快捷键，按 `M` 或点击顶部彩色状态按钮一键在「复制模式 / 移动模式」间切换。
2. **每槽位独立动作**：每个目标文件夹各自固定设为「复制」或「移动」。
3. **独立双键直达**：每个目标文件夹同时支持独立的「复制快捷键」和「移动快捷键」。
- 全流程支持 **`Ctrl+Z` 多步撤销**（覆盖移动、复制、批量分拣、打分、收藏与调色）。

### 6. Lightroom 风格无损调色 & 5 种非 AI 精准蒙版
采用与 Lightroom 相同的 **双级 16-bit 浮点代理管线（Proxy Pipeline）**：拖动滑块/画笔时在 `720px` 浮点代理上实时渲染，松手后自动切换 `1600px` 清晰代理并保存参数，导出时对原图（NEF 全量 16-bit RAW）全分辨率渲染。
- **基本与细节面板**：色温、色调、曝光（线性光 EV）、对比度、高光、阴影、白色/黑色色阶、清晰度、去雾、自然饱和度（保护肤色）、饱和度、明度锐化、明度/色彩降噪、暗角、胶片颗粒。
- **色调曲线 & HSL 分色**：可拖动多锚点单调样条曲线（RGB / R / G / B）；8 色系（红/橙/黄/绿/青/蓝/紫/洋红）独立色相/饱和度/明度调节。
- **5 种非 AI 局部蒙版（支持多图层叠加、反转、不透明度与 `O` 键红膜预览）**：
  - **线性渐变蒙版**：画布直接拖拽起点、中点与终点手柄（适合压暗天空/提亮前景）
  - **径向渐变蒙版**：画布直接拖拽椭圆中心与长短轴手柄 + 羽化控制
  - **画笔蒙版**：分辨率无关矢量笔触，支持大小/羽化/流量/橡皮擦/撤一笔
  - **亮度范围蒙版**：按明暗区间精准选中高光/中间调/暗部
  - **颜色范围蒙版**：画布吸管取色 + 容差与羽化调节
- **裁剪、对比、复制/粘贴参数、预设与全分辨率导出**：
  - 自由/固定画幅交互裁剪框（带三分线）与角度拉直；
  - 一键原图对比（`\`）、左右拖拽分屏对比（`Shift+\`）；
  - **一键复制/粘贴与批量应用参数（v1.1 强化）**：支持顶部工具栏、调色面板与胶片条/网格**右键菜单**快速复制某张照片的全部调整参数（`Ctrl+Shift+C`）或**选择性复制**指定类别（`Ctrl+Alt+C`，如复制曝光/色彩/曲线/HSL/蒙版但保留目标原裁剪），并一键粘贴到当前照片（`Ctrl+Shift+V`）或弹窗勾选多张照片批量套用（`Ctrl+Alt+V`），全流程支持 `Ctrl+Z` 撤销；
  - 内置与自定义预设保存/管理，以及单张/批量全分辨率导出为 JPG/PNG（`Ctrl+Shift+E`）。

---

## 快速开始

### 环境要求
- Windows 10 / 11（64 位）
- Python 3.10+

### 安装依赖并运行
```powershell
git clone https://github.com/THERESIA666/PhotoCull.git
cd PhotoCull
pip install -r requirements.txt
python main.py
```

也可以直接双击项目根目录的 `run_photocull.bat` 启动（支持直接将照片文件夹拖到该脚本上打开）。

### 打包为独立 Windows 可执行程序（`.exe`）
```powershell
pip install pyinstaller
.\build_exe.bat
```
打包完成后即可直接将单文件 **`dist\PhotoCull.exe`** 发给他人双击运行，无需配置 Python 环境（配置与数据库会自动保存在 `PhotoCull.exe` 同级的 `data/` 目录中，绿色便携）。

---

## 默认快捷键速查（全部可在设置中修改或禁用）

| 分类 | 功能 | 默认快捷键 |
| :--- | :--- | :--- |
| **浏览导航** | 下一张 / 上一张 | `Right` (`D`) / `Left` (`A`) |
| **浏览导航** | 第一张 / 最后一张 | `Home` / `End` |
| **视图控制** | 切换 100% / 适应窗口 | `Z` / `Space`（或双击画布） |
| **视图控制** | 放大 / 缩小 / 顺逆旋转预览 | `=` / `-` / `R` / `Shift+R` |
| **视图控制** | 单图与网格切换 / 全屏 | `G` / `F11` |
| **视图控制** | 参数 HUD 浮层 / 溢出警告 / NEF 精细解码 | `I` / `H` / `Shift+D` |
| **打分收藏** | 1–5 星评分 / 清除评分 / 切换收藏 | `1`–`5` / `0` (`` ` ``) / `F` (`P`) |
| **分拣操作** | 目标槽位 1–3 / 切换全局复制与移动 | `Ctrl+1`–`3` / `M` |
| **分拣操作** | RAW+JPG 配对切换 / 撤销 / 设置 / 资源管理器定位 | `Shift+P` / `Ctrl+Z` / `Ctrl+,` / `Ctrl+E` |
| **调色蒙版** | 切换调色面板 / 原图对比 / 左右分屏对比 | `E` / `\` / `Shift+\` |
| **调色蒙版** | 蒙版红膜预览 / 复制全部参数 / 选择性复制 | `O` / `Ctrl+Shift+C` / `Ctrl+Alt+C` |
| **调色蒙版** | 粘贴参数到当前图 / 批量应用到其他照片 / 导出成片 | `Ctrl+Shift+V` / `Ctrl+Alt+V` / `Ctrl+Shift+E` |

---

## 项目结构

```text
PhotoCull/
├── main.py                         # 程序入口
├── run_photocull.bat               # Windows 双击快捷启动脚本
├── build_exe.bat                   # PyInstaller 一键打包独立 EXE 脚本
├── requirements.txt                # Python 依赖清单
├── docs/
│   ├── HANDOFF.md                  # 项目交接与开发指南（面向开发者 & AI Agent）
│   └── screenshots/                # 界面实机截图
├── photocull/
│   ├── config.py                   # 配置、快捷键与目标文件夹槽位持久化
│   ├── database.py                 # SQLite 元数据/调色/预设库与 Adobe XMP 导出
│   ├── models.py                   # 照片、EXIF 与筛选状态数据模型
│   ├── edit_models.py              # 无损调色参数、曲线、HSL、裁剪与 5 种蒙版模型
│   ├── image_engine.py             # NEF/JPG/PNG 高速解码、EXIF、直方图与预加载缓存
│   ├── develop_engine.py           # 双级 16-bit 浮点代理渲染、蒙版计算与全分辨率导出
│   ├── file_ops.py                 # 安全复制/移动、冲突策略与多步撤销栈
│   ├── theme.py                    # 暗房风格 QSS 主题样式
│   └── ui/
│       ├── main_window.py          # 主窗口、全局快捷键分发与状态协调
│       ├── image_canvas.py         # 预览画布（缩放、HUD、分屏对比、裁剪与蒙版交互）
│       ├── filmstrip.py            # 底部胶片条与网格缩略图视图
│       ├── folder_filter_panel.py  # 左侧多文件夹管理与多维筛选面板
│       ├── exif_panel.py           # 右侧常驻直方图、EXIF 信息与模式切换容器
│       ├── develop_panel.py        # 调色面板（基本/曲线/HSL/蒙版/裁剪/预设）
│       ├── tone_curve_widget.py    # 交互式单调样条色调曲线控件
│       ├── histogram_widget.py     # RGB / 亮度 / 分色实时直方图控件
│       ├── key_recorder.py         # 单键/组合键/禁用录制控件
│       ├── copy_edits_dialog.py    # 选择性复制参数与多图批量应用对话框
│       ├── settings_dialog.py      # 设置与快捷键自定义窗口
│       └── export_dialog.py        # 单张与批量全分辨率成片导出窗口
└── tests/
    └── test_core.py                # 自动化单元测试与 UI 集成验证套件
```

## 版本更新日志

### v1.1.1
- **新增项目交接与开发文档**（[docs/HANDOFF.md](docs/HANDOFF.md)）：完整梳理架构、核心数据流、双级浮点代理性能约束、PyQt6/Windows 避坑指南、功能扩展手册及后续迭代 Backlog，方便开发者或 AI Agent 直接接手二次开发。
- 在项目介绍文档中补充作者联系方式（QQ：`1004874101`）。

### v1.1
- **新增「复制参数 / 选择性复制 / 粘贴参数 / 批量应用到其他照片」完整工作流**：
  - 支持在顶部工具栏、调色面板及底部胶片条/网格缩略图右键菜单中一键复制某张照片的全部调整参数（曝光、白平衡、质感、细节、色调曲线、HSL、局部蒙版、裁剪）并快速粘贴到其他照片；
  - 新增 **选择性复制对话框（`Ctrl+Alt+C`）**：可按 8 大类别自由勾选（例如一键「不含裁剪」复制，避免横竖图裁剪冲突）；
  - 新增 **批量应用到其他照片对话框（`Ctrl+Alt+V`）**：支持勾选任意多张照片（含全选、除源图外全选、仅收藏快捷筛选）并同步勾选要应用的调整类别，支持 `Ctrl+Z` 整批撤销；
  - 调色面板新增参数剪贴板来源状态提示，顶部工具栏新增「复制参数」「粘贴参数」快捷按钮。

### v1.0
- 首个正式版本：JPG / JPEG / PNG / NEF 多格式极速预览、EXIF 与三模式实时直方图、1–5 星评分与收藏、多文件夹联合筛选、RAW+JPG 配对联动、Adobe XMP 伴随文件导出、3 种自定义快捷分拣模式、Lightroom 风格双级 16-bit 浮点代理调色与 5 种非 AI 局部蒙版。

## 运行测试

```powershell
python tests/test_core.py
```

## 开发者交接与联系方式

- **项目交接文档**：如果你是准备接手继续开发本项目的开发者或 AI Agent，请先阅读 [docs/HANDOFF.md](docs/HANDOFF.md)，内含架构说明、性能不变量、已踩坑记录与扩展指南。
- **联系作者**：QQ `1004874101`（使用反馈、Bug 提交、功能建议或合作交流均欢迎联系）

## License

[MIT License](LICENSE)
