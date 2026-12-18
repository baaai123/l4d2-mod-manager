"""Lightweight mod studio: VTF encoding, image fitting, audio conversion, VMT tweaks, VPK packaging."""
from __future__ import annotations

import io
import os
import re
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Optional

from PIL import Image, ImageOps

from . import preview
from .vpk import write_vpk

VTF_VERSIONS = {"7.4": (7, 4), "7.2": (7, 2)}
VTF_FORMATS = ["auto", "DXT1", "DXT5", "BGRA8888"]
RESOLUTIONS = ["自动 (按原图)", "256", "512", "1024", "2048"]
FIT_MODES = ["居中留边 (contain)", "裁切铺满 (cover)", "拉伸 (stretch)", "原样不缩放"]


def next_power_of_two(n: int, cap: int = 4096) -> int:
    if n <= 1:
        return 1
    p = 1 << (n - 1).bit_length()
    return min(p, cap)


def image_has_alpha(img: Image.Image) -> bool:
    if img.mode not in ("RGBA", "LA", "PA"):
        return False
    alpha = img.getchannel("A")
    lo, hi = alpha.getextrema()
    return lo < 255


def process_image(
    img: Image.Image,
    target_w: Optional[int],
    target_h: Optional[int],
    fit_mode: str = FIT_MODES[0],
    bg=(0, 0, 0, 0),
) -> Image.Image:
    """Convert to RGBA, apply fit mode and resize to power-of-two target."""
    img = img.convert("RGBA")
    if target_w is None:
        target_w = next_power_of_two(img.width)
    if target_h is None:
        target_h = next_power_of_two(img.height)
    target_w = next_power_of_two(int(target_w))
    target_h = next_power_of_two(int(target_h))
    if "原样" in fit_mode:
        if img.width != target_w or img.height != target_h:
            return img.resize((target_w, target_h), Image.Resampling.LANCZOS)
        return img
    if "拉伸" in fit_mode:
        return img.resize((target_w, target_h), Image.Resampling.LANCZOS)
    if "裁切" in fit_mode:
        return ImageOps.fit(img, (target_w, target_h), method=Image.Resampling.LANCZOS)
    # contain (letterbox)
    return ImageOps.pad(img, (target_w, target_h), method=Image.Resampling.LANCZOS, color=bg)


def add_black_border(img: Image.Image, px: int = 8) -> Image.Image:
    img = img.convert("RGBA")
    out = Image.new("RGBA", img.size, (0, 0, 0, 255))
    inner = img.resize((max(1, img.width - 2 * px), max(1, img.height - 2 * px)), Image.Resampling.LANCZOS)
    out.paste(inner, (px, px), inner)
    return out


def auto_format(target_path: str, img: Image.Image, override: str = "auto") -> str:
    if override and override != "auto":
        return override
    tp = (target_path or "").lower()
    if "/vgui/" in tp or "/hud/" in tp or "/icons/" in tp or tp.startswith("materials/vgui/"):
        return "BGRA8888"
    return "DXT5" if image_has_alpha(img) else "DXT1"


def encode_vtf(
    img: Image.Image,
    *,
    version: str | tuple[int, int] = "7.4",
    fmt: str = "auto",
    target_path: str = "",
    no_mip: bool = True,
    clamp_s: bool = True,
    clamp_t: bool = True,
    fit_mode: str = FIT_MODES[0],
    target_w: Optional[int] = None,
    target_h: Optional[int] = None,
    black_border: int = 0,
) -> tuple[bytes, dict]:
    """Encode PIL image to a L4D2-safe VTF (7.2/7.4, DXT1/DXT5/BGRA8888)."""
    from srctools import vtf

    src_has_alpha = image_has_alpha(img.convert("RGBA"))
    bg = (0, 0, 0, 0) if src_has_alpha else (0, 0, 0, 255)
    processed = process_image(img, target_w, target_h, fit_mode, bg=bg)
    if black_border > 0:
        processed = add_black_border(processed, black_border)
    out_w, out_h = processed.size
    fmt_name = auto_format(target_path, processed, fmt)
    fmt_enum = {
        "DXT1": vtf.ImageFormats.DXT1,
        "DXT5": vtf.ImageFormats.DXT5,
        "BGRA8888": vtf.ImageFormats.BGRA8888,
    }[fmt_name]
    ver = VTF_VERSIONS.get(version, version)
    if ver not in ((7, 2), (7, 4)):
        ver = (7, 4)
    flags = vtf.VTFFlags.EMPTY
    if no_mip:
        flags |= vtf.VTFFlags.NO_MIP
    if clamp_s:
        flags |= vtf.VTFFlags.CLAMP_S
    if clamp_t:
        flags |= vtf.VTFFlags.CLAMP_T
    tex = vtf.VTF(
        processed.width,
        processed.height,
        version=ver,
        fmt=fmt_enum,
        flags=flags,
    )
    frame = tex.get(mipmap=0)
    try:
        frame.copy_from(processed.tobytes(), vtf.ImageFormats.RGBA8888)
        if not no_mip:
            try:
                tex.compute_mipmaps()
            except Exception:
                pass
        buf = io.BytesIO()
        tex.save(buf, version=ver)
        data = buf.getvalue()
    finally:
        try:
            processed.close()
        except Exception:
            pass
    info = {
        "width": out_w,
        "height": out_h,
        "format": fmt_name,
        "version": f"{ver[0]}.{ver[1]}",
        "no_mip": bool(no_mip),
        "clamp_s": bool(clamp_s),
        "clamp_t": bool(clamp_t),
        "size": len(data),
    }
    return data, info


def decode_vtf(data: bytes) -> Image.Image:
    return preview.decode_image_bytes(data, "vtf")


def template_png_bytes(vtf_data: bytes) -> bytes:
    img = decode_vtf(vtf_data)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def addoninfo_text(
    title: str,
    author: str = "",
    description: str = "",
    version: str = "1.0",
    category: str = "",
) -> str:
    desc = (description or "").replace('"', "'").replace("\r", "").replace("\n", "\\n")
    return (
        '"AddonInfo"\r\n{\r\n'
        '\taddonSteamAppID "550"\r\n'
        f'\taddonTitle "{title}"\r\n'
        f'\taddonAuthor "{author}"\r\n'
        f'\taddonVersion "{version}"\r\n'
        f'\taddonDescription "{desc}"\r\n'
        '\taddonContent_Skin "1"\r\n'
        + (f'\taddonTag "{category}"\r\n' if category else "")
        + '}\r\n'
    )


def make_cover_jpeg(img: Optional[Image.Image], size: tuple[int, int] = (256, 256)) -> bytes:
    if img is None:
        out = Image.new("RGB", size, (30, 34, 44))
    else:
        out = ImageOps.fit(img.convert("RGB"), size, method=Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, format="JPEG", quality=88)
    return buf.getvalue()


def package_addon(
    out_vpk: str | os.PathLike,
    *,
    title: str,
    author: str = "",
    description: str = "",
    category: str = "",
    files: dict[str, bytes],
    cover: Optional[bytes] = None,
) -> Path:
    out = Path(out_vpk)
    payload: dict[str, bytes] = {
        normalize_vpk_asset_path(k): v for k, v in files.items()
    }
    payload["addoninfo.txt"] = addoninfo_text(title, author, description, category=category).encode("utf-8")
    if cover is None:
        cover = make_cover_jpeg(None)
    payload["addonimage.jpg"] = cover
    out.parent.mkdir(parents=True, exist_ok=True)
    write_vpk(str(out), payload)
    return out


def normalize_vpk_asset_path(path: str) -> str:
    p = path.replace("\\", "/").lstrip("/")
    while "//" in p:
        p = p.replace("//", "/")
    return p


def make_texture_addon(
    out_vpk: str | os.PathLike,
    *,
    title: str,
    author: str = "",
    description: str = "",
    category: str = "",
    target_path: str,
    vtf_bytes: bytes,
    cover_img: Optional[Image.Image] = None,
) -> Path:
    files = {normalize_vpk_asset_path(target_path): vtf_bytes}
    cover = make_cover_jpeg(cover_img)
    return package_addon(
        out_vpk, title=title, author=author, description=description,
        category=category, files=files, cover=cover,
    )


# -------------------------------------------------------------------- audio
def wav_info_bytes(data: bytes) -> Optional[dict]:
    try:
        with wave.open(io.BytesIO(data), "rb") as w:
            rate = w.getframerate() or 1
            return {
                "channels": w.getnchannels(),
                "sample_rate": rate,
                "bits": w.getsampwidth() * 8,
                "frames": w.getnframes(),
                "duration": w.getnframes() / float(rate),
            }
    except Exception:
        return None


def convert_audio_to_wav(
    data: bytes,
    filename: str = "audio.mp3",
    *,
    reference_wav: Optional[bytes] = None,
    channels: Optional[int] = None,
    sample_rate: int = 44100,
    bit_depth: int = 16,
) -> tuple[bytes, dict]:
    """Decode mp3/flac/ogg/wav via FFmpeg to PCM 16-bit 44.1kHz WAV.

    Aligns channel count to reference_wav (original vanilla sound) when given,
    and returns duration comparison + booping warning.
    """
    ff = preview.ffmpeg_path()
    if not ff:
        raise RuntimeError("未找到 ffmpeg，无法转换音频")
    ref_info = wav_info_bytes(reference_wav) if reference_wav else None
    if channels is None:
        channels = (ref_info or {}).get("channels") or 1
    if sample_rate is None:
        sample_rate = (ref_info or {}).get("sample_rate") or 44100
    tmp_path = None
    try:
        fd, tmp_path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        cmd = [
            ff, "-y", "-v", "error", "-i", "pipe:0",
            "-ar", str(int(sample_rate)),
            "-ac", str(int(channels)),
            "-c:a", "pcm_s16le",
            "-f", "wav", tmp_path,
        ]
        try:
            proc = subprocess.run(cmd, input=data, capture_output=True, timeout=120, check=False)
        except Exception as exc:
            raise RuntimeError(f"FFmpeg 转换失败: {exc}") from exc
        if proc.returncode != 0:
            err = (proc.stderr or b"").decode("utf-8", "replace")
            raise RuntimeError(f"FFmpeg 转换失败: {err[:300]}")
        with open(tmp_path, "rb") as f:
            wav = f.read()
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
    info = wav_info_bytes(wav) or {}
    info["size"] = len(wav)
    warning = ""
    if ref_info:
        diff = abs(info.get("duration", 0.0) - ref_info.get("duration", 0.0))
        info["reference_duration"] = ref_info.get("duration", 0.0)
        info["duration_diff"] = diff
        if diff > 0.08:
            warning = (
                f"时长与原版相差 {diff:.2f} 秒（原版 {ref_info.get('duration', 0):.2f}s，"
                f"新音频 {info.get('duration', 0):.2f}s）。进游戏若出现刺啦爆音/杂音，"
                "请在控制台执行 snd_rebuildaudiocache 重建音频缓存或调整音频长度。"
            )
    return wav, {"info": info, "warning": warning, "reference": ref_info}


def make_audio_addon(
    out_vpk: str | os.PathLike,
    *,
    title: str,
    author: str = "",
    description: str = "",
    category: str = "",
    target_path: str,
    wav_bytes: bytes,
    cover_img: Optional[Image.Image] = None,
) -> Path:
    files = {normalize_vpk_asset_path(target_path): wav_bytes}
    cover = make_cover_jpeg(cover_img)
    return package_addon(
        out_vpk, title=title, author=author, description=description,
        category=category, files=files, cover=cover,
    )


# ---------------------------------------------------------------------- VMT
def tweak_vmt(
    text: str,
    *,
    selfillum: bool = False,
    color2: Optional[str] = None,
    no_phong: bool = False,
    remove_envmap: bool = False,
) -> str:
    lines = text.splitlines()
    def upsert(key: str, value: str):
        pat = re.compile(r'^\s*"?' + re.escape(key) + r'"?\s+"?.*"?\s*$', re.I)
        for i, ln in enumerate(lines):
            if pat.match(ln):
                lines[i] = f'\t"{key}" "{value}"'
                return
        # insert before final closing brace
        idx = len(lines)
        for i in range(len(lines) - 1, -1, -1):
            if lines[i].strip().startswith("}"):
                idx = i
                break
        lines.insert(idx, f'\t"{key}" "{value}"')
    if remove_envmap:
        lines = [ln for ln in lines if not re.search(r'"\s*\$envmap', ln, re.I)]
    if selfillum:
        upsert("$selfillum", "1")
    if color2:
        upsert("$color2", color2.strip())
    if no_phong:
        upsert("$phong", "0")
    out = "\n".join(lines)
    return out + ("\n" if text.endswith("\n") else "")


def make_vmt_addon(
    out_vpk: str | os.PathLike,
    *,
    title: str,
    author: str = "",
    description: str = "",
    category: str = "",
    target_path: str,
    vmt_text: str,
    cover_img: Optional[Image.Image] = None,
) -> Path:
    files = {normalize_vpk_asset_path(target_path): vmt_text.encode("utf-8")}
    cover = make_cover_jpeg(cover_img)
    return package_addon(
        out_vpk, title=title, author=author, description=description,
        category=category, files=files, cover=cover,
    )
