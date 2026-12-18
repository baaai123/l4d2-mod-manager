"""Application configuration and game/Steam/HLMV path discovery."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Callable, Optional

from .logging_utils import get_logger
from .models import atomic_write_json, read_json

logger = get_logger("config")


def _is_l4d2_dir(p: Path) -> bool:
    return (p / "addons").is_dir() or (p / "gameinfo.txt").is_file() or p.name.lower() == "left4dead2"


def _normalize_game_root(p: Path) -> Path:
    if p.name.lower() != "left4dead2" and (p / "left4dead2").is_dir():
        return p / "left4dead2"
    return p


def detect_game_root() -> Optional[str]:
    env = os.environ.get("L4D2_GAME_ROOT")
    if env and _is_l4d2_dir(Path(env)):
        return str(_normalize_game_root(Path(env)))
    rels = [
        "steam/steamapps/common/Left 4 Dead 2/left4dead2",
        "Steam/steamapps/common/Left 4 Dead 2/left4dead2",
        "SteamLibrary/steamapps/common/Left 4 Dead 2/left4dead2",
        "Games/Steam/steamapps/common/Left 4 Dead 2/left4dead2",
        "Program Files (x86)/Steam/steamapps/common/Left 4 Dead 2/left4dead2",
        "Program Files/Steam/steamapps/common/Left 4 Dead 2/left4dead2",
    ]
    if os.name == "nt":
        roots = [f"{d}:/" for d in "CDEFGH"]
    else:
        roots = [f"/mnt/{d}/" for d in "cdefgh"]
    for root in roots:
        for rel in rels:
            p = Path(root) / rel
            if _is_l4d2_dir(p):
                return str(p)
    return None


def detect_pack_root(app_root: Path) -> Optional[str]:
    if app_root.name.lower() == "manager":
        parent = app_root.parent
        if (parent / "media").is_dir() or (parent / "sound").is_dir() or any(parent.glob("*.vpk")):
            return str(parent)
    return None


def _norm_abs(p: str | os.PathLike[str]) -> str:
    return os.path.normcase(os.path.abspath(os.fspath(p)))


def steam_library_roots() -> list[Path]:
    """Best-effort discovery of Steam library folders (Windows + WSL paths)."""
    roots: list[Path] = []
    cands: list[Path] = []
    env_steam = os.environ.get("STEAM_PATH")
    if env_steam:
        cands.append(Path(env_steam))
    if os.name == "nt":
        for drive in "CDEFGH":
            cands.append(Path(f"{drive}:/Steam"))
            cands.append(Path(f"{drive}:/Program Files (x86)/Steam"))
            cands.append(Path(f"{drive}:/Program Files/Steam"))
    else:
        for drive in "cdefgh":
            cands.append(Path(f"/mnt/{drive}/Steam"))
            cands.append(Path(f"/mnt/{drive}/steam"))
            cands.append(Path(f"/mnt/{drive}/Program Files (x86)/Steam"))
            cands.append(Path(f"/mnt/{drive}/Program Files/Steam"))
    seen: set[str] = set()
    for c in cands:
        if not c.is_dir():
            continue
        lf = c / "steamapps" / "libraryfolders.vdf"
        if lf.is_file():
            try:
                text = lf.read_text(encoding="utf-8", errors="replace")
                for m in re.finditer(r'"path"\s+"([^"]+)"', text):
                    p = Path(m.group(1).replace("\\\\", "\\"))
                    try:
                        if p.is_dir() and _norm_abs(p) not in seen:
                            roots.append(p)
                            seen.add(_norm_abs(p))
                    except OSError:
                        pass
            except OSError:
                pass
        if _norm_abs(c) not in seen:
            roots.append(c)
            seen.add(_norm_abs(c))
    return roots


HLMV_REL_PATHS: tuple[str, ...] = (
    "steamapps/common/Source SDK Base 2013 Multiplayer/bin/hlmv.exe",
    "steamapps/common/Source SDK Base 2013 Multiplayer/bin/x64/hlmv.exe",
    "steamapps/common/Source SDK Base 2013 Multiplayer/bin/hlmv",
    "steamapps/common/Source SDK Base 2013 Singleplayer/bin/hlmv.exe",
    "steamapps/common/Source SDK Base 2013 Singleplayer/bin/hlmv",
    "steamapps/common/Source SDK/bin/orangebox/bin/hlmv.exe",
    "steamapps/common/Source SDK/bin/hlmv.exe",
    "steamapps/common/Half-Life 2/bin/hlmv.exe",
)


def find_hlmv(
    configured: Optional[str] = None,
    extra_dirs: Optional[list[Path]] = None,
    *,
    roots_provider: Optional[Callable[[], list[Path]]] = None,
) -> Optional[Path]:
    """Locate a Half-Life Model Viewer executable."""
    if configured:
        p = Path(configured)
        if p.is_file():
            return p
    candidates: list[Path] = []
    if extra_dirs:
        for d in extra_dirs:
            candidates.extend(sorted(d.rglob("hlmv.exe")) if d.is_dir() else [])
            candidates.extend(sorted(d.rglob("hlmv")) if d.is_dir() else [])
    roots = roots_provider() if roots_provider is not None else steam_library_roots()
    for root in roots:
        for rel in HLMV_REL_PATHS:
            p = root / rel
            if p.is_file():
                return p
    for p in candidates:
        if p.is_file():
            return p
    return None


class Config:
    """Persistent config with backward-compatible JSON keys."""

    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.path = self.data_dir / "config.json"
        loaded = read_json(self.path, {})
        self.data: dict = loaded if isinstance(loaded, dict) else {}
        if "game_root" not in self.data:
            self.data["game_root"] = detect_game_root() or ""
        if "pack_root" not in self.data:
            app_root = Path(__file__).resolve().parent.parent
            self.data["pack_root"] = detect_pack_root(app_root) or ""

    @property
    def game_root(self) -> Optional[Path]:
        g = self.data.get("game_root") or ""
        return Path(g) if g else None

    @property
    def pack_root(self) -> Optional[Path]:
        p = self.data.get("pack_root") or ""
        return Path(p) if p else None

    def _commit(self, key: str, value: object) -> None:
        old = self.data.get(key, None)
        had_old = key in self.data
        self.data[key] = value
        try:
            self.save()
        except OSError:
            if had_old:
                self.data[key] = old
            else:
                self.data.pop(key, None)
            raise

    def set_game_root(self, path: str) -> None:
        new_value = str(_normalize_game_root(Path(path)))
        self._commit("game_root", new_value)
        logger.info("game_root -> %s", new_value)

    def set_pack_root(self, path: str) -> None:
        new_value = str(Path(path))
        self._commit("pack_root", new_value)
        logger.info("pack_root -> %s", new_value)

    @property
    def dev_mode(self) -> bool:
        return bool(self.data.get("dev_mode", False))

    def set_dev_mode(self, enabled: bool) -> None:
        self._commit("dev_mode", bool(enabled))

    @property
    def model_viewer_path(self) -> str:
        return str(self.data.get("model_viewer_path") or "")

    def set_model_viewer_path(self, path: str) -> None:
        new_value = str(path or "")
        self._commit("model_viewer_path", new_value)
        logger.info("model_viewer_path -> %s", new_value)

    def save(self) -> None:
        atomic_write_json(self.path, self.data)
