"""Application configuration, customizable shortcuts, and target folder slots."""

from __future__ import annotations

import json
import sys
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional


if getattr(sys, "frozen", False):
    APP_ROOT = Path(sys.executable).resolve().parent
else:
    APP_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = APP_ROOT / "data"
CONFIG_PATH = DATA_DIR / "config.json"
DB_PATH = DATA_DIR / "photocull.db"


@dataclass
class ShortcutDef:
    """Metadata for a built-in customizable shortcut action."""

    action_id: str
    label: str
    category: str
    default_primary: str
    default_secondary: str = ""
    description: str = ""


BUILTIN_SHORTCUTS: List[ShortcutDef] = [
    # 浏览导航
    ShortcutDef("nav_next", "下一张照片", "浏览导航", "Right", "D", "切换到下一张照片"),
    ShortcutDef("nav_prev", "上一张照片", "浏览导航", "Left", "A", "切换到上一张照片"),
    ShortcutDef("nav_first", "跳到第一张", "浏览导航", "Home", "", "跳转到当前列表第一张"),
    ShortcutDef("nav_last", "跳到最后一张", "浏览导航", "End", "", "跳转到当前列表最后一张"),
    # 视图控制
    ShortcutDef("view_zoom_toggle", "切换 100% / 适应窗口", "视图控制", "Z", "Space", "在 1:1 像素放大和适应窗口间切换"),
    ShortcutDef("view_zoom_in", "放大视图", "视图控制", "=", "", "放大当前照片"),
    ShortcutDef("view_zoom_out", "缩小视图", "视图控制", "-", "", "缩小当前照片"),
    ShortcutDef("view_rotate_cw", "顺时针旋转预览 90°", "视图控制", "R", "", "临时旋转视图（不修改原文件）"),
    ShortcutDef("view_rotate_ccw", "逆时针旋转预览 90°", "视图控制", "Shift+R", "", "逆时针旋转视图"),
    ShortcutDef("view_grid_toggle", "切换单图 / 网格视图", "视图控制", "G", "", "在大图精看与网格缩略图间切换"),
    ShortcutDef("view_hud_toggle", "显示/隐藏参数浮层", "视图控制", "I", "", "在画布上显示或隐藏曝光参数 HUD"),
    ShortcutDef("view_clipping_toggle", "高光/阴影溢出提示", "视图控制", "H", "", "高亮显示过曝(红)与欠曝(蓝)区域"),
    ShortcutDef("view_raw_decode_toggle", "切换 NEF 极速预览/精细解码", "视图控制", "Shift+D", "", "切换内嵌预览与 LibRaw 全量解码"),
    ShortcutDef("view_fullscreen", "切换全屏模式", "视图控制", "F11", "", "进入或退出全屏看图"),
    # 打分与收藏
    ShortcutDef("rate_1", "打分：1 星 ★", "打分与收藏", "1", "", "将当前照片评为 1 星"),
    ShortcutDef("rate_2", "打分：2 星 ★★", "打分与收藏", "2", "", "将当前照片评为 2 星"),
    ShortcutDef("rate_3", "打分：3 星 ★★★", "打分与收藏", "3", "", "将当前照片评为 3 星"),
    ShortcutDef("rate_4", "打分：4 星 ★★★★", "打分与收藏", "4", "", "将当前照片评为 4 星"),
    ShortcutDef("rate_5", "打分：5 星 ★★★★★", "打分与收藏", "5", "", "将当前照片评为 5 星"),
    ShortcutDef("rate_0", "清除星级（0 星）", "打分与收藏", "0", "`", "清除当前照片星级"),
    ShortcutDef("toggle_favorite", "切换收藏状态 ♥", "打分与收藏", "F", "P", "收藏或取消收藏当前照片"),
    # 快捷操作与模式
    ShortcutDef("toggle_transfer_mode", "切换全局复制/移动模式", "分拣与操作", "M", "", "在全局模式切换下，切换复制与移动"),
    ShortcutDef("toggle_raw_jpg_pair", "切换 RAW+JPG 配对联动", "分拣与操作", "Shift+P", "", "开启或关闭同名 NEF+JPG 同步处理"),
    ShortcutDef("undo_action", "撤销上一步操作", "分拣与操作", "Ctrl+Z", "", "撤销最近一次移动、复制、打分或收藏"),
    ShortcutDef("open_settings", "打开设置窗口", "分拣与操作", "Ctrl+,", "", "打开快捷键与偏好设置"),
    ShortcutDef("reveal_in_explorer", "在资源管理器中定位", "分拣与操作", "Ctrl+E", "", "打开当前照片所在系统文件夹并选中"),
    # 调色与蒙版
    ShortcutDef("toggle_develop_panel", "切换 信息分拣 / 调色蒙版 面板", "调色与蒙版", "E", "", "快速进入或退出 Lightroom 风格调色面板"),
    ShortcutDef("toggle_before_after", "切换 原图 / 修后对比", "调色与蒙版", "\\", "", "一键对比原图与调色后效果"),
    ShortcutDef("toggle_split_compare", "切换 左右分屏对比", "调色与蒙版", "Shift+\\", "", "左右拖动分界线实时对比原图与修后"),
    ShortcutDef("toggle_mask_overlay", "显示/隐藏蒙版红色范围", "调色与蒙版", "O", "", "在画布上高亮显示当前选中蒙版的作用区域"),
    ShortcutDef("copy_edits", "一键复制当前全部调色参数", "调色与蒙版", "Ctrl+Shift+C", "", "立即复制当前照片的全部曝光、色彩、曲线、HSL、蒙版与裁剪参数"),
    ShortcutDef("copy_edits_selective", "选择性复制调色参数...", "调色与蒙版", "Ctrl+Alt+C", "", "打开对话框勾选要复制的调整类别（如不含裁剪）"),
    ShortcutDef("paste_edits", "粘贴调色参数到当前照片", "调色与蒙版", "Ctrl+Shift+V", "", "将已复制的调色参数应用到当前照片"),
    ShortcutDef("batch_apply_edits", "应用参数到其他照片（批量）", "调色与蒙版", "Ctrl+Alt+V", "", "打开对话框选择多张照片一键应用调色参数"),
    ShortcutDef("export_photo", "导出修后成片", "调色与蒙版", "Ctrl+Shift+E", "", "打开全分辨率成片导出对话框"),
]


@dataclass
class TargetFolderSlot:
    """A configured destination folder slot for quick copy/move."""

    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    name: str = "目标文件夹"
    path: str = ""
    enabled: bool = True
    action: str = "copy"          # "copy" or "move" (used in per_slot mode)
    shortcut: str = ""            # Primary shortcut (used in global_mode & per_slot mode)
    copy_shortcut: str = ""       # Dedicated copy shortcut (used in dual_key mode)
    move_shortcut: str = ""       # Dedicated move shortcut (used in dual_key mode)


def default_shortcuts_map() -> Dict[str, Dict[str, str]]:
    return {
        s.action_id: {
            "primary": s.default_primary,
            "secondary": s.default_secondary,
        }
        for s in BUILTIN_SHORTCUTS
    }


def default_target_slots() -> List[TargetFolderSlot]:
    return [
        TargetFolderSlot(
            id="slot1",
            name="精选修图",
            path="",
            enabled=True,
            action="copy",
            shortcut="Ctrl+1",
            copy_shortcut="Ctrl+1",
            move_shortcut="Alt+1",
        ),
        TargetFolderSlot(
            id="slot2",
            name="初选保留",
            path="",
            enabled=True,
            action="copy",
            shortcut="Ctrl+2",
            copy_shortcut="Ctrl+2",
            move_shortcut="Alt+2",
        ),
        TargetFolderSlot(
            id="slot3",
            name="待删废片",
            path="",
            enabled=True,
            action="move",
            shortcut="Ctrl+3",
            copy_shortcut="Ctrl+3",
            move_shortcut="Alt+3",
        ),
    ]


@dataclass
class AppConfig:
    """Persistent user configuration."""

    # Shortcuts: action_id -> {"primary": "Right", "secondary": "D"}
    shortcuts: Dict[str, Dict[str, str]] = field(default_factory=default_shortcuts_map)

    # Target folder slots for quick copy / move
    target_slots: List[TargetFolderSlot] = field(default_factory=default_target_slots)

    # How target folder shortcuts work:
    # "global_mode": each slot uses `shortcut`, action decided by `global_transfer_action`
    # "per_slot":    each slot uses `shortcut`, action decided by `slot.action`
    # "dual_key":    each slot uses `copy_shortcut` (copy) and `move_shortcut` (move)
    slot_usage_mode: str = "global_mode"
    global_transfer_action: str = "copy"  # "copy" or "move"

    # Workflow preferences
    pair_raw_jpg: bool = True
    auto_sync_xmp: bool = False
    auto_advance_on_rate: bool = False
    auto_advance_on_copy: bool = False
    include_subfolders: bool = False
    conflict_policy: str = "rename"       # "rename", "skip", "overwrite"
    nef_full_decode: bool = False         # False = fast embedded JPEG, True = full rawpy decode
    show_hud_overlay: bool = True
    show_clipping_overlay: bool = False
    histogram_mode: str = "rgb"           # "rgb", "luma", "parade"
    filmstrip_visible: bool = True

    # Persisted session folders
    opened_folders: List[str] = field(default_factory=list)

    def get_shortcut(self, action_id: str) -> tuple[str, str]:
        entry = self.shortcuts.get(action_id, {})
        return entry.get("primary", ""), entry.get("secondary", "")

    def set_shortcut(self, action_id: str, primary: str, secondary: str = "") -> None:
        self.shortcuts[action_id] = {"primary": primary.strip(), "secondary": secondary.strip()}

    def reset_shortcuts(self) -> None:
        self.shortcuts = default_shortcuts_map()

    def to_dict(self) -> dict:
        d = asdict(self)
        return d

    @classmethod
    def from_dict(cls, data: dict) -> "AppConfig":
        cfg = cls()
        # Merge shortcuts carefully so newly added actions still get defaults
        saved_shortcuts = data.get("shortcuts", {})
        merged_shortcuts = default_shortcuts_map()
        for aid, val in saved_shortcuts.items():
            if isinstance(val, dict):
                merged_shortcuts[aid] = {
                    "primary": str(val.get("primary", "")),
                    "secondary": str(val.get("secondary", "")),
                }
        cfg.shortcuts = merged_shortcuts

        # Target slots
        if "target_slots" in data and isinstance(data["target_slots"], list):
            slots: List[TargetFolderSlot] = []
            for raw_slot in data["target_slots"]:
                if isinstance(raw_slot, dict):
                    slots.append(
                        TargetFolderSlot(
                            id=str(raw_slot.get("id") or uuid.uuid4().hex[:8]),
                            name=str(raw_slot.get("name", "目标文件夹")),
                            path=str(raw_slot.get("path", "")),
                            enabled=bool(raw_slot.get("enabled", True)),
                            action=str(raw_slot.get("action", "copy"))
                            if raw_slot.get("action") in ("copy", "move")
                            else "copy",
                            shortcut=str(raw_slot.get("shortcut", "")),
                            copy_shortcut=str(raw_slot.get("copy_shortcut", "")),
                            move_shortcut=str(raw_slot.get("move_shortcut", "")),
                        )
                    )
            cfg.target_slots = slots

        # Simple scalar fields
        for attr in (
            "slot_usage_mode",
            "global_transfer_action",
            "pair_raw_jpg",
            "auto_sync_xmp",
            "auto_advance_on_rate",
            "auto_advance_on_copy",
            "include_subfolders",
            "conflict_policy",
            "nef_full_decode",
            "show_hud_overlay",
            "show_clipping_overlay",
            "histogram_mode",
            "filmstrip_visible",
            "opened_folders",
        ):
            if attr in data:
                setattr(cfg, attr, data[attr])

        if cfg.slot_usage_mode not in ("global_mode", "per_slot", "dual_key"):
            cfg.slot_usage_mode = "global_mode"
        if cfg.global_transfer_action not in ("copy", "move"):
            cfg.global_transfer_action = "copy"
        if cfg.conflict_policy not in ("rename", "skip", "overwrite"):
            cfg.conflict_policy = "rename"
        if cfg.histogram_mode not in ("rgb", "luma", "parade"):
            cfg.histogram_mode = "rgb"
        return cfg

    def save(self, path: Optional[Path] = None) -> None:
        target = path or CONFIG_PATH
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(target)

    @classmethod
    def load(cls, path: Optional[Path] = None) -> "AppConfig":
        target = path or CONFIG_PATH
        if not target.exists():
            cfg = cls()
            cfg.save(target)
            return cfg
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            return cls.from_dict(data)
        except Exception:
            return cls()
