"""Domain data models, typed conflict records and atomic file helpers."""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, TypedDict


class ConflictRef(TypedDict):
    id: str
    name: str
    category: str
    active: bool
    crc: int | None
    size: int
    external: bool


class ConflictRecord(TypedDict):
    path: str
    category: str
    mods: list[ConflictRef]
    active_conflict: bool
    identical: bool
    winner: str | None
    winner_id: str | None


class ConflictResult(TypedDict):
    conflicts: list[ConflictRecord]
    per_mod: dict[str, int]
    summary: dict[str, int]
    total: int
    active_total: int
    involved_mods: int


def now_iso() -> str:
    """Local ISO timestamp with second precision (existing metadata format)."""
    return datetime.now().isoformat(timespec="seconds")


def _atomic_temp_path(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    os.close(fd)
    return Path(tmp_name)


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write bytes to a sibling temp file, fsync it and atomically replace path."""
    path = Path(path)
    tmp = _atomic_temp_path(path)
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def atomic_write_text(path: Path, text: str, encoding: str = "utf-8") -> None:
    atomic_write_bytes(Path(path), text.encode(encoding))


def atomic_write_json(path: Path, data: Any) -> None:
    payload = json.dumps(data, ensure_ascii=False, indent=2)
    atomic_write_text(path, payload, encoding="utf-8")


def atomic_copy2(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
    """Copy src to dst via sibling temp + os.replace so dst is never half-written."""
    src_p = Path(src)
    dst_p = Path(dst)
    tmp = _atomic_temp_path(dst_p)
    try:
        shutil.copy2(src_p, tmp)
        os.replace(tmp, dst_p)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _norm_abs(p: str | os.PathLike[str]) -> str:
    return os.path.normcase(os.path.abspath(os.fspath(p)))


def slugify(name: str) -> str:
    s = re.sub(r"[^\w.\-]+", "_", name, flags=re.UNICODE).strip("._")
    return (s or "mod")[:48]


@dataclass
class ModItem:
    id: str
    category: str
    name: str
    repo_dir: Path
    meta: dict[str, Any]

    @property
    def payload_dir(self) -> Path:
        return self.repo_dir / "payload"

    @property
    def files(self) -> list[str]:
        return list(self.meta.get("files") or [])

    @property
    def size(self) -> int:
        return int(self.meta.get("size") or 0)

    @property
    def filename(self) -> str:
        return str(self.meta.get("filename") or (self.files[0] if self.files else ""))

    @property
    def title(self) -> str:
        ai = self.meta.get("addoninfo") or {}
        return str(ai.get("title") or self.name)

    @property
    def author(self) -> str:
        ai = self.meta.get("addoninfo") or {}
        return str(ai.get("author") or "")

    @property
    def description(self) -> str:
        ai = self.meta.get("addoninfo") or {}
        return str(ai.get("description") or "")

    @property
    def version(self) -> str:
        ai = self.meta.get("addoninfo") or {}
        return str(ai.get("version") or "")

    @property
    def cat_path(self) -> list[str]:
        cp = self.meta.get("cat_path")
        if isinstance(cp, list) and cp:
            return [str(x) for x in cp if str(x)]
        tag = str(self.meta.get("tag") or "未分类")
        sub = self.meta.get("subgroup") or ""
        parts = [tag] + [p for p in str(sub).split("/") if p] if sub else [tag]
        return parts

    @property
    def category_path_str(self) -> str:
        return "/".join(self.cat_path)

    @property
    def tag(self) -> str:
        return self.cat_path[0]

    @property
    def subgroup(self) -> str:
        return "/".join(self.cat_path[1:])
