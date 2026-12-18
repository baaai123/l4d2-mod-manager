"""QThread workers for imports, scans, VTF/FFmpeg and video streaming."""
from __future__ import annotations

import time
from typing import Any, Callable

from PySide6.QtCore import QObject, QThread, Signal
from PySide6.QtGui import QImage

from .. import preview
from ..logging_utils import get_logger

logger = get_logger("ui.workers")


class TaskSignals(QObject):
    progress = Signal(int, int, str)
    succeeded = Signal(object)
    failed = Signal(str)
    done = Signal()


class TaskWorker(QThread):
    """Runs one callable off the GUI thread and reports via queued signals."""

    def __init__(
        self,
        fn: Callable[..., Any],
        *,
        with_progress: bool = False,
        title: str = "",
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.fn = fn
        self.with_progress = with_progress
        self.title = title
        self.signals = TaskSignals()

    def run(self) -> None:
        try:
            if self.with_progress:
                def emit_progress(done: int, total: int, message: str) -> None:
                    self.signals.progress.emit(int(done), int(total), str(message))

                result = self.fn(emit_progress)
            else:
                result = self.fn()
            self.signals.succeeded.emit(result)
        except Exception as exc:
            logger.exception("background task failed: %s", self.title or self.fn)
            self.signals.failed.emit(str(exc) or exc.__class__.__name__)
        finally:
            self.signals.done.emit()


class VideoStreamThread(QThread):
    """Decodes ffmpeg raw RGB frames in a thread for Bink playback."""

    frame_ready = Signal(QImage)
    failed = Signal(str)

    def __init__(self, path: str, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.path = path
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:
        started = preview.open_video_stream(self.path, max_width=640, fps=15)
        if not started:
            self.failed.emit("无法启动 FFmpeg 解码（未安装 ffmpeg 或视频无法识别）。")
            return
        proc, w, h = started
        frame_size = w * h * 3
        interval = 1.0 / 15.0
        t0 = time.perf_counter()
        count = 0
        try:
            while not self._stop:
                buf = b""
                while len(buf) < frame_size:
                    chunk = proc.stdout.read(frame_size - len(buf))
                    if not chunk:
                        break
                    buf += chunk
                if len(buf) < frame_size:
                    break
                img = QImage(buf, w, h, w * 3, QImage.Format.Format_RGB888).copy()
                self.frame_ready.emit(img)
                count += 1
                target = t0 + count * interval
                delay = target - time.perf_counter()
                if delay > 0:
                    time.sleep(min(delay, 0.2))
        finally:
            try:
                proc.terminate()
            except Exception:
                pass
            try:
                proc.wait(timeout=1)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
