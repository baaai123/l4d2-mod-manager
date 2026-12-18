"""Video playback, HLMV setup and searchable path picker dialogs."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Optional

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QImage, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ...core import ModManager
from .. import icons
from ..theme import Colors
from ..widgets.common import make_button
from ..workers import VideoStreamThread


class BinkPlayerDialog(QDialog):
    def __init__(self, path: str, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"视频预览 - {title}")
        self.resize(760, 540)
        self.path = path
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)
        self.screen = QLabel("正在解码...")
        self.screen.setObjectName("videoScreen")
        self.screen.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.screen.setMinimumSize(640, 360)
        lay.addWidget(self.screen, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.btn_stop = make_button("停止", icon_name="stop")
        self.btn_close = make_button("关闭", icon_name="x")
        self.btn_stop.setIconSize(QSize(14, 14))
        self.btn_close.setIconSize(QSize(14, 14))
        row.addWidget(self.btn_stop)
        row.addWidget(self.btn_close)
        lay.addLayout(row)
        self.thread: VideoStreamThread | None = None
        self.btn_close.clicked.connect(self.close)
        self.btn_stop.clicked.connect(self._stop_stream)

    def start(self) -> None:
        self._stop_stream()
        self.thread = VideoStreamThread(self.path, self)
        self.thread.frame_ready.connect(self._show_frame)
        self.thread.failed.connect(self._failed)
        self.thread.finished.connect(self._thread_done)
        self.thread.start()

    def _show_frame(self, img: QImage) -> None:
        self.screen.setPixmap(
            QPixmap.fromImage(img).scaled(
                self.screen.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def _failed(self, msg: str) -> None:
        self.screen.setText(msg)

    def _thread_done(self) -> None:
        if self.screen.pixmap() is None or self.screen.pixmap().isNull():
            if self.screen.text() == "正在解码...":
                self.screen.setText("播放结束")

    def _stop_stream(self) -> None:
        if self.thread:
            self.thread.stop()
            self.thread.wait(1500)
            self.thread = None

    def closeEvent(self, event) -> None:  # type: ignore[override]
        self._stop_stream()
        super().closeEvent(event)


class ModelViewerDialog(QDialog):
    """Optional HLMV model-viewer setup dialog."""

    def __init__(self, manager: ModManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.manager = manager
        self._refresh_cb: Optional[Callable[[], None]] = None
        self.setWindowTitle("安装模型查看器 (HLMV)")
        self.resize(640, 360)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(12)
        title = QLabel("3D 模型预览使用 HLMV（Half-Life Model Viewer）")
        title.setObjectName("sectionTitle")
        lay.addWidget(title)
        info = QLabel(
            "L4D2 本体不附带 HLMV；它随 Steam 免费工具 Source SDK Base 2013 Multiplayer"
            "（AppID 243750）一起提供。\n"
            "点击“打开 Steam 安装页”会启动安装；装完后点“自动检测”，"
            "或直接选择你已有的 hlmv.exe。\n"
            "管理器不会把 HLMV 打包进来（分发限制），但会负责检测、保存路径、"
            "在选中 .mdl 时自动提取同名 mdl/vvd/vtx/phy 并调用 HLMV。\n"
            "若模型材质显示不全，先在管理器启用对应 VPK，或把该 VPK 放进游戏 addons 后再用 HLMV 打开。"
        )
        info.setWordWrap(True)
        info.setMinimumWidth(0)
        info.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        info.setObjectName("muted")
        lay.addWidget(info)
        self.lbl_status = QLabel("")
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setMinimumHeight(54)
        self.lbl_status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lay.addWidget(self.lbl_status)
        row = QHBoxLayout()
        btn_detect = make_button("自动检测", icon_name="refresh")
        btn_detect.clicked.connect(self.refresh_status)
        btn_pick = make_button("选择 hlmv.exe", icon_name="folder-open")
        btn_pick.clicked.connect(self.on_pick)
        btn_steam = make_button("打开 Steam 安装页", icon_name="external")
        btn_steam.clicked.connect(self.on_steam)
        btn_close = make_button("完成", icon_name="check", variant="primary")
        btn_close.clicked.connect(self.accept)
        row.addWidget(btn_detect)
        row.addWidget(btn_pick)
        row.addWidget(btn_steam)
        row.addStretch(1)
        row.addWidget(btn_close)
        lay.addLayout(row)
        self.refresh_status()

    def refresh_status(self) -> None:
        p = self.manager.model_viewer_path()
        if p:
            self.lbl_status.setObjectName("statusOk")
            self.lbl_status.setText(f"已找到模型查看器：\n{p}")
        else:
            self.lbl_status.setObjectName("statusError")
            self.lbl_status.setText(
                "未找到 hlmv.exe\n安装 Source SDK Base 2013 Multiplayer 后点“自动检测”，"
                "或手动选择 hlmv.exe。"
            )
        style = self.lbl_status.style()
        style.unpolish(self.lbl_status)
        style.polish(self.lbl_status)
        if self._refresh_cb:
            self._refresh_cb()

    def on_pick(self) -> None:
        start = str(Path(self.manager.model_viewer_path() or self.manager.game_root or "").parent)
        f, _ = QFileDialog.getOpenFileName(
            self, "选择 hlmv.exe", start,
            "HLMV (hlmv.exe hlmv);;可执行文件 (*.exe);;所有文件 (*)",
        )
        if not f:
            return
        try:
            self.manager.config.set_model_viewer_path(f)
        except OSError as exc:
            self.lbl_status.setObjectName("statusError")
            self.lbl_status.setText(f"保存配置失败: {exc}")
            style = self.lbl_status.style()
            style.unpolish(self.lbl_status)
            style.polish(self.lbl_status)
            return
        self.refresh_status()

    def on_steam(self) -> None:
        QDesktopServices.openUrl(QUrl("steam://install/243750"))
        self.lbl_status.setObjectName("muted")
        self.lbl_status.setText(
            "已请求 Steam 安装 Source SDK Base 2013 Multiplayer (243750)。\n"
            "安装完成后回到这里点“自动检测”（或选择 hlmv.exe）。"
        )
        style = self.lbl_status.style()
        style.unpolish(self.lbl_status)
        style.polish(self.lbl_status)


class PathPickerDialog(QDialog):
    """Searchable list picker for vanilla/repo asset paths."""

    def __init__(
        self,
        title: str,
        entries: list[tuple[str, Any]],
        parent: QWidget | None = None,
        placeholder: str = "搜索路径...",
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(760, 580)
        self._entries = entries
        self._selected_payload: Any = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)
        self.edt = QLineEdit()
        self.edt.setPlaceholderText(placeholder)
        self.edt.addAction(icons.icon("search", Colors.MUTED, 15), QLineEdit.ActionPosition.LeadingPosition)
        self.edt.setClearButtonEnabled(True)
        self.edt.textChanged.connect(self._apply_filter)
        lay.addWidget(self.edt)
        self.lst = QListWidget()
        self.lst.itemDoubleClicked.connect(lambda *_: self.accept())
        lay.addWidget(self.lst, 1)
        row = QHBoxLayout()
        self.lbl_count = QLabel("")
        self.lbl_count.setObjectName("muted")
        self.lbl_count.setProperty("mono", "true")
        btn_ok = make_button("确定", icon_name="check", variant="primary")
        btn_ok.setIconSize(QSize(14, 14))
        btn_ok.clicked.connect(self.accept)
        btn_cancel = make_button("取消", icon_name="x")
        btn_cancel.setIconSize(QSize(14, 14))
        btn_cancel.clicked.connect(self.reject)
        row.addWidget(self.lbl_count, 1)
        row.addWidget(btn_ok)
        row.addWidget(btn_cancel)
        lay.addLayout(row)
        self._apply_filter()

    def _apply_filter(self) -> None:
        q = self.edt.text().strip().lower()
        self.lst.clear()
        shown = 0
        for display, payload in self._entries:
            if q and q not in display.lower():
                continue
            it = QListWidgetItem(display)
            it.setData(Qt.ItemDataRole.UserRole, payload)
            self.lst.addItem(it)
            shown += 1
            if shown >= 3000:
                break
        self.lbl_count.setText(f"显示 {shown} / 共 {len(self._entries)} 项")

    def accept(self) -> None:
        cur = self.lst.currentItem()
        if cur is None:
            return
        self._selected_payload = cur.data(Qt.ItemDataRole.UserRole)
        super().accept()

    def selected_payload(self) -> Any:
        return self._selected_payload
