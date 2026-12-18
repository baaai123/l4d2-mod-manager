"""Pack folder classification rules and conflict path categories."""
from __future__ import annotations

import re
from pathlib import Path

from .constants import KNOWN_TAGS

CHARACTER_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("Bill", re.compile(r"(?i)(?<![a-z])bill(?![a-z])|比尔")),
    ("Coach", re.compile(r"(?i)(?<![a-z])coach(?![a-z])|教练")),
    ("Ellis", re.compile(r"(?i)(?<![a-z])ellis(?![a-z])|埃利斯")),
    ("Francis", re.compile(r"(?i)(?<![a-z])francis(?![a-z])|弗朗西斯")),
    ("Louis", re.compile(r"(?i)(?<![a-z])louis(?![a-z])|路易斯")),
    ("Nick", re.compile(r"(?i)(?<![a-z])nick(?![a-z])|尼克")),
    ("Rochelle", re.compile(r"(?i)(?<![a-z])rochelle(?![a-z])|罗雪儿|罗谢尔")),
    ("Zoey", re.compile(r"(?i)(?<![a-z])zoey(?![a-z])|佐伊")),
]

INFECTED_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("Boomer", re.compile(r"(?i)boomer|吐酸")),
    ("Charger", re.compile(r"(?i)charger")),
    ("Hunter", re.compile(r"(?i)hunter")),
    ("Jockey", re.compile(r"(?i)jockey")),
    ("Smoker", re.compile(r"(?i)smock|smoker|烟鬼")),
    ("Spitter", re.compile(r"(?i)spitter")),
    ("Tank", re.compile(r"(?i)tank|坦克")),
    ("Witch", re.compile(r"(?i)witch")),
    ("高亮", re.compile(r"高亮")),
]


def clean_dir_name(name: str) -> str:
    s = re.sub(r"\s*求生之路[-_ ]?GMOD\s*$", "", name.strip(), flags=re.I).strip()
    s = re.sub(r"^[【\[]+|[】\]]+$", "", s).strip()
    return s or name.strip()


def detect_character(name: str) -> str:
    for char, pat in CHARACTER_PATTERNS:
        if pat.search(name or ""):
            return char
    return ""


def detect_infected(name: str) -> str:
    for kind, pat in INFECTED_PATTERNS:
        if pat.search(name or ""):
            return kind
    return ""


def infer_category_path(category: str, source: str, filename: str = "") -> list[str]:
    """Derive a multi-level category path from the pack's folder layout."""
    if category == "media":
        return ["Media 主页视频"]
    if category == "sound":
        return ["Sound 语音"]
    src_raw = (source or filename or "").replace("\\", "/")
    src = Path(src_raw)
    parts = [p for p in src.parts if p not in ("/", "\\")]
    dir_parts = parts[:-1] if src.suffix else parts
    name = filename or src.name
    raw_dirs: list[str] = []
    if "新建文件夹" in dir_parts:
        idx = dir_parts.index("新建文件夹")
        raw_dirs = [p for p in dir_parts[idx + 1:] if p and p not in (".",)]
    else:
        for k in KNOWN_TAGS:
            if k in dir_parts:
                idx = dir_parts.index(k)
                raw_dirs = [p for p in dir_parts[idx:] if p and p not in (".",)]
                break
    if raw_dirs:
        path = [raw_dirs[0]] + [clean_dir_name(p) for p in raw_dirs[1:] if p]
    else:
        if name.startswith("特感") or ("特感" in name and name.lower().endswith(".vpk")):
            path = ["特感"]
        elif "海报" in name:
            path = ["加载"]
        else:
            path = ["未分类"]
    if path[0] == "人物":
        char = detect_character(name)
        if char:
            if not any(p.lower() == char.lower() for p in path[1:]):
                path = [path[0], char] + path[1:]
        elif len(path) == 1:
            path.append("通用")
    elif path[0] == "特感":
        kind = detect_infected(name)
        if kind and not any(p.lower() == kind.lower() for p in path[1:]):
            path = [path[0], kind] + path[1:]
    return [p for p in path if p] or ["未分类"]


def infer_tag(category: str, source: str, filename: str = "") -> tuple[str, str]:
    """Backward-compatible helper: (first_level, joined_subgroups)."""
    path = infer_category_path(category, source, filename)
    return path[0], "/".join(path[1:])


def classify_conflict(path: str) -> str:
    p = path.lower()
    if p.startswith("models/"):
        return "模型"
    if p.startswith("materials/"):
        return "贴图/材质"
    if p.startswith("scripts/") or p.startswith("resource/"):
        return "脚本"
    if p.startswith("sound/"):
        return "音效/语音"
    if p.startswith("media/"):
        return "媒体"
    if p.startswith("particles/"):
        return "粒子"
    if p.startswith("maps/"):
        return "地图"
    return "其他"


def media_slot(rel: str) -> str:
    base = rel.replace("\\", "/").rsplit("/", 1)[-1].lower()
    m = re.match(r"l4d2_background0*(\d+)\.bik$", base)
    if m:
        return f"background{int(m.group(1)):02d}"
    stem = base.rsplit(".", 1)[0]
    return stem or base
