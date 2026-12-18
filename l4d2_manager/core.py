"""Core engine facade.

Business modules:
  * models/constants/classifier: data types, constants, category rules
  * repository: isolated mod repository + imports
  * conflict: inverted-index conflict analysis
  * deployer: addonlist/backup/hardlink deployment transactions
  * config: config.json + game/Steam/HLMV discovery
  * model_viewer: model bundle extraction + HLMV launch

This module keeps all legacy public names importable from ``l4d2_manager.core``.
UI toolkit dependencies are forbidden in this layer.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Callable, Optional

from . import config as _config
from .classifier import (
    CHARACTER_PATTERNS,
    INFECTED_PATTERNS,
    classify_conflict,
    clean_dir_name,
    detect_character,
    detect_infected,
    infer_category_path,
    infer_tag,
    media_slot,
)
from .config import (
    Config,
    _is_l4d2_dir,
    _normalize_game_root,
    detect_game_root,
    detect_pack_root,
)
from .conflict import ConflictAnalyzer
from .constants import (
    AUDIO_EXTS,
    CATEGORIES,
    CATEGORY_LABELS,
    CONFLICT_CATEGORY_ORDER,
    KNOWN_TAGS,
    META_WHITELIST,
    SKIP_SCAN_DIRS,
    SPECIAL_TAGS,
    TAG_ORDER,
    TARGET_SUBDIR,
    VIDEO_EXTS,
)
from .deployer import Deployer
from .errors import ConflictError, ManagerError
from .logging_utils import configure_logging, get_logger
from .model_viewer import ModelViewerService
from .models import (
    ModItem,
    _norm_abs,
    atomic_write_json,
    now_iso,
    read_json,
    slugify,
)
from .preview import (
    decode_image_bytes,
    file_ext,
    pil_to_png_bytes,
    parse_addoninfo_text,
)
from .repository import Repository, force_link_or_copy
from .vdf import AddonList, VDFError
from .vpk import VPK, VPKError, is_metadata_path, normalize_path

logger = get_logger("core")

__all__ = [
    "AUDIO_EXTS", "CATEGORIES", "CATEGORY_LABELS", "CHARACTER_PATTERNS",
    "CONFLICT_CATEGORY_ORDER", "Config", "ConflictAnalyzer", "ConflictError",
    "Deployer", "INFECTED_PATTERNS", "KNOWN_TAGS", "META_WHITELIST",
    "ManagerError", "ModItem", "ModManager", "ModelViewerService", "Repository",
    "SKIP_SCAN_DIRS", "SPECIAL_TAGS", "TAG_ORDER", "TARGET_SUBDIR", "VIDEO_EXTS",
    "VPK", "VPKError", "AddonList", "VDFError",
    "_is_l4d2_dir", "_norm_abs", "_normalize_game_root", "atomic_write_json",
    "classify_conflict", "clean_dir_name", "detect_character", "detect_game_root",
    "detect_infected", "detect_pack_root", "file_ext", "find_hlmv",
    "force_link_or_copy", "infer_category_path", "infer_tag", "is_metadata_path",
    "media_slot", "normalize_path", "now_iso", "read_json", "slugify",
    "steam_library_roots",
]


def steam_library_roots() -> list[Path]:
    """Compatibility wrapper (kept patchable by tests)."""
    return _config.steam_library_roots()


def find_hlmv(
    configured: Optional[str] = None,
    extra_dirs: Optional[list[Path]] = None,
) -> Optional[Path]:
    """Compatibility wrapper using this module's ``steam_library_roots``."""
    return _config.find_hlmv(configured, extra_dirs, roots_provider=steam_library_roots)


class ModManager:
    """High-level engine used by CLI/GUI and tests."""

    def __init__(
        self,
        data_dir: Optional[str | os.PathLike[str]] = None,
        config: Optional[Config] = None,
    ) -> None:
        if data_dir is None:
            env = os.environ.get("L4D2_MANAGER_DATA")
            if env:
                data_dir = Path(env)
            else:
                data_dir = Path(__file__).resolve().parent.parent / "data"
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        configure_logging(self.data_dir)
        self.config = config or Config(self.data_dir)
        self.repo = Repository(self.data_dir)
        self.backup_dir = self.data_dir / "backup"
        self.deployed_dir = self.data_dir / "deployed"
        for c in CATEGORIES:
            (self.backup_dir / c).mkdir(parents=True, exist_ok=True)
            (self.deployed_dir / c).mkdir(parents=True, exist_ok=True)
        self.state_path = self.data_dir / "state.json"
        self.state = self._load_state()
        self.items: dict[str, ModItem] = {}
        self._vpk_cache: dict[str, tuple[tuple, VPK]] = {}
        self.conflicts = ConflictAnalyzer(self)
        self.deployer = Deployer(self)
        self._model_viewer = ModelViewerService(self)
        self.refresh()
        logger.info(
            "ModManager ready data_dir=%s game_root=%s items=%d",
            self.data_dir, self.config.game_root, len(self.items),
        )

    # -------------------------------------------------------------- state io
    def _load_state(self) -> dict:
        st = read_json(self.state_path, None)
        if not isinstance(st, dict):
            st = {}
        enabled = st.get("enabled") if isinstance(st.get("enabled"), dict) else {}
        out: dict = {"enabled": {}}
        for c in CATEGORIES:
            vals = enabled.get(c) if isinstance(enabled.get(c), list) else []
            out["enabled"][c] = [x for x in vals if isinstance(x, str)]
        return out

    def _save_state(self) -> None:
        atomic_write_json(self.state_path, self.state)

    def set_item_category(self, mod_id: str, category_path: str | list[str]) -> None:
        """Manually assign a multi-level category (stored as ``category_manual``)."""
        item = self.get_item(mod_id)
        if isinstance(category_path, str):
            parts = [p.strip() for p in category_path.replace("\\", "/").split("/") if p.strip()]
        else:
            parts = [str(p).strip() for p in category_path if str(p).strip()]
        if not parts:
            parts = ["未分类"]
        meta = dict(item.meta)
        meta["cat_path"] = parts
        meta["tag"] = parts[0]
        if len(parts) > 1:
            meta["subgroup"] = "/".join(parts[1:])
        else:
            meta.pop("subgroup", None)
        meta["category_manual"] = True
        atomic_write_json(item.repo_dir / "mod.json", meta)
        self.refresh()
        self.invalidate_index()
        logger.info("set_item_category id=%s path=%s", mod_id, "/".join(parts))

    def refresh(self) -> None:
        self.items = self.repo.load_items()
        valid = set(self.items)
        for c in CATEGORIES:
            self.state["enabled"][c] = [x for x in self.state["enabled"][c] if x in valid]
        self.conflicts.invalidate_all()
        self._model_viewer.invalidate_repo_index()

    def invalidate_index(self) -> None:
        self.conflicts.invalidate_all()
        self._model_viewer.invalidate_repo_index()

    # ------------------------------------------------------------- properties
    @property
    def game_root(self) -> Optional[Path]:
        return self.config.game_root

    def game_addons_dir(self) -> Path:
        g = self.require_game_root()
        return g / "addons"

    def require_game_root(self) -> Path:
        g = self.game_root
        if not g or not g.is_dir():
            raise ManagerError("未找到有效的 L4D2 目录（left4dead2）。请先在工具栏设置游戏目录。")
        return g

    def enabled_ids(self, category: str) -> list[str]:
        return list(self.state["enabled"].get(category, []))

    def is_enabled(self, mod_id: str) -> bool:
        item = self.items.get(mod_id)
        if not item:
            return False
        return mod_id in self.state["enabled"].get(item.category, [])

    def get_item(self, mod_id: str) -> ModItem:
        item = self.items.get(mod_id)
        if not item:
            raise ManagerError(f"模组不存在: {mod_id}")
        return item

    # --------------------------------------------------------------- importing
    def import_pack(
        self,
        pack_root: str | os.PathLike[str],
        progress: Optional[Callable[[int, int, str], None]] = None,
    ) -> dict:
        pack = Path(pack_root).resolve()
        if not pack.is_dir():
            raise ManagerError(f"整合包目录不存在: {pack}")
        vpk_paths: list[Path] = []
        skip_parts = {self.data_dir.resolve(), (Path(__file__).resolve().parent.parent).resolve()}
        for root, dirs, files in os.walk(pack):
            root_p = Path(root).resolve()
            dirs[:] = [
                d for d in dirs
                if (root_p / d).resolve() not in skip_parts and d not in SKIP_SCAN_DIRS
            ]
            for f in files:
                if f.lower().endswith(".vpk"):
                    vpk_paths.append(Path(root) / f)
        media_dir = pack / "media"
        sound_dir = pack / "sound"
        imported = 0
        skipped = 0
        total_tasks = len(vpk_paths) + (1 if media_dir.is_dir() else 0) + (1 if sound_dir.is_dir() else 0)
        done = 0

        def tick(msg: str) -> None:
            nonlocal done
            done += 1
            if progress:
                progress(done, max(1, total_tasks), msg)

        if media_dir.is_dir():
            before = len(self.repo.load_items())

            def media_prog(a: int, b: int, m: str) -> None:
                if progress:
                    progress(done + (a / max(1, b)), max(1, total_tasks), m)

            self.repo.import_media([media_dir], progress=media_prog)
            after = len(self.repo.load_items())
            if after > before:
                imported += 1
            else:
                skipped += 1
            tick("media 主页视频")
        if sound_dir.is_dir():
            before = len(self.repo.load_items())

            def sound_prog(a: int, b: int, m: str) -> None:
                if progress:
                    progress(done + (a / max(1, b)), max(1, total_tasks), m)

            self.repo.import_sound([sound_dir], progress=sound_prog)
            after = len(self.repo.load_items())
            if after > before:
                imported += 1
            else:
                skipped += 1
            tick("sound 散装语音")
        if vpk_paths:
            before_ids = set(self.repo.load_items())

            def vp_prog(a: int, b: int, m: str) -> None:
                if progress:
                    progress(done + (a / max(1, b)), max(1, total_tasks), m)

            res = self.repo.import_addons(vpk_paths, progress=vp_prog)
            new_count = sum(1 for it in res if it.id not in before_ids)
            imported += new_count
            skipped += len(res) - new_count
            done += len(vpk_paths)
            if progress:
                progress(done, max(1, total_tasks), f"VPK 完成: 新增 {new_count}，跳过 {len(res) - new_count}")
        self.refresh()
        result = {
            "imported": imported,
            "skipped": skipped,
            "vpks": len(vpk_paths),
            "total": len(self.items),
        }
        logger.info("import_pack path=%s result=%s", pack, result)
        return result

    # ------------------------------------------------------------------ vpk
    def get_vpk(self, item: ModItem) -> VPK:
        if item.category != "addons":
            raise ManagerError("该模组不是 VPK addon")
        vpk_file = item.payload_dir / item.filename
        if not vpk_file.is_file():
            cands = sorted(item.payload_dir.rglob("*.vpk"))
            if not cands:
                raise ManagerError(f"VPK 文件缺失: {vpk_file}")
            vpk_file = cands[0]
        st = vpk_file.stat()
        sig = (_norm_abs(vpk_file), st.st_size, st.st_mtime_ns)
        cached = self._vpk_cache.get(item.id)
        if cached and cached[0] == sig:
            return cached[1]
        vpk = VPK(vpk_file)
        self._vpk_cache[item.id] = (sig, vpk)
        return vpk

    def mod_entries_for_display(self, item: ModItem) -> list[str]:
        if item.category == "addons":
            try:
                return [e.path for e in self.get_vpk(item).entries]
            except (VPKError, ManagerError, OSError):
                return []
        return list(item.files)

    # --------------------------------------------------------------- covers
    def get_cover_image_bytes(self, item: ModItem) -> Optional[bytes]:
        """Return PNG bytes for the addon cover, or None."""
        for name in ("cover.jpg", "cover.jpeg", "cover.png"):
            p = item.repo_dir / name
            if p.is_file():
                try:
                    return pil_to_png_bytes(decode_image_bytes(p.read_bytes()))
                except Exception as exc:
                    logger.debug("封面解码失败 %s: %s", p, exc)
        if item.category == "addons":
            try:
                vpk = self.get_vpk(item)
                for cand in ("addonimage.jpg", "addonimage.png", "addonimage.bmp", "addonimage.vtf"):
                    ent = vpk.find(cand)
                    if ent:
                        try:
                            return pil_to_png_bytes(decode_image_bytes(vpk.read_entry(ent), file_ext(cand)))
                        except Exception as exc:
                            logger.debug("VPK 封面解码失败 %s: %s", cand, exc)
                            continue
            except Exception as exc:
                logger.debug("VPK 封面读取失败 %s: %s", item.id, exc)
        return None

    # ------------------------------------------------------- conflict / deploy
    def compute_conflicts(self) -> dict:
        return self.conflicts.analyze()

    def mod_conflict_map(self) -> dict[str, int]:
        try:
            return self.compute_conflicts()["per_mod"]
        except Exception as exc:
            logger.warning("mod_conflict_map failed: %s", exc)
            return {}

    def sync_addonlist(self) -> None:
        self.deployer.sync_addonlist()

    def enable_addon(self, mod_id: str) -> None:
        self.deployer.enable_addon(mod_id)

    def disable_addon(self, mod_id: str) -> None:
        self.deployer.disable_addon(mod_id)

    def move_addon(self, mod_id: str, delta: int) -> None:
        self.deployer.move_addon(mod_id, delta)

    def enable_media(self, mod_id: str) -> None:
        self.deployer.enable_media(mod_id)

    def disable_media(self, mod_id: str) -> None:
        self.deployer.disable_media(mod_id)

    def enable_sound(self, mod_id: str) -> None:
        self.deployer.enable_sound(mod_id)

    def disable_sound(self, mod_id: str) -> None:
        self.deployer.disable_sound(mod_id)

    def enable(self, mod_id: str) -> None:
        self.deployer.enable(mod_id)

    def disable(self, mod_id: str) -> None:
        self.deployer.disable(mod_id)

    def restore_all(self) -> None:
        self.deployer.restore_all()

    def deployed_summary(self) -> dict:
        return self.deployer.deployed_summary()

    # --------------------------------------------------------- model viewer
    def model_viewer_path(self) -> Optional[Path]:
        extra = [self.data_dir / "tools", self.data_dir.parent / "tools"]
        return find_hlmv(self.config.model_viewer_path, extra_dirs=extra)

    def extract_model_bundle(self, item: ModItem, rel: str) -> Path:
        return self._model_viewer.extract_model_bundle(item, rel)

    def launch_model_viewer(self, item: ModItem, rel: str) -> Path:
        return self._model_viewer.launch_model_viewer(item, rel)

    def audio_cache_hint(self) -> str:
        return (
            "替换散装语音后若出现刺啦爆音/杂音，通常是 sound.cache 时长对齐问题：\n"
            "1. 在游戏启动项加入 -console，进入游戏后打开控制台 (~)\n"
            "2. 输入：snd_rebuildaudiocache\n"
            "3. 等待重建完成后重启游戏（或重新进入地图）\n"
            "本管理器部署前已自动备份原版文件，可在“部署状态”里一键停用还原。"
        )

    # ------------------------------------------------------------- preview APIs
    def read_mod_file(self, item: ModItem, rel: str) -> bytes:
        if item.category == "addons":
            return self.get_vpk(item).read_entry(rel)
        return (item.payload_dir / normalize_path(rel)).read_bytes()

    def mod_file_size(self, item: ModItem, rel: str) -> int:
        if item.category == "addons":
            ent = self.get_vpk(item).find(rel)
            return ent.size if ent else 0
        try:
            return (item.payload_dir / normalize_path(rel)).stat().st_size
        except OSError:
            return 0

    def list_summary(self, conflict_map: Optional[dict[str, int]] = None) -> list[dict]:
        if conflict_map is None:
            conflict_map = self.mod_conflict_map()
        out = []
        for mid, it in self.items.items():
            out.append({
                "id": mid,
                "name": it.title if it.category == "addons" else it.name,
                "filename": it.filename if it.category == "addons" else "",
                "category": it.category,
                "size": it.size,
                "files": len(it.files) if it.category != "addons" else None,
                "enabled": self.is_enabled(mid),
                "conflicts": conflict_map.get(mid, 0),
                "author": it.author,
                "tag": it.tag,
                "subgroup": it.subgroup,
                "cat_path": it.cat_path,
                "category_path": it.category_path_str,
            })
        return out
