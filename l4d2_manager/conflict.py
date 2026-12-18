"""Inverted-index asset conflict analysis across repository and external addons."""
from __future__ import annotations

import os
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any

from .classifier import classify_conflict
from .constants import CATEGORIES, CONFLICT_CATEGORY_ORDER
from .logging_utils import get_logger
from .models import ModItem
from .preview import parse_addoninfo_text
from .vdf import AddonList, VDFError
from .vpk import VPK, is_metadata_path, normalize_path

if TYPE_CHECKING:
    from .core import ModManager

logger = get_logger("conflict")


class ConflictAnalyzer:
    """Owns repo/external entry caches and computes the inverted index."""

    def __init__(self, manager: "ModManager") -> None:
        self.manager = manager
        self._entries_cache: dict[str, dict[str, tuple[int | None, int]]] | None = None
        self._external_cache: list[dict[str, Any]] | None = None
        self._entries_gen = 0
        self._external_gen = 0

    def invalidate_entries(self) -> None:
        self._entries_cache = None
        self._entries_gen += 1

    def invalidate_external(self) -> None:
        self._external_cache = None
        self._external_gen += 1

    def invalidate_all(self) -> None:
        self.invalidate_entries()
        self.invalidate_external()

    def _mod_entry_map(self, item: ModItem) -> dict[str, tuple[int | None, int]]:
        cached = self._entries_cache.get(item.id) if self._entries_cache else None
        if cached is not None:
            return cached
        entries: dict[str, tuple[int | None, int]] = {}
        if item.category == "addons":
            try:
                vpk = self.manager.get_vpk(item)
                for e in vpk.entries:
                    if is_metadata_path(e.path):
                        continue
                    key = normalize_path(e.path).lower()
                    entries[key] = (e.crc, e.size)
            except Exception as exc:
                logger.debug("索引 VPK 失败 %s: %s", item.id, exc)
                entries = {}
        elif item.category in ("media", "sound"):
            prefix = item.category + "/"

            def stat_one(rel: str) -> tuple[str, tuple[int | None, int]]:
                try:
                    size = (item.payload_dir / rel).stat().st_size
                except OSError:
                    size = 0
                return prefix + normalize_path(rel).lower(), (None, size)

            if len(item.files) <= 500:
                for rel in item.files:
                    k, v = stat_one(rel)
                    entries[k] = v
            else:
                workers = min(24, (os.cpu_count() or 4) * 2)
                with ThreadPoolExecutor(max_workers=workers) as ex:
                    for k, v in ex.map(stat_one, item.files):
                        entries[k] = v
        return entries

    def _scan_external_addons(self) -> list[dict[str, Any]]:
        if self._external_cache is not None:
            return self._external_cache
        generation = self._external_gen
        result: list[dict[str, Any]] = []
        g = self.manager.game_root
        if not g or not (g / "addons").is_dir():
            if generation == self._external_gen:
                self._external_cache = result
            return result
        addons_dir = g / "addons"
        managed_enabled_files: set[str] = set()
        for mid in self.manager.enabled_ids("addons"):
            it = self.manager.items.get(mid)
            if it:
                managed_enabled_files.add(it.filename.lower())
        try:
            al: AddonList | None = AddonList(str(g / "addonlist.txt"))
        except VDFError:
            al = None
        for f in sorted(addons_dir.rglob("*.vpk")):
            rel = f.relative_to(addons_dir).as_posix()
            # managed addon links live directly in addons/<filename>
            if "/" not in rel and rel.lower() in managed_enabled_files:
                continue
            if al is not None:
                st_val = al.state_of(rel)
                active = (st_val or "1").strip() == "1"
            else:
                active = True
            entries: dict[str, tuple[int | None, int]] = {}
            info: dict[str, str] = {}
            name = f.stem
            try:
                v = VPK(f)
                for e in v.entries:
                    if not is_metadata_path(e.path):
                        entries[normalize_path(e.path).lower()] = (e.crc, e.size)
                txt = v.read_metadata_text("addoninfo.txt")
                if txt:
                    parsed = parse_addoninfo_text(txt)
                    info = parsed
                    if parsed.get("title"):
                        name = parsed["title"]
            except Exception as exc:
                logger.debug("跳过外部 VPK %s: %s", f, exc)
                continue
            result.append({
                "id": f"external:{rel}",
                "category": "addons",
                "name": name,
                "rel": rel,
                "filename": f.name,
                "active": active,
                "external": True,
                "entries": entries,
                "addoninfo": info,
            })
        if generation == self._external_gen:
            self._external_cache = result
        return result

    def _ensure_indexes(self) -> dict[str, dict[str, tuple[int | None, int]]]:
        cached = self._entries_cache
        if cached is not None:
            return cached
        generation = self._entries_gen
        snapshot = list(self.manager.items.items())
        built = {mid: self._mod_entry_map(item) for mid, item in snapshot}
        if generation == self._entries_gen:
            self._entries_cache = built
        return built

    def _active_priority(self) -> dict[str, int]:
        prio: dict[str, int] = {}
        for c in CATEGORIES:
            for i, mid in enumerate(self.manager.enabled_ids(c)):
                prio[mid] = i
        return prio

    def analyze(self) -> dict[str, Any]:
        """Build inverted index over all repo mods + external addons."""
        entries_cache = self._ensure_indexes()
        refs: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for mid, item in self.manager.items.items():
            active = self.manager.is_enabled(mid)
            for key, (crc, size) in entries_cache[mid].items():
                refs[key].append({
                    "id": mid,
                    "name": item.title if item.category == "addons" else item.name,
                    "category": item.category,
                    "active": active,
                    "crc": crc,
                    "size": size,
                    "external": False,
                })
        for ext in self._scan_external_addons():
            for key, (crc, size) in ext["entries"].items():
                refs[key].append({
                    "id": ext["id"],
                    "name": ext["name"],
                    "category": "addons",
                    "active": ext["active"],
                    "crc": crc,
                    "size": size,
                    "external": True,
                })
        prio = self._active_priority()
        conflicts: list[dict[str, Any]] = []
        per_mod: dict[str, int] = defaultdict(int)
        summary: dict[str, int] = defaultdict(int)
        active_conflict_keys = 0
        for key, lst in refs.items():
            if len(lst) < 2:
                continue
            cat = classify_conflict(key)
            active = [r for r in lst if r["active"]]
            active_conflict = len(active) > 1
            winner: str | None = None
            winner_id: str | None = None
            if active_conflict:
                winner_ref = max(active, key=lambda r: prio.get(r["id"], -1))
                winner = winner_ref["name"]
                winner_id = winner_ref["id"]
            sigs = {(r["crc"], r["size"]) for r in lst}
            identical = len(sigs) == 1 and all(r["crc"] is not None or r["size"] is not None for r in lst)
            rec = {
                "path": key,
                "category": cat,
                "mods": sorted(lst, key=lambda r: (not r["active"], r["name"].lower())),
                "active_conflict": active_conflict,
                "identical": identical,
                "winner": winner,
                "winner_id": winner_id,
            }
            conflicts.append(rec)
            summary[cat] += 1
            if active_conflict:
                active_conflict_keys += 1
            for r in lst:
                if not r["external"]:
                    per_mod[r["id"]] += 1
        conflicts.sort(
            key=lambda c: (
                not c["active_conflict"],
                CONFLICT_CATEGORY_ORDER.index(c["category"])
                if c["category"] in CONFLICT_CATEGORY_ORDER else 99,
                c["path"],
            )
        )
        result = {
            "conflicts": conflicts,
            "per_mod": dict(per_mod),
            "summary": dict(summary),
            "total": len(conflicts),
            "active_total": active_conflict_keys,
            "involved_mods": sum(1 for mid in self.manager.items if per_mod.get(mid)),
        }
        logger.debug(
            "conflicts: total=%d active=%d mods=%d",
            result["total"], result["active_total"], result["involved_mods"],
        )
        return result
