"""Transactional deployment to addons/media/sound with manifests and rollback."""
from __future__ import annotations

import os
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .classifier import media_slot
from .constants import CATEGORIES, TARGET_SUBDIR
from .errors import ConflictError, ManagerError
from .logging_utils import get_logger
from .models import ModItem, atomic_copy2, atomic_write_json, now_iso, read_json
from .repository import force_link_or_copy
from .vdf import AddonList
from .vpk import normalize_path

if TYPE_CHECKING:
    from .core import ModManager

logger = get_logger("deployer")


class Deployer:
    """Owns deployment manifests, backup/restore and addonlist synchronization."""

    def __init__(self, manager: "ModManager") -> None:
        self.manager = manager

    # --------------------------------------------------------------- helpers
    @property
    def backup_dir(self) -> Path:
        return self.manager.backup_dir

    @property
    def deployed_dir(self) -> Path:
        return self.manager.deployed_dir

    def _save_state(self) -> None:
        self.manager._save_state()

    def _invalidate_external(self) -> None:
        analyzer = getattr(self.manager, "conflicts", None)
        if analyzer is not None:
            analyzer.invalidate_external()

    def _addon_manifest_path(self, mod_id: str) -> Path:
        return self.deployed_dir / "addons" / f"{mod_id}.json"

    def _deploy_manifest_path(self, category: str, mod_id: str) -> Path:
        return self.deployed_dir / category / f"{mod_id}.json"

    # --------------------------------------------------------- addonlist sync
    def sync_addonlist(self) -> None:
        g = self.manager.game_root
        if not g or not g.is_dir():
            return
        try:
            al = AddonList(str(g / "addonlist.txt"))
            enabled_order = [m for m in self.manager.enabled_ids("addons") if m in self.manager.items]
            enabled_set = set(enabled_order)
            disabled = sorted(
                (
                    it for mid, it in self.manager.items.items()
                    if it.category == "addons" and mid not in enabled_set
                ),
                key=lambda it: it.name.lower(),
            )
            entries: list[tuple[str, bool]] = []
            seen: set[str] = set()
            for mid in enabled_order:
                it = self.manager.items[mid]
                key = it.filename
                if not key or key.lower() in seen:
                    continue
                seen.add(key.lower())
                entries.append((key, True))
            for it in disabled:
                key = it.filename
                if not key or key.lower() in seen:
                    continue
                seen.add(key.lower())
                entries.append((key, False))
            if entries:
                al.apply_entries(entries)
            al.save()
        except OSError as exc:
            raise ManagerError(f"写入 addonlist.txt 失败: {exc}") from exc
        self._invalidate_external()

    # ---------------------------------------------------------- deploy addons
    def enable_addon(self, mod_id: str) -> None:
        item = self.manager.get_item(mod_id)
        if item.category != "addons":
            raise ManagerError("不是 addon 模组")
        if self.manager.is_enabled(mod_id):
            return
        g = self.manager.require_game_root()
        addons_dir = g / "addons"
        addons_dir.mkdir(parents=True, exist_ok=True)
        filename = item.filename
        if not filename:
            raise ManagerError("VPK 文件名为空")
        src = item.payload_dir / filename
        if not src.is_file():
            cands = sorted(item.payload_dir.rglob("*.vpk"))
            if not cands:
                raise ManagerError(f"VPK 源文件不存在: {src}")
            src = cands[0]
        target = addons_dir / filename
        for mid in self.manager.enabled_ids("addons"):
            if mid == mod_id:
                continue
            other = self.manager.items.get(mid)
            if other and other.filename.lower() == filename.lower():
                raise ConflictError(
                    f"addons 目录文件名冲突：{filename} 已被已启用的“{other.name}”占用，请先停用后者。"
                )
        manifest_path = self._addon_manifest_path(mod_id)
        old_manifest = read_json(manifest_path, None)
        old_manifest_existed = manifest_path.is_file()
        touched_target = False
        mode: str | None = None
        same = False
        if target.exists():
            try:
                same = os.path.samefile(src, target)
            except OSError:
                same = False
            if not same:
                if old_manifest_existed:
                    try:
                        target.unlink()
                    except OSError as exc:
                        raise ManagerError(f"无法替换 addons 中的旧部署文件: {exc}") from exc
                else:
                    raise ManagerError(f"addons 目录已存在同名且非管理器部署的文件: {filename}")
        if not same:
            try:
                mode = force_link_or_copy(src, target)
            except ManagerError as exc:
                raise ManagerError(f"部署 addon 失败（{filename}）: {exc}") from exc
            touched_target = True
        else:
            mode = str((old_manifest or {}).get("mode") or "hardlink")
        old_enabled = list(self.manager.state["enabled"]["addons"])

        def rollback() -> None:
            self.manager.state["enabled"]["addons"] = old_enabled
            if touched_target:
                try:
                    target.unlink(missing_ok=True)
                except OSError as exc:
                    logger.error("回滚 addon 链接失败 %s: %s", target, exc)
            try:
                if old_manifest_existed:
                    atomic_write_json(manifest_path, old_manifest)
                else:
                    manifest_path.unlink(missing_ok=True)
            except OSError as exc:
                logger.error("回滚 addon manifest 失败 %s: %s", manifest_path, exc)

        try:
            atomic_write_json(manifest_path, {
                "mod_id": mod_id,
                "category": "addons",
                "filename": filename,
                "target": str(target),
                "source": str(src),
                "mode": mode,
                "deployed_at": now_iso(),
            })
            self.manager.state["enabled"]["addons"].append(mod_id)
            self._save_state()
            self.sync_addonlist()
        except Exception as exc:
            rollback()
            try:
                self._save_state()
            except OSError:
                pass
            if isinstance(exc, ManagerError):
                raise
            raise ManagerError(f"启用 addon 失败（{filename}）: {exc}") from exc
        logger.info("enable_addon id=%s file=%s mode=%s", mod_id, filename, mode)

    def disable_addon(self, mod_id: str) -> None:
        item = self.manager.get_item(mod_id)
        if item.category != "addons":
            raise ManagerError("不是 addon 模组")
        manifest_path = self._addon_manifest_path(mod_id)
        manifest = read_json(manifest_path, None)
        g = self.manager.game_root
        if isinstance(manifest, dict):
            target_raw = manifest.get("target")
            if g and target_raw:
                target = Path(str(target_raw))
                if target.is_file():
                    src = item.payload_dir / str(manifest.get("filename") or item.filename)
                    try:
                        same = src.is_file() and os.path.samefile(src, target)
                    except OSError:
                        same = manifest.get("mode") == "copy"
                    if same:
                        try:
                            target.unlink()
                        except OSError as exc:
                            raise ManagerError(
                                f"无法移除 addons 部署文件 {target}: {exc}；请检查权限后重试。"
                            ) from exc
            try:
                manifest_path.unlink(missing_ok=True)
            except OSError as exc:
                raise ManagerError(f"无法删除部署清单 {manifest_path}: {exc}") from exc
        if mod_id in self.manager.state["enabled"]["addons"]:
            self.manager.state["enabled"]["addons"].remove(mod_id)
            try:
                self._save_state()
            except OSError as exc:
                self.manager.state["enabled"]["addons"].append(mod_id)
                raise ManagerError(f"保存停用状态失败: {exc}") from exc
        self.sync_addonlist()
        logger.info("disable_addon id=%s", mod_id)

    def move_addon(self, mod_id: str, delta: int) -> None:
        lst = self.manager.state["enabled"]["addons"]
        if mod_id not in lst:
            return
        i = lst.index(mod_id)
        j = max(0, min(len(lst) - 1, i + delta))
        if i == j:
            return
        lst.pop(i)
        lst.insert(j, mod_id)
        try:
            self._save_state()
            self.sync_addonlist()
        except OSError as exc:
            raise ManagerError(f"保存加载顺序失败: {exc}") from exc
        logger.info("move_addon id=%s %d -> %d", mod_id, i, j)

    # ----------------------------------------------------------- loose deploy
    def _active_loose_files(self, category: str) -> dict[str, list[tuple[str, str]]]:
        out: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for mid in self.manager.enabled_ids(category):
            it = self.manager.items.get(mid)
            if not it:
                continue
            for rel in it.files:
                out[normalize_path(rel).lower()].append((mid, it.name))
        return out

    def _check_loose_conflicts(self, category: str, item: ModItem) -> None:
        active = self._active_loose_files(category)
        for rel in item.files:
            key = normalize_path(rel).lower()
            others = [o for o in active.get(key, []) if o[0] != item.id]
            if others:
                names = "、".join(sorted({n for _, n in others}))
                raise ConflictError(f"与已启用的“{names}”冲突（{rel}），请先停用对方。")
            if category == "media":
                slot = media_slot(rel)
                for mid in self.manager.enabled_ids("media"):
                    if mid == item.id:
                        continue
                    other = self.manager.items.get(mid)
                    if not other:
                        continue
                    other_slots = {media_slot(r) for r in other.files}
                    if slot in other_slots:
                        raise ConflictError(f"媒体槽位 {slot} 与已启用的“{other.name}”冲突，请先停用对方。")

    def _rollback_entries(self, entries: list[dict[str, Any]]) -> list[str]:
        errors: list[str] = []
        for ent in reversed(entries):
            target = Path(str(ent.get("target") or ""))
            if not str(target):
                continue
            if ent.get("original_existed"):
                backup = Path(str(ent.get("backup") or ""))
                if not str(backup) or not backup.is_file():
                    errors.append(f"{target}: 回滚缺少原版备份")
                    continue
                try:
                    atomic_copy2(backup, target)
                except OSError as exc:
                    errors.append(f"{target}: {exc}")
            else:
                try:
                    target.unlink(missing_ok=True)
                except OSError as exc:
                    errors.append(f"{target}: {exc}")
        return errors

    def _enable_loose(self, category: str, mod_id: str) -> None:
        item = self.manager.get_item(mod_id)
        if item.category != category:
            raise ManagerError("模组分类不匹配")
        if self.manager.is_enabled(mod_id):
            return
        g = self.manager.require_game_root()
        base_target = g / TARGET_SUBDIR[category]
        base_target.mkdir(parents=True, exist_ok=True)
        self._check_loose_conflicts(category, item)
        manifest_path = self._deploy_manifest_path(category, mod_id)
        if manifest_path.is_file():
            # stale manifest from crashed run; undeploy first
            self._undeploy_loose_files(category, mod_id, update_state=False)

        entries: list[dict[str, Any]] = []
        entries_lock = threading.Lock()

        def deploy_one(rel: str) -> None:
            rel_norm = normalize_path(rel)
            src = item.payload_dir / rel_norm
            if not src.is_file():
                raise ManagerError(f"仓库源文件缺失: {src}")
            target = base_target / rel_norm
            backup_path = self.backup_dir / category / rel_norm
            original_existed = False
            same_as_ours = False
            if target.exists():
                try:
                    same_as_ours = os.path.samefile(src, target)
                except OSError:
                    same_as_ours = False
            if backup_path.is_file():
                original_existed = True
            elif target.exists() and not same_as_ours:
                try:
                    atomic_copy2(target, backup_path)
                except OSError as exc:
                    raise ManagerError(f"备份原版文件失败 {target}: {exc}") from exc
                original_existed = True
            try:
                mode = force_link_or_copy(src, target)
            except ManagerError as exc:
                raise ManagerError(f"部署文件失败 {rel_norm}: {exc}") from exc
            ent = {
                "rel": rel_norm,
                "target": str(target),
                "backup": str(backup_path) if original_existed else "",
                "original_existed": original_existed,
                "mode": mode,
            }
            with entries_lock:
                entries.append(ent)

        old_enabled = list(self.manager.state["enabled"][category])
        try:
            if len(item.files) <= 100:
                for rel in item.files:
                    deploy_one(rel)
            else:
                workers = min(24, (os.cpu_count() or 4) * 2)
                error: Exception | None = None
                with ThreadPoolExecutor(max_workers=workers) as ex:
                    futures = [ex.submit(deploy_one, rel) for rel in item.files]
                    for fut in as_completed(futures):
                        try:
                            fut.result()
                        except Exception as exc:
                            if error is None:
                                error = exc
                            logger.error("部署文件失败 id=%s: %s", mod_id, exc)
                if error is not None:
                    raise error
            atomic_write_json(manifest_path, {
                "mod_id": mod_id,
                "category": category,
                "entries": entries,
                "deployed_at": now_iso(),
            })
            self.manager.state["enabled"][category].append(mod_id)
            self._save_state()
        except Exception as exc:
            self.manager.state["enabled"][category] = old_enabled
            rollback_errors = self._rollback_entries(entries)
            try:
                manifest_path.unlink(missing_ok=True)
            except OSError as unlink_exc:
                rollback_errors.append(f"{manifest_path}: {unlink_exc}")
            if rollback_errors:
                logger.error(
                    "部署回滚不完整 category=%s id=%s errors=%s",
                    category, mod_id, "; ".join(rollback_errors[:10]),
                )
                raise ManagerError(
                    f"部署失败：{exc}；回滚时仍有 {len(rollback_errors)} 个文件未能恢复："
                    + "; ".join(rollback_errors[:3])
                ) from exc
            logger.error("部署失败并已回滚 category=%s id=%s: %s", category, mod_id, exc)
            if isinstance(exc, ManagerError):
                raise
            raise ManagerError(f"部署失败且已回滚: {exc}") from exc
        logger.info(
            "enable_loose category=%s id=%s files=%d", category, mod_id, len(entries)
        )

    def _undeploy_loose_files(
        self, category: str, mod_id: str, update_state: bool = True
    ) -> None:
        manifest_path = self._deploy_manifest_path(category, mod_id)
        manifest = read_json(manifest_path, None)
        if isinstance(manifest, dict):
            manifest_entries = manifest.get("entries") or []

            def restore_one(ent: dict[str, Any]) -> str | None:
                target_raw = str(ent.get("target") or "")
                if not target_raw:
                    return "部署清单条目缺少 target"
                target = Path(target_raw)
                backup = Path(str(ent.get("backup") or "")) if ent.get("backup") else None
                try:
                    if target.exists():
                        target.unlink()
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    return f"{target}: 无法移除部署文件 ({exc})"
                if ent.get("original_existed"):
                    if backup and backup.is_file():
                        try:
                            atomic_copy2(backup, target)
                        except OSError as exc:
                            return f"{target}: 还原原版备份失败 ({exc})"
                    else:
                        return f"{target}: 原版备份缺失 ({backup})"
                return None

            restore_errors: list[str] = []
            if len(manifest_entries) <= 100:
                for ent in manifest_entries:
                    err = restore_one(ent)
                    if err:
                        restore_errors.append(err)
            else:
                workers = min(24, (os.cpu_count() or 4) * 2)
                with ThreadPoolExecutor(max_workers=workers) as ex:
                    for err in ex.map(restore_one, manifest_entries):
                        if err:
                            restore_errors.append(err)
            if restore_errors:
                logger.error(
                    "还原失败 category=%s id=%s errors=%s",
                    category, mod_id, "; ".join(restore_errors[:10]),
                )
                raise ManagerError(
                    f"还原失败，已保留部署清单以便重试（涉及 {len(restore_errors)} 个文件）："
                    + "; ".join(restore_errors[:3])
                )
            try:
                manifest_path.unlink(missing_ok=True)
            except OSError as exc:
                raise ManagerError(f"无法删除部署清单 {manifest_path}: {exc}") from exc
        if update_state and mod_id in self.manager.state["enabled"].get(category, []):
            self.manager.state["enabled"][category].remove(mod_id)
            try:
                self._save_state()
            except OSError as exc:
                self.manager.state["enabled"][category].append(mod_id)
                raise ManagerError(f"保存停用状态失败: {exc}") from exc
        logger.info("undeploy category=%s id=%s", category, mod_id)

    def enable_media(self, mod_id: str) -> None:
        self._enable_loose("media", mod_id)

    def disable_media(self, mod_id: str) -> None:
        self._undeploy_loose_files("media", mod_id)
        self.manager.refresh()

    def enable_sound(self, mod_id: str) -> None:
        self._enable_loose("sound", mod_id)

    def disable_sound(self, mod_id: str) -> None:
        self._undeploy_loose_files("sound", mod_id)
        self.manager.refresh()

    # ---------------------------------------------------------- unified APIs
    def enable(self, mod_id: str) -> None:
        item = self.manager.get_item(mod_id)
        if item.category == "addons":
            self.enable_addon(mod_id)
        elif item.category == "media":
            self.enable_media(mod_id)
        elif item.category == "sound":
            self.enable_sound(mod_id)
        else:
            raise ManagerError(f"未知分类: {item.category}")

    def disable(self, mod_id: str) -> None:
        item = self.manager.get_item(mod_id)
        if item.category == "addons":
            self.disable_addon(mod_id)
        elif item.category == "media":
            self._undeploy_loose_files("media", mod_id)
        elif item.category == "sound":
            self._undeploy_loose_files("sound", mod_id)
        else:
            raise ManagerError(f"未知分类: {item.category}")

    def restore_all(self) -> None:
        failures: list[str] = []
        for c in ("sound", "media"):
            for mid in list(self.manager.enabled_ids(c)):
                try:
                    self._undeploy_loose_files(c, mid)
                except Exception as exc:
                    failures.append(f"{c}/{mid}: {exc}")
        for mid in list(self.manager.enabled_ids("addons")):
            try:
                self.disable_addon(mid)
            except Exception as exc:
                failures.append(f"addons/{mid}: {exc}")
        if failures:
            try:
                self._save_state()
            except OSError:
                pass
            logger.error("restore_all partial failure: %s", "; ".join(failures[:10]))
            raise ManagerError(
                f"还原过程中有 {len(failures)} 项失败：" + "; ".join(failures[:3])
            )
        for c in CATEGORIES:
            self.manager.state["enabled"][c] = []
        self._save_state()
        self._invalidate_external()
        logger.info("restore_all completed")

    def deployed_summary(self) -> dict[str, Any]:
        out: dict[str, Any] = {"addons": [], "media": [], "sound": [], "backup_files": 0}
        for c in CATEGORIES:
            for mid in self.manager.enabled_ids(c):
                it = self.manager.items.get(mid)
                if it:
                    out[c].append({"id": mid, "name": it.title if c == "addons" else it.name})
        for c in CATEGORIES:
            bdir = self.backup_dir / c
            if bdir.is_dir():
                out["backup_files"] += sum(1 for p in bdir.rglob("*") if p.is_file())
        return out
