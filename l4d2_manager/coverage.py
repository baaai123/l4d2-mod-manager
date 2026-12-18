"""Coverage radar: active mods vs vanilla index + semantic item catalog."""
from __future__ import annotations

import fnmatch
import json
from collections import defaultdict
from pathlib import Path
from typing import Optional

from .core import ModManager, normalize_path
from .vanilla import VanillaIndex

DEFAULT_CATALOG = Path(__file__).resolve().parent / "catalog.json"


def load_catalog(path: Optional[str | Path] = None) -> dict:
    p = Path(path) if path else DEFAULT_CATALOG
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "items" not in data:
        raise ValueError(f"无效的 catalog.json: {p}")
    return data


def pattern_matches(pattern: str, path: str) -> bool:
    pat = normalize_path(pattern).lower()
    p = normalize_path(path).lower()
    if any(ch in pat for ch in "*?["):
        return fnmatch.fnmatch(p, pat)
    return p == pat


def _active_index(manager: ModManager) -> dict[str, list[dict]]:
    """path(lower) -> ordered refs from enabled mods (later = wins)."""
    index: dict[str, list[dict]] = defaultdict(list)
    order = 0
    for mid in manager.enabled_ids("addons"):
        item = manager.items.get(mid)
        if not item:
            continue
        try:
            vpk = manager.get_vpk(item)
        except Exception:
            continue
        order += 1
        for e in vpk.entries:
            key = normalize_path(e.path).lower()
            index[key].append({
                "id": item.id,
                "name": item.title,
                "category": "addons",
                "order": order,
                "size": e.size,
                "crc": e.crc,
            })
    for cat in ("media", "sound"):
        for mid in manager.enabled_ids(cat):
            item = manager.items.get(mid)
            if not item:
                continue
            order += 1
            for rel in item.files:
                key = f"{cat}/{normalize_path(rel).lower()}"
                try:
                    size = (item.payload_dir / rel).stat().st_size
                except OSError:
                    size = 0
                index[key].append({
                    "id": item.id,
                    "name": item.name,
                    "category": cat,
                    "order": order,
                    "size": size,
                    "crc": None,
                })
    return index


class CoverageAnalyzer:
    def __init__(self, manager: ModManager, vanilla: VanillaIndex, catalog: Optional[dict] = None):
        self.manager = manager
        self.vanilla = vanilla
        self.catalog = catalog if catalog is not None else load_catalog()
        self.active_index: dict[str, list[dict]] = {}
        self.result: dict = {}

    # --------------------------------------------------------------- analyze
    def analyze(self) -> dict:
        manager = self.manager
        active = _active_index(manager)
        self.active_index = active
        active_paths = set(active.keys())
        vanilla_paths = set(self.vanilla.keys())
        exact = sorted(active_paths & vanilla_paths)
        new = sorted(active_paths - vanilla_paths)
        untouched_count = len(vanilla_paths - active_paths)

        # Semantic catalog evaluation
        items_out = []
        slot_total = 0
        slot_covered = 0
        group_stats: dict[str, dict] = {}
        for grp in self.catalog.get("groups", []):
            group_stats[grp] = {"covered": 0, "total": 0, "items": 0}
        group_stats.setdefault("其他", {"covered": 0, "total": 0, "items": 0})
        for item in self.catalog.get("items", []):
            group = item.get("group") or "其他"
            gs = group_stats.setdefault(group, {"covered": 0, "total": 0, "items": 0})
            gs["items"] += 1
            slots_out: dict[str, dict] = {}
            for slot_name, patterns in (item.get("slots") or {}).items():
                pats = patterns if isinstance(patterns, list) else [patterns]
                matched: dict[str, dict] = {}
                for pat in pats:
                    pat_l = pat.lower()
                    if any(ch in pat_l for ch in "*?["):
                        for path, refs in active.items():
                            if fnmatch.fnmatch(path, pat_l):
                                for ref in refs:
                                    prev = matched.get(ref["id"])
                                    if prev is None or ref["order"] > prev["order"]:
                                        matched[ref["id"]] = dict(ref, matched_path=path)
                    else:
                        for ref in active.get(pat_l, []):
                            prev = matched.get(ref["id"])
                            if prev is None or ref["order"] > prev["order"]:
                                matched[ref["id"]] = dict(ref, matched_path=pat_l)
                mods = sorted(matched.values(), key=lambda r: r["order"])
                covered = bool(mods)
                slot_total += 1
                if covered:
                    slot_covered += 1
                    gs["covered"] += 1
                gs["total"] += 1
                # also check whether vanilla has this slot (for info)
                vanilla_pat_match = any(
                    (any(fnmatch.fnmatch(p, pat.lower()) for p in vanilla_paths)
                     if any(ch in pat for ch in "*?[") else (pat.lower() in vanilla_paths))
                    for pat in pats
                )
                slots_out[slot_name] = {
                    "patterns": pats,
                    "covered": covered,
                    "vanilla_exists": vanilla_pat_match,
                    "mods": [
                        {"id": m["id"], "name": m["name"], "path": m.get("matched_path", "")}
                        for m in mods
                    ],
                    "winner": mods[-1]["name"] if mods else None,
                    "winner_id": mods[-1]["id"] if mods else None,
                    "conflict": len({m["id"] for m in mods}) > 1,
                }
            items_out.append({
                "id": item.get("id"),
                "group": group,
                "name": item.get("name") or item.get("id"),
                "slots": slots_out,
                "covered_slots": sum(1 for s in slots_out.values() if s["covered"]),
                "total_slots": len(slots_out),
            })

        self.result = {
            "item_total": len(items_out),
            "slot_total": slot_total,
            "slot_covered": slot_covered,
            "slot_progress": (slot_covered / slot_total) if slot_total else 0.0,
            "items": items_out,
            "groups": group_stats,
            "group_order": self.catalog.get("groups", []) + [
                g for g in group_stats if g not in self.catalog.get("groups", [])
            ],
            "files": {
                "active_total": len(active_paths),
                "vanilla_total": len(vanilla_paths),
                "exact_cover": len(exact),
                "exact_cover_paths": exact,
                "mod_new": len(new),
                "mod_new_paths": new,
                "vanilla_untouched": untouched_count,
            },
        }
        return self.result

    # --------------------------------------------------------------- helpers
    def mods_covering_pattern(self, pattern: str, active_only: bool = True) -> list[dict]:
        out = []
        if active_only:
            for path, refs in self.active_index.items():
                if pattern_matches(pattern, path):
                    out.extend(refs)
        return out

    def find_repo_mods_for_pattern(self, pattern: str) -> list[dict]:
        """Search all repository mods (enabled or not) for entries matching pattern."""
        mgr = self.manager
        hits = []
        pat = pattern.lower()
        has_glob = any(ch in pat for ch in "*?[")
        for it in mgr.items.values():
            if it.category == "addons":
                try:
                    vpk = mgr.get_vpk(it)
                except Exception:
                    continue
                matched = None
                for e in vpk.entries:
                    p = normalize_path(e.path).lower()
                    if (fnmatch.fnmatch(p, pat) if has_glob else p == pat):
                        matched = e.path
                        break
                if matched:
                    hits.append({"id": it.id, "name": it.title, "category": "addons",
                                 "enabled": mgr.is_enabled(it.id), "path": matched})
            else:
                prefix = it.category + "/"
                for rel in it.files:
                    p = prefix + normalize_path(rel).lower()
                    if (fnmatch.fnmatch(p, pat) if has_glob else p == pat):
                        hits.append({"id": it.id, "name": it.name, "category": it.category,
                                     "enabled": mgr.is_enabled(it.id), "path": p})
                        break
        return hits
