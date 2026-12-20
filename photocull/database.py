"""SQLite metadata store for photo ratings & favorites, plus Adobe XMP sidecar export."""

from __future__ import annotations

import contextlib
import os
import re
import sqlite3
import time
from pathlib import Path
from typing import Dict, Iterable, Iterator, Optional, Set, Tuple

from .config import DB_PATH
from .edit_models import EditParams


XMP_TEMPLATE = """<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/" x:xmptk="PhotoCull 1.0">
 <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <rdf:Description rdf:about=""
    xmlns:xmp="http://ns.adobe.com/xap/1.0/"
    xmp:Rating="{rating}"{label_attr}/>
 </rdf:RDF>
</x:xmpmeta>
<?xpacket end="w"?>
"""


def normalize_path(path: str) -> str:
    """Normalize Windows/POSIX file paths for reliable DB lookup."""
    return os.path.normcase(os.path.abspath(path))


class MetadataDB:
    """Thread-safe SQLite database storing ratings and favorites keyed by normalized path."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = db_path or DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextlib.contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS photo_meta (
                    path_key TEXT PRIMARY KEY,
                    original_path TEXT NOT NULL,
                    rating INTEGER NOT NULL DEFAULT 0,
                    favorite INTEGER NOT NULL DEFAULT 0,
                    updated_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS photo_edits (
                    path_key TEXT PRIMARY KEY,
                    original_path TEXT NOT NULL,
                    edit_json TEXT NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS user_presets (
                    name TEXT PRIMARY KEY,
                    edit_json TEXT NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
            conn.commit()

    def get(self, file_path: str) -> Tuple[int, bool]:
        key = normalize_path(file_path)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT rating, favorite FROM photo_meta WHERE path_key = ?", (key,)
            ).fetchone()
        if row:
            return int(row[0]), bool(row[1])
        return 0, False

    def get_bulk(self, file_paths: Iterable[str]) -> Dict[str, Tuple[int, bool]]:
        keys = [normalize_path(p) for p in file_paths]
        if not keys:
            return {}
        result: Dict[str, Tuple[int, bool]] = {}
        with self._connect() as conn:
            # Query in chunks to stay below SQLite variable limit
            chunk_size = 500
            for i in range(0, len(keys), chunk_size):
                chunk = keys[i : i + chunk_size]
                placeholders = ",".join("?" for _ in chunk)
                rows = conn.execute(
                    f"SELECT path_key, rating, favorite FROM photo_meta WHERE path_key IN ({placeholders})",
                    chunk,
                ).fetchall()
                for k, r, f in rows:
                    result[k] = (int(r), bool(f))
        return result

    def set_meta(self, file_path: str, rating: int, favorite: bool) -> None:
        rating = max(0, min(5, int(rating)))
        key = normalize_path(file_path)
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO photo_meta (path_key, original_path, rating, favorite, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(path_key) DO UPDATE SET
                    original_path = excluded.original_path,
                    rating = excluded.rating,
                    favorite = excluded.favorite,
                    updated_at = excluded.updated_at
                """,
                (key, os.path.abspath(file_path), rating, 1 if favorite else 0, now),
            )
            conn.commit()

    def rename_path(self, old_path: str, new_path: str) -> None:
        """Preserve rating, favorite, and non-destructive edits when a file is moved."""
        old_key = normalize_path(old_path)
        new_key = normalize_path(new_path)
        if old_key == new_key:
            return
        now = time.time()
        abs_new = os.path.abspath(new_path)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT rating, favorite FROM photo_meta WHERE path_key = ?", (old_key,)
            ).fetchone()
            if row:
                conn.execute(
                    """
                    INSERT INTO photo_meta (path_key, original_path, rating, favorite, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(path_key) DO UPDATE SET
                        original_path = excluded.original_path,
                        rating = excluded.rating,
                        favorite = excluded.favorite,
                        updated_at = excluded.updated_at
                    """,
                    (new_key, abs_new, int(row[0]), int(row[1]), now),
                )
                conn.execute("DELETE FROM photo_meta WHERE path_key = ?", (old_key,))

            erow = conn.execute(
                "SELECT edit_json FROM photo_edits WHERE path_key = ?", (old_key,)
            ).fetchone()
            if erow:
                conn.execute(
                    """
                    INSERT INTO photo_edits (path_key, original_path, edit_json, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(path_key) DO UPDATE SET
                        original_path = excluded.original_path,
                        edit_json = excluded.edit_json,
                        updated_at = excluded.updated_at
                    """,
                    (new_key, abs_new, str(erow[0]), now),
                )
                conn.execute("DELETE FROM photo_edits WHERE path_key = ?", (old_key,))
            conn.commit()

    def copy_meta(self, src_path: str, dst_path: str) -> None:
        """Copy rating, favorite, and edits to the copied destination file in DB."""
        rating, fav = self.get(src_path)
        if rating > 0 or fav:
            self.set_meta(dst_path, rating, fav)
        ep = self.get_edit(src_path)
        if ep is not None and not ep.is_identity():
            self.set_edit(dst_path, ep)

    # ---- Non-destructive Edit Params ----
    def get_edit(self, file_path: str) -> Optional[EditParams]:
        key = normalize_path(file_path)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT edit_json FROM photo_edits WHERE path_key = ?", (key,)
            ).fetchone()
        if row:
            return EditParams.from_json(str(row[0]))
        return None

    def get_edited_keys_bulk(self, file_paths: Iterable[str]) -> Set[str]:
        keys = [normalize_path(p) for p in file_paths]
        if not keys:
            return set()
        found: Set[str] = set()
        with self._connect() as conn:
            chunk_size = 500
            for i in range(0, len(keys), chunk_size):
                chunk = keys[i : i + chunk_size]
                placeholders = ",".join("?" for _ in chunk)
                rows = conn.execute(
                    f"SELECT path_key FROM photo_edits WHERE path_key IN ({placeholders})",
                    chunk,
                ).fetchall()
                for (k,) in rows:
                    found.add(str(k))
        return found

    def set_edit(self, file_path: str, params: EditParams) -> None:
        key = normalize_path(file_path)
        with self._connect() as conn:
            if params.is_identity():
                conn.execute("DELETE FROM photo_edits WHERE path_key = ?", (key,))
            else:
                conn.execute(
                    """
                    INSERT INTO photo_edits (path_key, original_path, edit_json, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(path_key) DO UPDATE SET
                        original_path = excluded.original_path,
                        edit_json = excluded.edit_json,
                        updated_at = excluded.updated_at
                    """,
                    (key, os.path.abspath(file_path), params.to_json(), time.time()),
                )
            conn.commit()

    # ---- User Presets ----
    def list_presets(self) -> Dict[str, EditParams]:
        out: Dict[str, EditParams] = {}
        with self._connect() as conn:
            rows = conn.execute("SELECT name, edit_json FROM user_presets ORDER BY name ASC").fetchall()
        for name, raw in rows:
            out[str(name)] = EditParams.from_json(str(raw))
        return out

    def save_preset(self, name: str, params: EditParams) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO user_presets (name, edit_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    edit_json = excluded.edit_json,
                    updated_at = excluded.updated_at
                """,
                (name.strip(), params.to_json(), time.time()),
            )
            conn.commit()

    def delete_preset(self, name: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM user_presets WHERE name = ?", (name,))
            conn.commit()


def xmp_path_for(photo_path: str) -> Path:
    """Adobe Lightroom / Bridge standard sidecar path (same stem + .xmp)."""
    return Path(photo_path).with_suffix(".xmp")


def write_xmp_sidecar(
    photo_path: str, rating: int, favorite: bool, edits: Optional[EditParams] = None
) -> Path:
    """Write or update Adobe-compatible XMP sidecar file (rating, label, and optional CRS develop tags)."""
    xmp_file = xmp_path_for(photo_path)
    rating = max(0, min(5, int(rating)))
    label_val = "Red" if favorite else ""

    crs_attrs: Dict[str, str] = {}
    if edits is not None and not edits.is_identity():
        crs_attrs = {
            "crs:HasSettings": "True",
            "crs:Exposure2012": f"{edits.exposure:+.2f}",
            "crs:Contrast2012": str(int(round(edits.contrast))),
            "crs:Highlights2012": str(int(round(edits.highlights))),
            "crs:Shadows2012": str(int(round(edits.shadows))),
            "crs:Whites2012": str(int(round(edits.whites))),
            "crs:Blacks2012": str(int(round(edits.blacks))),
            "crs:Clarity2012": str(int(round(edits.clarity))),
            "crs:Dehaze": str(int(round(edits.dehaze))),
            "crs:Vibrance": str(int(round(edits.vibrance))),
            "crs:Saturation": str(int(round(edits.saturation))),
            "crs:Sharpness": str(int(round(edits.sharpen))),
        }

    if xmp_file.exists():
        try:
            content = xmp_file.read_text(encoding="utf-8", errors="ignore")
            if re.search(r'xmp:Rating="[^"]*"', content):
                content = re.sub(r'xmp:Rating="[^"]*"', f'xmp:Rating="{rating}"', content, count=1)
            elif "<rdf:Description" in content:
                content = content.replace(
                    "<rdf:Description", f'<rdf:Description xmp:Rating="{rating}"', 1
                )

            if label_val:
                if re.search(r'xmp:Label="[^"]*"', content):
                    content = re.sub(
                        r'xmp:Label="[^"]*"', f'xmp:Label="{label_val}"', content, count=1
                    )
                elif "<rdf:Description" in content:
                    content = content.replace(
                        "<rdf:Description", f'<rdf:Description xmp:Label="{label_val}"', 1
                    )
            else:
                content = re.sub(r'\s*xmp:Label="[^"]*"', "", content)

            if crs_attrs and "<rdf:Description" in content:
                if 'xmlns:crs=' not in content:
                    content = content.replace(
                        "<rdf:Description",
                        '<rdf:Description xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/"',
                        1,
                    )
                for k, v in crs_attrs.items():
                    pat = rf'{re.escape(k)}="[^"]*"'
                    if re.search(pat, content):
                        content = re.sub(pat, f'{k}="{v}"', content, count=1)
                    else:
                        content = content.replace("<rdf:Description", f'<rdf:Description {k}="{v}"', 1)

            xmp_file.write_text(content, encoding="utf-8")
            return xmp_file
        except Exception:
            pass

    extra_lines = []
    if label_val:
        extra_lines.append(f'    xmp:Label="{label_val}"')
    if crs_attrs:
        extra_lines.append('    xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/"')
        for k, v in crs_attrs.items():
            extra_lines.append(f'    {k}="{v}"')
    label_attr = ("\n" + "\n".join(extra_lines)) if extra_lines else ""
    xmp_text = XMP_TEMPLATE.format(rating=rating, label_attr=label_attr)
    xmp_file.write_text(xmp_text, encoding="utf-8")
    return xmp_file
