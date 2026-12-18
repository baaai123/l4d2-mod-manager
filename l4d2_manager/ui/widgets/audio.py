"""Small audio preview bar backed by QMediaPlayer (bytes or file)."""
from __future__ import annotations

import os

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSize, QUrl
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from ... import preview
from ..formatting import fmt_size
from ..theme import Colors
from .common import make_button


class AudioController(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.player = QMediaPlayer(self)
        self.audio_out = QAudioOutput(self)
        self.audio_out.setVolume(0.85)
        self.player.setAudioOutput(self.audio_out)
        self._buffer: QBuffer | None = None
        self._qbytes: QByteArray | None = None
        self._pending_bytes: bytes | None = None
        self._pending_name = ""
        self._pending_file: str | None = None
        self._source_loaded = False
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.btn_play = make_button("播放", icon_name="play", icon_color=Colors.TEXT)
        self.btn_stop = make_button("停止", icon_name="stop", icon_color=Colors.TEXT)
        self.btn_play.setIconSize(QSize(14, 14))
        self.btn_stop.setIconSize(QSize(14, 14))
        self.lbl_state = QLabel("")
        self.lbl_state.setObjectName("muted")
        self.lbl_state.setWordWrap(True)
        lay.addWidget(self.btn_play)
        lay.addWidget(self.btn_stop)
        lay.addWidget(self.lbl_state, 1)
        self.btn_play.clicked.connect(self.play)
        self.btn_stop.clicked.connect(self.stop)
        self.player.errorOccurred.connect(self._on_error)

    def load_bytes(self, data: bytes, filename: str) -> None:
        self.stop()
        self._clear_source()
        self._pending_bytes = data
        self._pending_name = filename
        self._pending_file = None
        self.lbl_state.setText(f"已载入 {fmt_size(len(data))} 音频（点击播放）")

    def load_file(self, path: str) -> None:
        self.stop()
        self._clear_source()
        self._pending_file = os.path.abspath(path)
        self._pending_bytes = None
        try:
            size = os.path.getsize(path)
        except OSError:
            size = 0
        self.lbl_state.setText(f"已载入 {fmt_size(size)} 音频（点击播放）")

    def _clear_source(self) -> None:
        self._source_loaded = False
        if self._buffer is not None:
            try:
                self._buffer.close()
            except Exception:
                pass
            self._buffer = None
        self._qbytes = None

    def _ensure_source(self) -> None:
        if self._source_loaded:
            return
        if self._pending_bytes is not None:
            ext = preview.file_ext(self._pending_name) or "wav"
            self._qbytes = QByteArray(self._pending_bytes)
            self._buffer = QBuffer(self)
            self._buffer.setData(self._qbytes)
            self._buffer.open(QIODevice.OpenModeFlag.ReadOnly)
            self.player.setSourceDevice(self._buffer, QUrl(f"preview.{ext}"))
        elif self._pending_file:
            self.player.setSource(QUrl.fromLocalFile(self._pending_file))
        self._source_loaded = True

    def play(self) -> None:
        if self._pending_bytes is None and not self._pending_file:
            return
        try:
            self._ensure_source()
            self.player.play()
        except Exception as exc:
            self.lbl_state.setText(f"播放失败: {exc}")

    def stop(self) -> None:
        try:
            self.player.stop()
        except Exception:
            pass

    def release(self) -> None:
        self.stop()
        try:
            self.player.setSource(QUrl())
        except Exception:
            pass
        self._clear_source()
        self._pending_bytes = None
        self._pending_file = None

    def _on_error(self, *_) -> None:
        self.lbl_state.setText("播放器无法解码该音频（可尝试外部播放器）")
