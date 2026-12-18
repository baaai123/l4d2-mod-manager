"""Shared display formatting helpers."""
from __future__ import annotations

import html

from ..vpk import normalize_path
from .theme import Colors


def fmt_size(n: int | float | None) -> str:
    if n is None:
        return "-"
    value = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            if unit == "B":
                return f"{int(value)} B"
            return f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{value:.1f} TB"


def esc(s: object) -> str:
    return html.escape(str(s or ""))


def esc_wrap(s: object) -> str:
    """HTML-escape and insert zero-width break opportunities in long paths."""
    t = esc(s)
    for ch in ("/", "_", "-", "."):
        t = t.replace(ch, ch + "\u200b")
    return t


def split_path_html(path: str) -> str:
    """Basename bold + parent directory small muted, breaking anywhere."""
    p = normalize_path(path)
    if "/" in p:
        parent, base = p.rsplit("/", 1)
        parent += "/"
    else:
        parent, base = "", p
    out = f"<b>{esc_wrap(base)}</b>"
    if parent:
        out += f"<br><span style='color:{Colors.MUTED};font-size:11px'>{esc_wrap(parent)}</span>"
    return out
