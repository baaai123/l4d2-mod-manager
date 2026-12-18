"""Preview/decode helpers: addoninfo, images/VTF, audio metadata, Bink via FFmpeg."""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import wave
from dataclasses import dataclass, asdict
from typing import Optional

from .constants import AUDIO_EXTS as AUDIO_EXTENSIONS
from .constants import IMAGE_EXTS as IMAGE_EXTENSIONS
from .constants import TEXT_EXTS as TEXT_EXTENSIONS
from .constants import VIDEO_EXTS
from .constants import VIDEO_EXTS as VIDEO_EXTENSIONS
from .vdf import parse_addoninfo
from .vpk import decode_text


def file_ext(path: str) -> str:
    base = path.replace("\\", "/").rsplit("/", 1)[-1]
    return base.rsplit(".", 1)[-1].lower() if "." in base else ""


_ffmpeg_resolved: Optional[str] = None
_ffmpeg_source = "unset"


def reset_ffmpeg_cache() -> None:
    global _ffmpeg_resolved, _ffmpeg_source
    _ffmpeg_resolved = None
    _ffmpeg_source = "unset"


def ffmpeg_path() -> Optional[str]:
    """Resolve ffmpeg from PATH first, then from bundled imageio-ffmpeg.

    Installing requirements installs imageio-ffmpeg, so Bink preview works out
    of the box on Windows without a separate system FFmpeg installation.
    """
    global _ffmpeg_resolved, _ffmpeg_source
    if _ffmpeg_resolved is not None:
        return _ffmpeg_resolved or None
    p = shutil.which("ffmpeg")
    if p:
        _ffmpeg_resolved = p
        _ffmpeg_source = "PATH"
        return p
    try:
        import imageio_ffmpeg  # type: ignore
        p = imageio_ffmpeg.get_ffmpeg_exe()
        if p and os.path.isfile(p):
            _ffmpeg_resolved = p
            _ffmpeg_source = "bundled"
            return p
    except Exception:
        pass
    _ffmpeg_resolved = ""
    _ffmpeg_source = "missing"
    return None


def ffmpeg_source() -> str:
    ffmpeg_path()
    return _ffmpeg_source


def ffprobe_path() -> Optional[str]:
    return shutil.which("ffprobe")


def _parse_ffmpeg_stderr(text: str) -> Optional[dict]:
    """Fallback metadata when ffprobe is unavailable (bundled ffmpeg only)."""
    pairs = {"format": {}, "streams": []}
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if m:
        h, mi, sec = int(m.group(1)), int(m.group(2)), float(m.group(3))
        pairs["format"]["duration"] = str(h * 3600 + mi * 60 + sec)
    stream: dict = {}
    vm = re.search(r"Video:\s*([^,\s]+)", text)
    if vm:
        stream["codec_name"] = vm.group(1)
        rm = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", text)
        if rm:
            stream["width"] = int(rm.group(1))
            stream["height"] = int(rm.group(2))
    am = re.search(r"Audio:\s*([^,\s]+)", text)
    if am:
        stream.setdefault("codec_name", am.group(1))
        sr = re.search(r"(\d+)\s*Hz", text)
        if sr:
            stream["sample_rate"] = int(sr.group(1))
        cm = re.search(r"Audio:.*?Hz,\s*([^,\n]+)", text)
        if cm:
            ch = cm.group(1).strip().lower()
            if ch.startswith("mono"):
                stream["channels"] = 1
            elif ch.startswith("stereo"):
                stream["channels"] = 2
            else:
                nm = re.match(r"(\d+)", ch)
                if nm:
                    stream["channels"] = int(nm.group(1))
        bm = re.search(r"Audio:.*?(\d+)\s*kb/s", text)
        if bm:
            stream["bits_per_sample"] = 0
    if stream:
        pairs["streams"].append(stream)
    return pairs if pairs["streams"] or pairs["format"] else None


def _probe_media_file(path: str) -> Optional[dict]:
    probe = ffprobe_path()
    if probe:
        try:
            out = subprocess.run(
                [probe, "-v", "error", "-show_entries",
                 "format=duration:stream=width,height,codec_name,sample_rate,channels,bits_per_sample",
                 "-of", "json", path],
                capture_output=True, timeout=20, check=False,
            )
            if out.returncode == 0 and out.stdout:
                return json.loads(out.stdout.decode("utf-8", "replace"))
        except Exception:
            pass
    ff = ffmpeg_path()
    if ff:
        try:
            out = subprocess.run(
                [ff, "-hide_banner", "-i", path],
                capture_output=True, timeout=20, check=False,
            )
            text = (out.stderr or b"").decode("utf-8", "replace")
            return _parse_ffmpeg_stderr(text)
        except Exception:
            pass
    return None


# ------------------------------------------------------------------- images
def decode_image_bytes(data: bytes, ext: Optional[str] = None) -> "PIL.Image.Image":
    """Decode common images and Valve VTF into a PIL RGBA/RGB image."""
    from PIL import Image

    ext = (ext or "").lower().lstrip(".")
    if ext == "vtf" or data[:4] == b"VTF\x00":
        return decode_vtf_bytes(data)
    img = Image.open(io.BytesIO(data))
    img.load()
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA")
    return img


def decode_vtf_bytes(data: bytes):
    """Decode VTF via srctools (supports VTF 7.2-7.5, DXT/BGRA etc.)."""
    from srctools import vtf

    tex = vtf.VTF.read(io.BytesIO(data))
    if vtf.VTFFlags.ENVMAP in tex.flags:
        frame = tex.get(side=vtf.CubeSide.RIGHT, mipmap=0)
    else:
        frame = tex.get(mipmap=0)
    return frame.to_PIL()


def pil_to_png_bytes(img) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def make_thumbnail_bytes(data: bytes, ext: str, max_side: int = 320) -> bytes:
    img = decode_image_bytes(data, ext)
    img.thumbnail((max_side, max_side))
    return pil_to_png_bytes(img)


# -------------------------------------------------------------------- audio
@dataclass
class AudioInfo:
    format: str = ""
    sample_rate: int = 0
    channels: int = 0
    bits: int = 0
    duration: float = 0.0
    size: int = 0


def _audio_info_wav(data: bytes) -> Optional[AudioInfo]:
    try:
        with wave.open(io.BytesIO(data), "rb") as w:
            frames = w.getnframes()
            rate = w.getframerate() or 1
            return AudioInfo(
                format="WAV",
                sample_rate=rate,
                channels=w.getnchannels(),
                bits=w.getsampwidth() * 8,
                duration=frames / float(rate),
                size=len(data),
            )
    except Exception:
        return None


def _ffprobe_bytes(data: bytes, suffix: str) -> Optional[dict]:
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(suffix=suffix)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        return _probe_media_file(tmp)
    except Exception:
        return None
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def audio_info_bytes(data: bytes, filename: str = "audio.wav") -> AudioInfo:
    ext = file_ext(filename)
    if ext in ("wav", "") or data[:4] == b"RIFF":
        info = _audio_info_wav(data)
        if info:
            return info
    info = AudioInfo(format=ext.upper(), size=len(data))
    meta = _ffprobe_bytes(data, "." + (ext or "mp3"))
    if meta:
        streams = meta.get("streams") or []
        if streams:
            s = streams[0]
            info.sample_rate = int(s.get("sample_rate") or 0)
            info.channels = int(s.get("channels") or 0)
            info.bits = int(s.get("bits_per_sample") or 0)
            info.format = (s.get("codec_name") or ext).upper()
        try:
            info.duration = float((meta.get("format") or {}).get("duration") or 0)
        except (TypeError, ValueError):
            pass
    return info


def audio_info_file(path: str) -> AudioInfo:
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return AudioInfo()
    return audio_info_bytes(data, os.path.basename(path))


# -------------------------------------------------------------------- video
@dataclass
class VideoInfo:
    width: int = 0
    height: int = 0
    duration: float = 0.0
    codec: str = ""
    size: int = 0


def video_info_file(path: str) -> VideoInfo:
    info = VideoInfo(size=os.path.getsize(path) if os.path.exists(path) else 0)
    meta = _probe_media_file(path)
    if meta:
        streams = meta.get("streams") or []
        if streams:
            s = streams[0]
            info.width = int(s.get("width") or 0)
            info.height = int(s.get("height") or 0)
            info.codec = s.get("codec_name") or ""
        try:
            info.duration = float((meta.get("format") or {}).get("duration") or 0)
        except (TypeError, ValueError):
            pass
    return info


_thumb_cache: dict[tuple, bytes] = {}


def video_thumbnail_png(path: str, at_ratio: float = 0.2, max_width: int = 480) -> Optional[bytes]:
    ff = ffmpeg_path()
    if not ff:
        return None
    try:
        st = os.stat(path)
        key = (os.path.abspath(path), st.st_mtime_ns, st.st_size, round(at_ratio, 2), max_width)
    except OSError:
        return None
    if key in _thumb_cache:
        return _thumb_cache[key]
    info = video_info_file(path)
    at = max(0.0, min((info.duration or 0) * at_ratio, max(0.0, (info.duration or 0) - 0.1)))
    cmd = [ff, "-v", "error", "-ss", f"{at:.3f}", "-i", path,
           "-frames:v", "1", "-vf", f"scale={max_width}:-2",
           "-f", "image2pipe", "-vcodec", "png", "-"]
    try:
        out = subprocess.run(cmd, capture_output=True, timeout=30, check=False)
    except Exception:
        return None
    if out.returncode != 0 or not out.stdout:
        return None
    _thumb_cache[key] = out.stdout
    return out.stdout


def open_video_stream(path: str, max_width: int = 640, fps: int = 15):
    """Start ffmpeg decoding raw RGB24 frames; returns (proc, width, height) or None."""
    ff = ffmpeg_path()
    if not ff:
        return None
    info = video_info_file(path)
    if not info.width or not info.height:
        return None
    w = max_width
    h = int(round(info.height * (w / float(info.width)) / 2.0) * 2)
    if h <= 0:
        h = 2
    cmd = [ff, "-v", "error", "-i", path, "-vf", f"scale={w}:{h}",
           "-r", str(fps), "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"]
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except Exception:
        return None
    return proc, w, h


# ----------------------------------------------------------------- addoninfo
def parse_addoninfo_text(text: str) -> dict[str, str]:
    info = parse_addoninfo(text)
    aliases = {
        "title": ("addontitle", "title"),
        "author": ("addonauthor", "author"),
        "description": ("addondescription", "description", "desc"),
        "version": ("addonversion", "version"),
        "tags": ("addontag", "tags"),
    }

    def pick(names):
        for n in names:
            if n in info and info[n]:
                return info[n]
        return ""

    return {
        "title": pick(aliases["title"]),
        "author": pick(aliases["author"]),
        "description": pick(aliases["description"]),
        "version": pick(aliases["version"]),
        "tags": pick(aliases["tags"]),
        "raw": info,
    }


def decode_text_bytes(data: bytes) -> str:
    return decode_text(data)


def audio_info_to_dict(info: AudioInfo) -> dict:
    return asdict(info)
