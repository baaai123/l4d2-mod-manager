"""Isolated mod repository and transactional import helpers."""
from __future__ import annotations

import os
import shutil
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

from .classifier import infer_category_path
from .constants import AUDIO_EXTS, CATEGORIES, VIDEO_EXTS
from .errors import ManagerError
from .logging_utils import get_logger
from .models import ModItem, _norm_abs, atomic_write_json, now_iso, read_json, slugify
from .preview import parse_addoninfo_text
from .vdf import VDFError  # noqa: F401  (kept for old import compatibility)
from .vpk import VPK, VPKError, normalize_path

logger = get_logger("repository")

ProgressCallback = Callable[[int, int, str], None]


def force_link_or_copy(src: Path, dst: Path) -> str:
    """Atomically hardlink or copy ``src`` to ``dst`` without deleting dst first."""
    src = Path(src)
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.parent / f".{dst.name}.{uuid.uuid4().hex}.tmp"
    try:
        try:
            os.link(src, tmp)
            mode = "hardlink"
        except OSError:
            shutil.copy2(src, tmp)
            mode = "copy"
        os.replace(tmp, dst)
        return mode
    except OSError as exc:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise ManagerError(f"写入文件失败: {dst}: {exc}") from exc


def _in_extensions(filename: str, exts: set[str]) -> bool:
    return "." in filename and filename.rsplit(".", 1)[-1].lower() in exts


class Repository:
    """Isolated mod repository under data/repository/<category>/<id>/."""

    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.root = self.data_dir / "repository"
        self.root.mkdir(parents=True, exist_ok=True)
        for c in CATEGORIES:
            (self.root / c).mkdir(parents=True, exist_ok=True)

    def load_items(self) -> dict[str, ModItem]:
        items: dict[str, ModItem] = {}
        for cat in CATEGORIES:
            cat_dir = self.root / cat
            if not cat_dir.is_dir():
                continue
            for mod_dir in sorted(cat_dir.iterdir()):
                meta_path = mod_dir / "mod.json"
                if not mod_dir.is_dir() or not meta_path.is_file():
                    continue
                meta = read_json(meta_path, None)
                if not isinstance(meta, dict):
                    continue
                mid = str(meta.get("id") or mod_dir.name)
                category = str(meta.get("category") or cat)
                if not isinstance(meta.get("cat_path"), list) or not meta.get("cat_path"):
                    if meta.get("category_manual") and meta.get("tag"):
                        legacy = [meta["tag"]] + [
                            p for p in str(meta.get("subgroup") or "").split("/") if p
                        ]
                    else:
                        legacy = infer_category_path(
                            category,
                            str(meta.get("source") or ""),
                            str(meta.get("filename") or ""),
                        )
                    meta["cat_path"] = legacy
                    meta["tag"] = legacy[0]
                    if len(legacy) > 1:
                        meta["subgroup"] = "/".join(legacy[1:])
                    else:
                        meta.pop("subgroup", None)
                    try:
                        atomic_write_json(meta_path, meta)
                    except OSError as exc:
                        logger.warning("无法回写分类元数据 %s: %s", meta_path, exc)
                items[mid] = ModItem(
                    id=mid,
                    category=category,
                    name=str(meta.get("name") or mod_dir.name),
                    repo_dir=mod_dir,
                    meta=meta,
                )
        return items

    def find_by_source(self, category: str, source: str) -> Optional[ModItem]:
        target = _norm_abs(source)
        for item in self.load_items().values():
            if item.category == category and item.meta.get("source") and _norm_abs(item.meta["source"]) == target:
                return item
        return None

    def _new_id(self, category: str, name: str) -> str:
        base = slugify(name)
        return f"{base}-{uuid.uuid4().hex[:6]}"

    def _create_item(
        self,
        category: str,
        name: str,
        source: str,
        entries: list[tuple[Path, str]],
        extra_meta: Optional[dict[str, Any]] = None,
        sidecar_files: Optional[list[tuple[Path, str]]] = None,
        progress: Optional[ProgressCallback] = None,
    ) -> ModItem:
        mid = self._new_id(category, name)
        item_dir = self.root / category / mid
        payload = item_dir / "payload"
        created_dir = not item_dir.exists()
        item_dir.mkdir(parents=True, exist_ok=True)
        payload.mkdir(parents=True, exist_ok=True)
        total_size = 0
        files: list[str] = []
        total = len(entries)
        try:
            if total <= 100:
                for i, (src, rel) in enumerate(entries):
                    rel_norm = normalize_path(rel)
                    dst = payload / rel_norm
                    force_link_or_copy(src, dst)
                    files.append(rel_norm)
                    try:
                        total_size += src.stat().st_size
                    except OSError:
                        pass
                    if progress and (i % 200 == 0 or i == total - 1):
                        progress(i + 1, total, f"{name}: {rel_norm}")
            else:
                workers = min(32, (os.cpu_count() or 4) * 2)
                normalized = [(Path(src), normalize_path(rel)) for src, rel in entries]
                parents = {(payload / rel).parent for _, rel in normalized}
                for par in parents:
                    par.mkdir(parents=True, exist_ok=True)

                def link_one(src_path: Path, rel_norm: str) -> tuple[str, int]:
                    dst = payload / rel_norm
                    force_link_or_copy(src_path, dst)
                    try:
                        size = src_path.stat().st_size
                    except OSError:
                        size = 0
                    return rel_norm, size

                with ThreadPoolExecutor(max_workers=workers) as ex:
                    futures = [ex.submit(link_one, src_path, rel_norm) for src_path, rel_norm in normalized]
                    for i, fut in enumerate(as_completed(futures)):
                        rel_norm, size = fut.result()
                        files.append(rel_norm)
                        total_size += size
                        if progress and (i % 500 == 0 or i == total - 1):
                            progress(i + 1, total, f"{name}: {rel_norm}")
                files.sort()
            if sidecar_files:
                for src, dest_name in sidecar_files:
                    try:
                        force_link_or_copy(src, item_dir / dest_name)
                    except (OSError, ManagerError) as exc:
                        logger.warning("侧车封面导入失败 %s: %s", src, exc)
            cat_path = infer_category_path(
                category,
                os.path.abspath(source),
                str((extra_meta or {}).get("filename") or (entries[0][0].name if entries else name)),
            )
            meta: dict[str, Any] = {
                "id": mid,
                "category": category,
                "name": name,
                "source": os.path.abspath(source),
                "imported_at": now_iso(),
                "files": files,
                "size": total_size,
                "tag": cat_path[0],
                "cat_path": cat_path,
            }
            if len(cat_path) > 1:
                meta["subgroup"] = "/".join(cat_path[1:])
            if extra_meta:
                meta.update(extra_meta)
            atomic_write_json(item_dir / "mod.json", meta)
        except Exception:
            if created_dir:
                shutil.rmtree(item_dir, ignore_errors=True)
            raise
        return ModItem(id=mid, category=category, name=name, repo_dir=item_dir, meta=meta)

    # ---------------------------------------------------------- addons import
    def import_addons(
        self,
        paths: Iterable[str | os.PathLike[str]],
        progress: Optional[ProgressCallback] = None,
    ) -> list[ModItem]:
        vpks: list[Path] = []
        for p in paths:
            pp = Path(p)
            if pp.is_file() and pp.suffix.lower() == ".vpk":
                vpks.append(pp)
            elif pp.is_dir():
                vpks.extend(sorted(x for x in pp.rglob("*") if x.is_file() and x.suffix.lower() == ".vpk"))
        out: list[ModItem] = []
        total = len(vpks)
        existing_by_source: dict[str, ModItem] = {}
        for it in self.load_items().values():
            if it.category == "addons" and it.meta.get("source"):
                existing_by_source[_norm_abs(it.meta["source"])] = it
        imported = 0
        for idx, vpk_path in enumerate(vpks):
            src = os.path.abspath(os.fspath(vpk_path))
            existing = existing_by_source.get(_norm_abs(src))
            if existing:
                out.append(existing)
                if progress:
                    progress(idx + 1, total, f"已存在: {vpk_path.name}")
                continue
            stem = vpk_path.stem
            info: dict[str, str] = {}
            raw_title = ""
            try:
                v = VPK(vpk_path)
                txt = v.read_metadata_text("addoninfo.txt")
                if txt:
                    parsed = parse_addoninfo_text(txt)
                    info = {
                        "title": parsed["title"],
                        "author": parsed["author"],
                        "description": parsed["description"],
                        "version": parsed["version"],
                        "tags": parsed["tags"],
                    }
                    raw_title = parsed["title"]
            except (VPKError, OSError) as exc:
                logger.warning("无法读取 VPK 元数据 %s: %s", vpk_path, exc)
            name = raw_title.strip() or stem
            sidecars: list[tuple[Path, str]] = []
            for ext in (".jpg", ".jpeg", ".png"):
                cand = vpk_path.with_suffix(ext)
                if cand.is_file():
                    sidecars.append((cand, "cover" + ext))
                    break
            item = self._create_item(
                "addons",
                name,
                src,
                [(vpk_path, vpk_path.name)],
                extra_meta={
                    "filename": vpk_path.name,
                    "addoninfo": info,
                    "vpk_stem": stem,
                },
                sidecar_files=sidecars,
                progress=progress,
            )
            imported += 1
            out.append(item)
            existing_by_source[_norm_abs(src)] = item
            if progress:
                progress(idx + 1, total, f"导入 VPK: {vpk_path.name}")
        logger.info("import_addons: scanned=%d imported=%d", total, imported)
        return out

    # ----------------------------------------------------------- media import
    def import_media(
        self,
        paths: Iterable[str | os.PathLike[str]],
        progress: Optional[ProgressCallback] = None,
    ) -> list[ModItem]:
        return self._import_loose("media", paths, VIDEO_EXTS, progress)

    # ----------------------------------------------------------- sound import
    def import_sound(
        self,
        paths: Iterable[str | os.PathLike[str]],
        progress: Optional[ProgressCallback] = None,
    ) -> list[ModItem]:
        return self._import_loose("sound", paths, AUDIO_EXTS, progress)

    def _import_loose(
        self,
        category: str,
        paths: Iterable[str | os.PathLike[str]],
        exts: set[str],
        progress: Optional[ProgressCallback] = None,
    ) -> list[ModItem]:
        out: list[ModItem] = []
        existing_by_source: dict[str, ModItem] = {}
        for it in self.load_items().values():
            if it.category == category and it.meta.get("source"):
                existing_by_source[_norm_abs(it.meta["source"])] = it
        for raw in paths:
            p = Path(raw).resolve()
            if not p.exists():
                continue
            files: list[tuple[Path, str]]
            if p.is_file():
                if p.suffix.lower().lstrip(".") not in exts:
                    continue
                base = self._loose_base_for_file(category, p)
                files = [(p, os.path.relpath(p, base).replace(os.sep, "/"))]
                name = p.stem
                source = str(p)
            elif p.is_dir():
                base = self._loose_base_for_dir(category, p)
                files = []
                for walk_root, walk_dirs, walk_files in os.walk(p):
                    walk_dirs.sort()
                    for nm in sorted(walk_files):
                        if _in_extensions(nm, exts):
                            f = Path(walk_root) / nm
                            files.append((f, os.path.relpath(f, base).replace(os.sep, "/")))
                if not files:
                    continue
                source = str(p)
                bname = p.name.lower()
                if bname in ("media", "sound"):
                    name = f"{p.parent.name} / {p.name}"
                else:
                    name = p.name
            else:
                continue
            existing = existing_by_source.get(_norm_abs(source))
            if existing:
                out.append(existing)
                continue
            total = len(files)
            item = self._create_item(category, name, source, files, progress=progress)
            out.append(item)
            existing_by_source[_norm_abs(source)] = item
            if progress:
                progress(total, total, f"导入 {category}: {name}")
        logger.info("import_loose: category=%s imported=%d scanned=%d", category, len(out), len(existing_by_source))
        return out

    def _loose_base_for_dir(self, category: str, folder: Path) -> Path:
        if category == "sound":
            parts = folder.parts
            for i in range(len(parts) - 1, -1, -1):
                if parts[i].lower() == "sound":
                    return Path(*parts[: i + 1])
        return folder

    def _loose_base_for_file(self, category: str, file: Path) -> Path:
        if category == "sound":
            parts = file.parent.parts
            for i in range(len(parts) - 1, -1, -1):
                if parts[i].lower() == "sound":
                    return Path(*parts[: i + 1])
        return file.parent
