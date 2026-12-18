"""Backward-compatible GUI entry point.

The real UI lives in ``l4d2_manager.ui``; this facade keeps old imports
(``from l4d2_manager.gui import MainWindow``) working.
"""
from __future__ import annotations

from .ui.dialogs import BinkPlayerDialog, ModelViewerDialog, PathPickerDialog
from .ui.formatting import esc, esc_wrap, fmt_size, split_path_html
from .ui.main_window import MainWindow
from .ui.widgets.audio import AudioController
from .ui.workers import VideoStreamThread

__all__ = [
    "AudioController",
    "BinkPlayerDialog",
    "MainWindow",
    "ModelViewerDialog",
    "PathPickerDialog",
    "VideoStreamThread",
    "esc",
    "esc_wrap",
    "fmt_size",
    "split_path_html",
]
