"""Model bundle extraction and HLMV launch support."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

from .errors import ManagerError
from .logging_utils import get_logger
from .models import ModItem
from .vpk import VPK, normalize_path

if TYPE_CHECKING:
    from .core import ModManager

logger = get_logger("model_viewer")

_MDL_REF_RE = re.compile(rb"models[/\\][A-Za-z0-9_./\\-]+\.mdl", re.I)


class ModelViewerService:
    """Extracts model bundles + dependencies before launching HLMV."""

    def __init__(self, manager: "ModManager") -> None:
        self.manager = manager
        self._repo_model_idx: dict[str, ModItem] | None = None
        self._game_pak_cache: list[VPK] | None = None

    def invalidate_repo_index(self) -> None:
        self._repo_model_idx = None

    @classmethod
    def _mdl_references(cls, data: bytes) -> set[str]:
        refs: set[str] = set()
        for m in _MDL_REF_RE.finditer(data):
            raw = m.group(0).decode("ascii", "ignore").replace("\\", "/")
            p = normalize_path(raw)
            if p:
                refs.add(p)
        return refs

    def _extract_model_files(self, vpk: VPK, mdl_path: str, dest_root: Path) -> Path | None:
        rel_n = normalize_path(mdl_path)
        parent_dir = rel_n.rsplit("/", 1)[0] if "/" in rel_n else ""
        base = rel_n.rsplit("/", 1)[-1][:-4]
        target_entries = []
        for ent in vpk.entries:
            ep = normalize_path(ent.path)
            edir = ep.rsplit("/", 1)[0] if "/" in ep else ""
            ebase = ep.rsplit("/", 1)[-1]
            if edir.lower() != parent_dir.lower():
                continue
            if ebase.lower().startswith(base.lower() + "."):
                target_entries.append(ent)
        if not target_entries:
            return None
        for ent in target_entries:
            ep = normalize_path(ent.path)
            dst = dest_root / ep
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(vpk.read_entry(ent))
        return dest_root / rel_n

    def _repo_model_index(self) -> dict[str, ModItem]:
        if self._repo_model_idx is not None:
            return self._repo_model_idx
        idx: dict[str, ModItem] = {}
        for it in self.manager.items.values():
            if it.category != "addons":
                continue
            try:
                vpk = self.manager.get_vpk(it)
            except Exception as exc:
                logger.debug("模型索引跳过 %s: %s", it.id, exc)
                continue
            for e in vpk.entries:
                p = normalize_path(e.path).lower()
                if p.endswith(".mdl"):
                    idx.setdefault(p, it)
        self._repo_model_idx = idx
        return idx

    def _game_has_model(self, rel_path: str) -> bool:
        try:
            g = self.manager.require_game_root()
        except ManagerError:
            return False
        rel_n = normalize_path(rel_path)
        if (g / rel_n).is_file():
            return True
        vpks = self._game_pak_cache
        if vpks is None:
            vpks = []
            candidates: list[Path] = []
            candidates.extend(sorted(g.glob("*_dir.vpk")))
            parent = g.parent
            if parent.is_dir():
                candidates.extend(sorted(parent.glob("*/pak01_dir.vpk")))
                candidates.extend(sorted(parent.glob("*_dir.vpk")))
            seen: set[str] = set()
            for p in candidates:
                key = str(p.resolve()).lower()
                if key in seen or not p.is_file():
                    continue
                seen.add(key)
                try:
                    vpks.append(VPK(p))
                except Exception as exc:
                    logger.debug("跳过游戏 pak %s: %s", p, exc)
            self._game_pak_cache = vpks
        low = rel_n.lower()
        for vpk in vpks:
            if vpk.find(low):
                return True
        return False

    def extract_model_bundle(self, item: ModItem, rel: str) -> Path:
        """Extract mdl + siblings and resolve referenced include models."""
        if item.category != "addons":
            raise ManagerError("只有 Addons (VPK) 模组支持模型提取")
        rel_n = normalize_path(rel)
        if not rel_n.lower().endswith(".mdl"):
            raise ManagerError("请选择一个 .mdl 文件")
        vpk = self.manager.get_vpk(item)
        dest_root = self.manager.data_dir / "model_preview" / item.id
        if self._extract_model_files(vpk, rel_n, dest_root) is None:
            raise ManagerError(f"VPK 中找不到模型文件: {rel_n}")
        visited: set[str] = set()
        missing: set[str] = set()

        def process(owner: ModItem, mdl_path: str, depth: int) -> None:
            if depth > 8:
                return
            mdl_n = normalize_path(mdl_path)
            low = mdl_n.lower()
            if low in visited:
                return
            visited.add(low)
            ovpk = self.manager.get_vpk(owner)
            out = self._extract_model_files(ovpk, mdl_n, dest_root)
            if out is None:
                return
            try:
                data = out.read_bytes()
            except OSError:
                return
            for ref in self._mdl_references(data):
                ref_low = ref.lower()
                if ref_low == low or (dest_root / ref).is_file():
                    continue
                target_owner: ModItem | None = None
                if ovpk.find(ref):
                    target_owner = owner
                else:
                    other = self._repo_model_index().get(ref_low)
                    if other is not None:
                        target_owner = other
                if target_owner is not None:
                    process(target_owner, ref, depth + 1)
                elif self._game_has_model(ref):
                    continue
                else:
                    missing.add(ref)

        process(item, rel_n, 0)
        if missing:
            listing = "\n".join(f"  - {m}" for m in sorted(missing))
            raise ManagerError(
                "模型依赖缺失，已取消启动 HLMV，避免弹出 FATAL ERROR。\n\n"
                f"模型引用了以下缺失的基础模型（.mdl）：\n{listing}\n\n"
                "它们不在当前 VPK、仓库内其他 VPK 或原版 L4D2 游戏 pak 中。\n"
                "请先导入/启用提供这些基础模型的前置模组（例如 KSEP 基础模型包）。"
            )
        logger.info("extract_model_bundle id=%s mdl=%s files=%d", item.id, rel_n, len(visited))
        return dest_root / rel_n

    def launch_model_viewer(self, item: ModItem, rel: str) -> Path:
        viewer = self.manager.model_viewer_path()
        if not viewer:
            raise ManagerError(
                "尚未安装/配置 HLMV 模型查看器。请点击“安装模型查看器…”按提示安装 "
                "Source SDK Base 2013 Multiplayer 并检测 hlmv.exe，或手动选择已有 hlmv.exe。"
            )
        mdl = self.extract_model_bundle(item, rel)
        game_root = self.manager.require_game_root()
        cmd = [str(viewer), "-game", str(game_root), str(mdl)]
        try:
            subprocess.Popen(cmd, cwd=str(viewer.parent))
        except OSError as exc:
            raise ManagerError(f"启动 HLMV 失败: {exc}") from exc
        logger.info("launch_model_viewer viewer=%s mdl=%s", viewer, mdl)
        return mdl
