"""Safe photo copy/move operations with conflict handling, XMP companion support, and undo stack."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

from .database import MetadataDB, xmp_path_for


@dataclass
class TransferRecord:
    """Records a single physical file copy or move so it can be cleanly undone."""

    src_path: str
    dst_path: str
    action: str          # "copy" or "move"
    xmp_src: Optional[str] = None
    xmp_dst: Optional[str] = None


@dataclass
class UndoEntry:
    """Undoable user operation (transfer, rating/favorite, or develop edit)."""

    kind: str  # "transfer", "meta", "edit"
    description: str
    # For transfer:
    records: List[TransferRecord] = field(default_factory=list)
    # For meta:
    meta_changes: List[Tuple[str, int, bool, int, bool]] = field(default_factory=list)
    # For edit: (path, old_edit_json_or_empty, new_edit_json_or_empty)
    edit_changes: List[Tuple[str, str, str]] = field(default_factory=list)


def resolve_destination_path(dest_dir: Path, filename: str, conflict_policy: str) -> Optional[Path]:
    """Resolve target path according to conflict_policy: 'rename', 'skip', or 'overwrite'."""
    candidate = dest_dir / filename
    if not candidate.exists():
        return candidate

    if conflict_policy == "skip":
        return None
    if conflict_policy == "overwrite":
        return candidate

    # Default: auto-rename -> stem (1).ext
    stem = candidate.stem
    suffix = candidate.suffix
    idx = 1
    while True:
        alt = dest_dir / f"{stem} ({idx}){suffix}"
        if not alt.exists():
            return alt
        idx += 1


def execute_transfer(
    paths: List[str],
    dest_dir_str: str,
    action: str,
    conflict_policy: str,
    db: MetadataDB,
) -> Tuple[List[TransferRecord], List[str]]:
    """
    Copy or move one or more paths (e.g. standalone or paired NEF+JPG) into dest_dir_str.
    Also carries along existing .xmp sidecar if present.
    Returns (records, warnings).
    """
    if action not in ("copy", "move"):
        raise ValueError(f"Unsupported action: {action}")

    dest_dir = Path(dest_dir_str)
    dest_dir.mkdir(parents=True, exist_ok=True)

    records: List[TransferRecord] = []
    warnings: List[str] = []

    for src_str in paths:
        src = Path(src_str)
        if not src.exists():
            warnings.append(f"源文件不存在：{src.name}")
            continue

        # Check same directory no-op
        try:
            if src.parent.resolve() == dest_dir.resolve():
                warnings.append(f"{src.name} 已在目标文件夹中，已跳过")
                continue
        except Exception:
            pass

        dst = resolve_destination_path(dest_dir, src.name, conflict_policy)
        if dst is None:
            warnings.append(f"目标已存在，已跳过：{src.name}")
            continue

        if action == "copy":
            shutil.copy2(str(src), str(dst))
            db.copy_meta(str(src), str(dst))
        else:
            shutil.move(str(src), str(dst))
            db.rename_path(str(src), str(dst))

        # Carry along XMP sidecar if it exists
        xmp_src_str = None
        xmp_dst_str = None
        xmp_src = xmp_path_for(str(src))
        if xmp_src.exists():
            xmp_dst = dst.with_suffix(".xmp")
            try:
                if action == "copy":
                    shutil.copy2(str(xmp_src), str(xmp_dst))
                else:
                    shutil.move(str(xmp_src), str(xmp_dst))
                xmp_src_str = str(xmp_src)
                xmp_dst_str = str(xmp_dst)
            except Exception as exc:
                warnings.append(f"XMP 伴随文件处理失败：{exc}")

        records.append(
            TransferRecord(
                src_path=str(src),
                dst_path=str(dst),
                action=action,
                xmp_src=xmp_src_str,
                xmp_dst=xmp_dst_str,
            )
        )

    return records, warnings


def undo_transfer_records(records: List[TransferRecord], db: MetadataDB) -> Tuple[bool, str]:
    """Revert a list of TransferRecords."""
    if not records:
        return False, "没有可撤销的文件操作"

    errors: List[str] = []
    for rec in reversed(records):
        dst = Path(rec.dst_path)
        src = Path(rec.src_path)
        try:
            if rec.action == "move":
                if dst.exists():
                    src.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(dst), str(src))
                    db.rename_path(str(dst), str(src))
                else:
                    errors.append(f"无法找回已移动文件：{dst.name}")
                if rec.xmp_dst and rec.xmp_src and Path(rec.xmp_dst).exists():
                    shutil.move(rec.xmp_dst, rec.xmp_src)
            elif rec.action == "copy":
                if dst.exists():
                    os.remove(str(dst))
                if rec.xmp_dst and Path(rec.xmp_dst).exists():
                    os.remove(rec.xmp_dst)
        except Exception as exc:
            errors.append(f"{dst.name}: {exc}")

    if errors:
        return False, "；".join(errors)
    return True, "已撤销"
