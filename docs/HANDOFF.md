# PhotoCull 项目交接与开发指南（面向开发者 & AI Agent）

> **当前版本**：`v1.1.1`  
> **仓库地址**：https://github.com/THERESIA666/PhotoCull.git  
> **项目维护联系方式**：QQ `1004874101`

本文档旨在让任何新接手的开发者或 AI 编程 Agent 在 **5 分钟内** 完整掌握 PhotoCull 的架构、核心数据流、性能约束、已踩过的坑以及功能扩展方式，实现无缝继续开发。

---

## 1. 项目定位与技术栈

PhotoCull 是一款面向摄影师的 **Windows 原生桌面选片 + Lightroom 风格无损调色** 软件，强调高速本地切图、零破坏原图、离线运行和极高快捷键自由度。

| 层级 | 技术选型 | 说明 |
| :--- | :--- | :--- |
| 运行环境 | Python 3.10+（开发验证环境：Python 3.12.9） | 兼容 Anaconda 与标准 CPython |
| 桌面 UI | `PyQt6 >= 6.5.0` | 自绘暗房样式 QSS、画布、直方图、曲线、胶片条委托 |
| RAW 解码 | `rawpy >= 0.20.0`（LibRaw 封装） | 极速提取 NEF 内嵌预览 + 16-bit RAW 解马赛克 |
| 图像处理 | `numpy >= 1.24.0`, `opencv-python >= 4.8.0`, `Pillow >= 10.0.0` | 双级浮点代理调色、蒙版渲染、全分辨率导出 |
| EXIF 解析 | `exifread >= 3.0.0` + Pillow fallback | 支持 JPG/JPEG/NEF/PNG 元数据与方向解析 |
| 本地存储 | Python 内置 `sqlite3` + JSON (`data/`) | 绿色便携，不向照片目录写入多余文件（除非用户开启 XMP） |
| 打包分发 | `PyInstaller` (`build_exe.bat`) | 单文件独立 `dist/PhotoCull.exe`（约 110 MB） |

---

## 2. 目录与模块职责总览

```text
PhotoCull/
├── main.py                         # 程序入口：初始化 QApplication、DARKROOM_QSS、加载 CLI 传入目录
├── run_photocull.bat               # Windows 快捷启动脚本（支持拖拽文件夹打开）
├── build_exe.bat                   # PyInstaller 单文件精简打包脚本（已排除重型无关库）
├── requirements.txt                # 运行依赖
├── data/                           # 运行期自动生成（已 gitignore）：config.json & photocull.db
├── docs/
│   ├── HANDOFF.md                  # 本交接文档
│   └── screenshots/                # README 展示截图（cull_view.png, develop_masks_view.png）
├── photocull/
│   ├── __init__.py                 # __version__ 版本号唯一真相源
│   ├── config.py                   # AppConfig、BUILTIN_SHORTCUTS、TargetFolderSlot、冻结路径解析
│   ├── database.py                 # MetadataDB（photo_meta / photo_edits / user_presets）+ XMP 写入
│   ├── models.py                   # ExifInfo、PhotoItem、FilterState、支持格式集合
│   ├── edit_models.py              # EditParams、CropParams、MaskLayer、BrushStroke、内置预设、选择性合并
│   ├── image_engine.py             # ImageEngine（多线程预加载 + LRU）、EXIF、直方图、溢出遮罩
│   ├── develop_engine.py           # DevelopProxyCache（1600px/720px）、LUT 调色管线、5 种蒙版、全分辨率导出
│   ├── file_ops.py                 # 安全复制/移动（含配对与 XMP）、冲突策略、UndoEntry 撤销栈
│   ├── theme.py                    # DARKROOM_QSS 暗房主题
│   └── ui/
│       ├── main_window.py          # MainWindow：全局状态机、事件过滤快捷键、调度渲染与撤销
│       ├── image_canvas.py         # ImageCanvas：缩放平移、HUD、溢出、分屏对比、裁剪框、蒙版交互手柄/画笔
│       ├── filmstrip.py            # PhotoListModel + PhotoThumbDelegate + 胶片条/网格 + 右键菜单
│       ├── folder_filter_panel.py  # 左侧多文件夹勾选、星级/收藏/格式筛选、搜索排序、批量操作
│       ├── exif_panel.py           # 右侧容器：常驻直方图 + [信息与分拣 | 调色与蒙版] 切换
│       ├── develop_panel.py        # 调色面板：基本/细节、曲线/HSL、5 种蒙版、裁剪/预设、底部操作栏
│       ├── tone_curve_widget.py    # 交互式单调三次 Hermite 样条曲线控件（RGB/R/G/B）
│       ├── histogram_widget.py     # QPainter RGB/亮度/分色直方图 + 过曝/欠曝统计
│       ├── key_recorder.py         # 单键/组合键/禁用录制控件与 PortableText 归一化
│       ├── copy_edits_dialog.py    # 选择性复制对话框 + 多图批量应用对话框
│       ├── settings_dialog.py      # 3 标签页设置窗口（快捷键、目标槽位/分拣模式、RAW/XMP 偏好）
│       └── export_dialog.py        # 单张/批量全分辨率成片导出对话框（带后台 QThread 进度条）
└── tests/
    └── test_core.py                # 6 项核心单测与 PyQt6 UI 集成测试
```

---

## 3. 核心架构设计 & 不可破坏的不变量（Invariants）

任何后续改动都应严格遵守以下架构约定：

### 3.1 便携路径与 PyInstaller 兼容（`photocull/config.py`）
- `APP_ROOT` 通过 `getattr(sys, "frozen", False)` 区分运行态：
  - 源码运行：`Path(__file__).resolve().parent.parent`
  - 打包 `.exe` 运行：`Path(sys.executable).resolve().parent`（**切勿**改为 `sys._MEIPASS`，否则用户数据会写入临时目录并在退出后丢失）。
- 所有持久化文件（`config.json`、`photocull.db`）统一放在 `APP_ROOT / "data"` 下。

### 3.2 SQLite 持久化与 Windows 文件锁（`photocull/database.py`）
- 表结构共 3 张表：
  1. `photo_meta(path_key PRIMARY KEY, original_path, rating, favorite, updated_at)`
  2. `photo_edits(path_key PRIMARY KEY, original_path, edit_json, updated_at)`
  3. `user_presets(name PRIMARY KEY, edit_json, updated_at)`
- 所有路径主键必须先经 `normalize_path()`（`os.path.normcase(os.path.abspath(path))`），保证 Windows 大小写与斜杠差异下查表一致。
- **关键约定**：`_connect()` 使用 `@contextlib.contextmanager` 在 `finally` 中显式 `conn.close()`。Python 中仅写 `with sqlite3.connect(...)` **不会**关闭连接，在 Windows 上会导致文件被锁死（`WinError 32`）。
- 文件移动（`rename_path`）与复制（`copy_meta`）会**同时迁移/复制评分、收藏和 `photo_edits` 调色记录**。

### 3.3 图像加载与 NEF 方向处理（`photocull/image_engine.py`）
- 选片浏览模式追求极致速度：
  - `.nef` 默认调用 `rawpy.extract_thumb()` 提取内嵌全尺寸 JPEG 预览（~15ms）；若内嵌 JPEG 缺失 EXIF `Orientation` 标签，会读取 NEF 主 IFD0 的方向并调用 `_apply_orientation()` 补正。
  - `.png` 跳过 `exifread`（避免无意义警告日志），由 Pillow 统一读取尺寸/eXIf；带透明通道的 `RGBA`/`LA`/`P` 图片统一合成到 `(17, 18, 21)` 暗房背景。
- 后台预加载使用 `ImageEngine` 内的 `_photo_pool` 与 `_thumb_pool`（均为 `QThreadPool`），并通过 LRU `OrderedDict` 控制内存上限。

### 3.4 Lightroom 双级浮点代理管线（`photocull/develop_engine.py`）
为了在纯 Python + CPU 上获得接近 Lightroom 的拖动跟手度，管线严格遵循 **三档分辨率策略**：
1. **交互拖动档（`proxy_lo`，长边 ≤ 720px，float32）**：滑块拖动、曲线拖拽、蒙版手柄拖动、画笔涂抹时，由 `MainWindow._live_render_timer`（20ms 合并节流）触发实时渲染。
2. **静止预览档（`proxy_hi`，长边 ≤ 1600px，float32）**：松手提交（`committed`）时渲染清晰画面，并同步更新直方图、溢出警告、原图对比缓存与 SQLite。
3. **成片导出档（原图全分辨率）**：`export_edited_photo()` 对 NEF 调用 `rawpy.postprocess(half_size=False, output_bps=16, highlight_mode=Blend)` 进行完整 16-bit 解码，再走完全相同的 `render_develop_pipeline(..., apply_crop=True)`。

**性能铁律**：
- **禁止**在逐像素热路径上对百万级 float32 数组直接调用 `np.power()`（一次耗时 >80ms）。当前已将线性光曝光、黑白色阶与 S 曲线对比度全部融合为 **4096 项 1D LUT 查表**（`_apply_lut_fast`），线性/径向蒙版使用 1D 广播向量替代 `np.mgrid`。新增像素算子时务必保持同等向量化/LUT 风格。
- 所有蒙版几何坐标（渐变点、椭圆、画笔点、裁剪框）均以 **归一化 `[0.0, 1.0]` 坐标** 存储，确保在 `720px`、`1600px` 和 `45MP` 全分辨率导出下效果完全一致。

### 3.5 全局快捷键分发与录制（`key_recorder.py` & `main_window.py`）
- 快捷键通过安装在 `QApplication` 上的 `MainWindow.eventFilter` 统一拦截，而非分散绑定 `QShortcut`：
  - 若当前有模态对话框打开（`QApplication.activeModalWidget() is not None`），不拦截；
  - 若焦点在 `QLineEdit`（如文件名搜索框），仅响应 `Esc` 退出焦点，其余放行给输入法；
  - 统一经 `key_event_to_portable_str()` 转为标准 `QKeySequence.PortableText`（已处理 Windows 下 `Shift+1` 变成 `!` 的映射问题）。
- 目标文件夹分拣支持 3 种可随时切换的使用方式（`config.slot_usage_mode`）：`global_mode`、`per_slot`、`dual_key`，切换时调用 `_rebuild_shortcut_map()` 即时重编译分发表。

---

## 4. 已踩过的坑（务必注意）

1. **PyQt6 槽函数异常静默闪退**：
   - 在 PyQt6 中，Qt 信号触发的 Python 槽函数如果抛出未捕获异常，可能直接触发 C++ `qFatal/abort` 导致进程无报错退出（exit code 1）。
   - **典型案例**：`QTabWidget.addTab()` 会立即发射 `currentChanged(0)`；因此 `self._tabs.currentChanged.connect(...)` **必须**放在所有 Tab 构建完成之后！
2. **暗房侧边栏水平溢出裁剪**：
   - 左侧/右侧面板的 `QScrollArea` 必须设置 `ScrollBarAlwaysOff` 水平滚动条；紧凑按钮设置 `min-width: 0px`，多行文字标签（如长文件夹路径）设置 `setWordWrap(True)` + `QSizePolicy.Policy.Ignored` 水平策略。
3. **测试结束前必须回收线程池**：
   - Windows 下在 `tempfile.TemporaryDirectory()` 退出前，务必等待 `win.engine._photo_pool.waitForDone()`、`win.engine._thumb_pool.waitForDone()`、`win._proxy_pool.waitForDone()`，否则后台线程读文件会引发 `PermissionError`。
4. **PyInstaller 在 Anaconda 环境体积膨胀**：
   - `build_exe.bat` 已显式 `--exclude-module` 排除 `scipy`/`pandas`/`matplotlib`/`skimage`/`pygame`/`torch` 等科学计算包；新增依赖后如果打包体积暴涨，优先检查 `build/PhotoCull/xref-PhotoCull.html` 并补加排除项。

---

## 5. 常见功能扩展速查（Extension Recipes）

### 5.1 新增一个内置可自定义快捷键
1. 在 `photocull/config.py` 的 `BUILTIN_SHORTCUTS` 列表追加 `ShortcutDef(action_id, label, category, default_primary, default_secondary, desc)`。
2. 在 `photocull/ui/main_window.py` 的 `_rebuild_shortcut_map()` 的 `action_handlers` 字典注册对应回调。
3. 设置窗口（`SettingsDialog`）和冲突检测会自动读取 `BUILTIN_SHORTCUTS`，无需改 UI 代码。

### 5.2 新增一个调色参数（例如“色差校正”或“分离色调”）
1. 在 `photocull/edit_models.py` 的 `EditParams` 中增加字段（带默认值 `0.0`），并在 `is_identity()`、`from_dict()`、`apply_selected_from()` 中补齐对应项。
2. 在 `photocull/develop_engine.py` 的 `render_develop_pipeline()` 中实现向量化/LUT 像素处理。
3. 在 `photocull/ui/develop_panel.py` 中添加一个 `ParamSlider` 并接入 `_basic_sliders`（自动完成双向同步、双击归零、实时/提交渲染与数据库持久化）。
4. 在 `tests/test_core.py` 补充数值与序列化断言。

### 5.3 支持更多相机 RAW 格式（如佳能 `.cr3`/`.cr2`、索尼 `.arw`、富士 `.raf`、通用 `.dng`）
- `rawpy` 原生已支持绝大多数主流相机 RAW！只需：
  1. 在 `photocull/models.py` 的 `SUPPORTED_RAW_EXTS` 中加入后缀集合（如 `{".nef", ".cr3", ".cr2", ".arw", ".raf", ".dng"}`）；
  2. 更新 `PhotoItem.format_badge`（例如 `self.ext.lstrip(".").upper()`）；
  3. 更新 `folder_filter_panel.py` 的格式筛选芯片文本（如将 `NEF` 改为 `RAW`）。

### 5.4 新增一种非 AI 蒙版类型
1. 在 `photocull/edit_models.py` 的 `MaskLayer` 添加几何/属性字段及 `from_dict` 解析。
2. 在 `photocull/develop_engine.py` 的 `compute_mask_alpha()` 添加该 `kind` 的 float32 `[0..1]` alpha 计算逻辑。
3. 在 `photocull/ui/develop_panel.py` 添加创建按钮与 `_mask_props_stack` 专属参数页；若需要画布交互手柄，在 `photocull/ui/image_canvas.py` 的 `_paint_mask_handles()` 与鼠标事件中添加交互分支。

---

## 6. 开发、测试与发版标准流程

### 运行自动化测试
```powershell
# 无头快速测试（CI / 快速回归）
python tests/test_core.py

# Windows 真实字体渲染测试（同时生成界面截图供视觉检查）
$env:QT_QPA_PLATFORM="windows"
python tests/test_core.py
```

### 打包独立单文件 EXE 并冒烟验证
```powershell
.\build_exe.bat
# 输出文件：dist\PhotoCull.exe（约 110 MB）
```

### 发版规范
1. 修改 `photocull/__init__.py` 中的 `__version__`。
2. 更新 `README.md` 版本徽章、功能说明与更新日志。
3. 运行 `python tests/test_core.py` 确保全部测试通过。
4. 运行 `.\build_exe.bat` 重新打包并对 `dist\PhotoCull.exe` 做启动验证。
5. 提交代码并推送版本标签：
   ```powershell
   git add .
   git commit -m "feat(vX.Y.Z): ..."
   git tag -a vX.Y.Z -m "PhotoCull vX.Y.Z"
   git push origin main
   git push origin vX.Y.Z
   ```

---

## 7. 后续可迭代方向（Backlog 建议）

- **更多 RAW 格式支持**：扩展 `.cr3` / `.cr2` / `.arw` / `.raf` / `.dng` / `.orf` / `.rw2` 及 `.webp` / `.tiff`。
- **双图 / 多图并排对比选片（Compare View）**：同步缩放平移两张相似连拍照片，方便挑对焦最实的一张。
- **对焦峰值 / 清晰度评估辅助**：辅助快速筛选连拍中合焦最锐利的照片。
- **高级色彩工具**：色彩分级（阴影/中间调/高光三色轮）、相机校准三原色、`.cube` 3D LUT 导入与套用。
- **镜头校正**：集成 `lensfun` 畸变/暗角/色差校正。
- **CI/CD 自动构建**：配置 GitHub Actions（`windows-latest`），打 `v*` 标签时自动跑单测、打包 `PhotoCull.exe` 并发布到 GitHub Releases。

---

如有业务需求确认、功能规划或交接疑问，请联系项目负责人：**QQ `1004874101`**。
