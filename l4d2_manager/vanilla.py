"""Vanilla L4D2 asset index across update/DLC/base VPKs and loose media/sound."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Optional

from .models import atomic_write_text
from .vpk import VPK, VPKError, normalize_path

VANILLA_ORDER = [
    ("update", "update/pak01_dir.vpk"),
    ("dlc3", "left4dead2_dlc3/pak01_dir.vpk"),
    ("dlc2", "left4dead2_dlc2/pak01_dir.vpk"),
    ("dlc1", "left4dead2_dlc1/pak01_dir.vpk"),
    ("base", "left4dead2/pak01_dir.vpk"),
]
LOOSE_DIRS = [("media/", "media"), ("sound/", "sound")]


class VanillaIndexError(Exception):
    pass


class VanillaIndex:
    """Index of original game assets with real mount priority.

    Priority: update > dlc3 > dlc2 > dlc1 > base; loose media/sound beat VPKs.
    Multi-part VPK extraction reads entry_offset from pak01_NNN.vpk and prepends
    preload bytes from the directory entry (handled by VPK.read_entry).
    """

    def __init__(self, game_root: str | os.PathLike, cache_path: Optional[str | os.PathLike] = None):
        self.game_root = Path(game_root)
        self.cache_path = Path(cache_path) if cache_path else None
        self.sources: list[dict] = []
        self.files: dict[str, tuple[int, int]] = {}  # lower path -> (source_idx, size)
        self.built_at = ""
        self._vpk_cache: dict[int, VPK] = {}
        self._loaded_from_cache = False

    # ------------------------------------------------------------- build/load
    @classmethod
    def load_or_build(
        cls,
        game_root: str | os.PathLike,
        cache_path: str | os.PathLike,
        force: bool = False,
    ) -> "VanillaIndex":
        idx = cls(game_root, cache_path)
        if not force and idx.load_cache():
            return idx
        idx.build()
        idx.save_cache()
        return idx

    def _source_defs(self) -> list[dict]:
        game_dir = self.game_root
        game_base = game_dir.parent
        defs: list[dict] = []
        for label, rel in VANILLA_ORDER:
            p = game_base / rel
            if p.is_file():
                st = p.stat()
                defs.append({
                    "id": len(defs),
                    "label": label,
                    "kind": "vpk",
                    "path": str(p),
                    "mtime_ns": st.st_mtime_ns,
                    "size": st.st_size,
                })
        for label, sub in LOOSE_DIRS:
            d = game_dir / sub
            if d.is_dir():
                st = d.stat()
                defs.append({
                    "id": len(defs),
                    "label": label,
                    "kind": "loose",
                    "path": str(d),
                    "mtime_ns": st.st_mtime_ns,
                    "size": 0,
                })
        return defs

    def _cache_valid(self) -> bool:
        if not self.cache_path or not self.cache_path.is_file():
            return False
        try:
            raw = json.loads(self.cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        if raw.get("version") != 1:
            return False
        if not raw.get("game_root") or os.path.normcase(os.path.abspath(raw["game_root"])) != os.path.normcase(os.path.abspath(self.game_root)):
            return False
        defs = self._source_defs()
        cached_sources = raw.get("sources") or []
        if len(defs) != len(cached_sources):
            # new/removed VPK/DLC or loose dir
            return False
        for a, b in zip(defs, cached_sources):
            if a["kind"] != b.get("kind") or a["label"] != b.get("label"):
                return False
            if os.path.normcase(os.path.abspath(a["path"])) != os.path.normcase(os.path.abspath(b.get("path", ""))):
                return False
            if a.get("size") != b.get("size") or a.get("mtime_ns") != b.get("mtime_ns"):
                return False
        return True

    def load_cache(self) -> bool:
        if not self._cache_valid():
            return False
        try:
            raw = json.loads(self.cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        self.sources = raw["sources"]
        self.built_at = raw.get("built_at", "")
        self.files = {k: (int(v[0]), int(v[1])) for k, v in (raw.get("files") or {}).items()}
        self._vpk_cache = {}
        self._loaded_from_cache = True
        return True

    def save_cache(self) -> None:
        if not self.cache_path:
            return
        data = {
            "version": 1,
            "game_root": str(self.game_root),
            "built_at": self.built_at,
            "sources": self.sources,
            "files": {k: [v[0], v[1]] for k, v in self.files.items()},
        }
        atomic_write_text(
            self.cache_path,
            json.dumps(data, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )

    def build(self) -> None:
        self.sources = self._source_defs()
        self.files = {}
        self._vpk_cache = {}
        game_dir = self.game_root
        # VPKs from highest to lowest priority; first occurrence wins.
        for src in self.sources:
            if src["kind"] != "vpk":
                continue
            try:
                vpk = VPK(src["path"])
            except VPKError:
                continue
            self._vpk_cache[src["id"]] = vpk
            sid = src["id"]
            for e in vpk.entries:
                key = normalize_path(e.path).lower()
                if key not in self.files:
                    self.files[key] = (sid, e.size)
        # Loose media/sound directories override VPK entries (highest priority).
        for src in self.sources:
            if src["kind"] != "loose":
                continue
            root = Path(src["path"])
            sid = src["id"]
            for walk_root, _dirs, names in os.walk(root):
                for nm in names:
                    fp = Path(walk_root) / nm
                    try:
                        rel = fp.relative_to(game_dir).as_posix().lower()
                    except (OSError, ValueError):
                        continue
                    # Avoid a stat() per loose file (very slow on WSL /mnt drvfs);
                    # size is not needed for coverage and can be queried on demand.
                    self.files[rel] = (sid, 0)
        self.built_at = time.strftime("%Y-%m-%d %H:%M:%S")

    # ------------------------------------------------------------------ query
    def __len__(self) -> int:
        return len(self.files)

    def has(self, path: str) -> bool:
        return normalize_path(path).lower() in self.files

    def info(self, path: str) -> Optional[dict]:
        key = normalize_path(path).lower()
        v = self.files.get(key)
        if not v:
            return None
        sid, size = v
        src = self.sources[sid]
        return {"path": key, "size": size, "source": src["label"], "source_kind": src["kind"]}

    def get_source_label(self, path: str) -> str:
        rec = self.info(path)
        return rec["source"] if rec else ""

    def _get_vpk(self, sid: int) -> VPK:
        vpk = self._vpk_cache.get(sid)
        if vpk is None:
            src = self.sources[sid]
            vpk = VPK(src["path"])
            self._vpk_cache[sid] = vpk
        return vpk

    def read(self, path: str) -> bytes:
        """Return original bytes for a vanilla path (preload + external archive)."""
        key = normalize_path(path).lower()
        v = self.files.get(key)
        if not v:
            raise VanillaIndexError(f"原版索引中没有该文件: {path}")
        sid, _size = v
        src = self.sources[sid]
        if src["kind"] == "loose":
            fp = Path(src["path"]) / Path(key).relative_to(key.split("/", 1)[0])
            # src.path is game_root/media or game_root/sound; key starts with media/ or sound/
            first = key.split("/", 1)[0]
            fp = Path(src["path"]) / key[len(first) + 1:]
            return fp.read_bytes()
        vpk = self._get_vpk(sid)
        entry = vpk.find(key)
        if entry is None:
            raise VanillaIndexError(f"VPK {src['label']} 中找不到 {path}")
        return vpk.read_entry(entry)

    def keys(self):
        return self.files.keys()
