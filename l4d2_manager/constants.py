"""Shared domain constants: paths, metadata whitelist and supported suffixes."""
from __future__ import annotations

CATEGORIES: tuple[str, ...] = ("addons", "media", "sound")

CATEGORY_LABELS: dict[str, str] = {
    "addons": "Addons (VPK)",
    "media": "Media (主页视频)",
    "sound": "Sound (散装语音)",
}

TARGET_SUBDIR: dict[str, str] = {
    "addons": "addons",
    "media": "media",
    "sound": "sound",
}

# Root-level addon metadata never participates in asset conflicts.
META_WHITELIST: frozenset[str] = frozenset({
    "addoninfo.txt",
    "addonimage.jpg",
    "addonimage.png",
    "addonimage.bmp",
    "addonimage.vtf",
})

CONFLICT_CATEGORY_ORDER: list[str] = [
    "模型",
    "贴图/材质",
    "脚本",
    "音效/语音",
    "媒体",
    "粒子",
    "界面资源",
    "地图",
    "其他",
]

# Preferred display order for the pack's own folder classification.
KNOWN_TAGS: list[str] = [
    "人物",
    "特感",
    "武器",
    "物品",
    "背景",
    "前置",
    "加载",
    "地图",
    "主菜单",
    "动作",
    "手电筒",
    "僵尸",
]
SPECIAL_TAGS: list[str] = ["Media 主页视频", "Sound 语音", "未分类"]
TAG_ORDER: list[str] = KNOWN_TAGS + SPECIAL_TAGS

# Supported suffixes shared by repository import, preview and conflict scans.
AUDIO_EXTS: set[str] = {"wav", "mp3", "ogg"}
VIDEO_EXTS: set[str] = {"bik"}
IMAGE_EXTS: set[str] = {"jpg", "jpeg", "png", "bmp", "tga", "vtf"}
TEXT_EXTS: set[str] = {
    "txt",
    "vmt",
    "nut",
    "cfg",
    "json",
    "xml",
    "ini",
    "vdf",
    "rad",
    "kv",
    "md",
    "lst",
    "inf",
    "res",
    "gma",
    "sqf",
    "lua",
}
MODEL_EXTS: set[str] = {"mdl", "vvd", "vtx", "dx90.vtx", "phy"}

# Files / directories skipped while scanning an integration pack.
SKIP_SCAN_DIRS: frozenset[str] = frozenset({".git", "__pycache__", ".venv", "venv"})

# Extra delay before an external program can observe a freshly extracted file.
LOG_MAX_BYTES: int = 1_000_000
LOG_BACKUP_COUNT: int = 3
