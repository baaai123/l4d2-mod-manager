"""Main window shell: top bar, extensible navigation, task orchestration."""
from __future__ import annotations

from typing import Any, Callable, Optional

from PySide6.QtCore import QEvent, QSize, Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QStatusBar,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..core import ModManager
from ..logging_utils import get_logger
from . import icons
from .pages.conflicts import ConflictsPageMixin
from .pages.coverage import CoveragePageMixin
from .pages.deploy import DeployPageMixin
from .pages.library import LibraryPageMixin
from .pages import PAGE_SPECS
from .pages.studio import StudioPageMixin
from .theme import Colors, apply_theme
from .widgets.common import Card, PathCapsule, SwitchCheckBox, icon_button, make_button
from .workers import TaskWorker

logger = get_logger("ui.main")


class MainWindow(
    LibraryPageMixin,
    ConflictsPageMixin,
    CoveragePageMixin,
    StudioPageMixin,
    DeployPageMixin,
    QMainWindow,
):
    def __init__(self, manager: ModManager) -> None:
        super().__init__()
        self.manager = manager
        self.setWindowTitle("L4D2 Mod Manager · 求生之路2 模组管理器")
        self.resize(1440, 900)
        self.setMinimumSize(1080, 680)
        self._loading = False
        self.conflict_result: dict[str, Any] = {
            "conflicts": [],
            "per_mod": {},
            "summary": {},
            "total": 0,
            "active_total": 0,
            "involved_mods": 0,
        }
        self._tree_entries: list[str] = []
        self._asset_candidates: list[str] = []
        self._loading_asset = False
        self._current_item = None
        self._current_preview_file: Optional[str] = None
        self._conflict_paths_by_mod: dict[str, set[str]] = {}
        self._selected_cat_path: list[str] = []
        self._vanilla_index = None
        self._coverage_analyzer = None
        self._coverage_result: Optional[dict] = None
        self._coverage_dirty = True
        self._coverage_force = False
        self._cov_selected_slot = None
        self._catalog: dict[str, Any] = {}
        self._studio_source_img = None
        self._studio_original_img = None
        self._studio_original_vtf: Optional[bytes] = None
        self._studio_target_path = ""
        self._studio_template_png: Optional[str] = None
        self._studio_reload_timer: Optional[QTimer] = None
        self._studio_load_token = 0
        self._pending_studio_load = None
        self._studio_preview_token = 0
        self._pending_studio_preview = False
        self._audio_bytes: Optional[bytes] = None
        self._audio_name = ""
        self._audio_ref_bytes: Optional[bytes] = None
        self._video_path: Optional[str] = None
        self._video_title = ""
        self._tree_timer: Optional[QTimer] = None
        # async task bookkeeping
        self._tasks: dict[str, TaskWorker] = {}
        self._task_callbacks: dict[
            str, tuple[Optional[Callable[[Any], None]], Optional[Callable[[str], None]], Optional[Callable[[], None]]]
        ] = {}
        self._progress_tasks: set[str] = set()
        self._conflict_dirty = False
        self._pending_preview_path: Optional[str] = None
        self._pending_preview_token: Optional[int] = None
        self._preview_token = 0
        self._pending_cover_item = None
        self._cover_worker_token = 0

        app = QApplication.instance()
        if app is not None:
            apply_theme(app)
        self._build_ui()
        self.refresh_all(async_conflicts=True)

    # ------------------------------------------------------------------- shell
    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("root")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(10)

        top_card = Card("topBar")
        top = QHBoxLayout(top_card)
        top.setContentsMargins(12, 7, 12, 7)
        top.setSpacing(8)
        brand_icon = QLabel()
        brand_icon.setFixedSize(20, 20)
        brand_icon.setPixmap(icons.pixmap("layers", Colors.ACCENT, 18))
        brand = QLabel("L4D2 Manager")
        brand.setObjectName("brand")
        top.addWidget(brand_icon)
        top.addWidget(brand)
        top.addSpacing(8)

        self.game_capsule = PathCapsule("游戏", "folder", clickable=True)
        self.game_capsule.setMaximumWidth(450)
        self.game_capsule.clicked.connect(self.on_set_game_root)
        self.data_capsule = PathCapsule("仓库", "database", clickable=False)
        self.data_capsule.setMaximumWidth(380)
        self.btn_set_game = icon_button("settings", "设置游戏目录...")
        self.btn_set_game.clicked.connect(self.on_set_game_root)
        top.addWidget(self.game_capsule, 1)
        top.addWidget(self.data_capsule, 1)
        top.addWidget(self.btn_set_game)
        top.addStretch(1)

        self.chk_dev_mode = SwitchCheckBox("开发者模式")
        self.chk_dev_mode.setToolTip("显示内部文件树、路径过滤、ID 等调试信息；关闭时只显示内容预览")
        self.chk_dev_mode.setChecked(self.manager.config.dev_mode)
        self.chk_dev_mode.toggled.connect(self.on_dev_mode_toggled)
        self.btn_restore = make_button(
            "全部停用并还原原版",
            icon_name="rotate-ccw",
            variant="dangerOutline",
            icon_color=Colors.DANGER,
            tooltip="停用所有管理器启用的模组并还原 media/sound 原版备份",
        )
        self.btn_restore.clicked.connect(self.on_restore_all)
        top.addWidget(self.chk_dev_mode)
        top.addWidget(self.btn_restore)
        root.addWidget(top_card)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("mainTabs")
        self.tabs.setDocumentMode(True)
        self.tabs.setUsesScrollButtons(False)
        self.tabs.setIconSize(QSize(16, 16))
        self.tabs.setElideMode(Qt.TextElideMode.ElideNone)
        root.addWidget(self.tabs, 1)

        for spec in PAGE_SPECS:
            page = QWidget()
            page.setObjectName("pageRoot")
            idx = self.tabs.addTab(page, icons.icon(spec.icon, Colors.MUTED), spec.title)
            builder = getattr(self, spec.builder)
            builder(page)
            if spec.index_attr:
                setattr(self, spec.index_attr, idx)

        self._nav_badge = QLabel(self.tabs.tabBar())
        self._nav_badge.setObjectName("navBadge")
        self._nav_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._nav_badge.setVisible(False)
        self.tabs.tabBar().installEventFilter(self)
        self.tabs.currentChanged.connect(self._on_tab_changed)

        status = QStatusBar()
        self.setStatusBar(status)
        self.task_label = QLabel("")
        self.task_label.setObjectName("muted")
        self.task_label.setMaximumWidth(320)
        self.task_progress = QProgressBar()
        self.task_progress.setFixedWidth(180)
        self.task_progress.setFixedHeight(10)
        self.task_progress.setTextVisible(False)
        self.task_progress.setVisible(False)
        status.addPermanentWidget(self.task_label)
        status.addPermanentWidget(self.task_progress)

        self.apply_dev_mode()
        self._update_header()
        self._init_studio_presets()

    # --------------------------------------------------------------- header
    def _update_header(self) -> None:
        g = self.manager.game_root
        if g and g.is_dir():
            self.game_capsule.set_path(str(g))
        else:
            self.game_capsule.set_path("", "未设置 / 不存在")
        self.data_capsule.set_path(str(self.manager.data_dir))
        self._refresh_pack_tooltip()

    # ---------------------------------------------------------- navigation
    def _on_tab_changed(self, index: int) -> None:
        self.on_main_tab_changed(index)
        QTimer.singleShot(0, self._position_nav_badge)

    def _position_nav_badge(self) -> None:
        badge = getattr(self, "_nav_badge", None)
        if badge is None or not badge.isVisible():
            return
        bar = self.tabs.tabBar()
        if bar.count() <= 1:
            return
        rect = bar.tabRect(1)
        if rect.isNull():
            return
        badge.adjustSize()
        x = max(rect.left(), rect.right() - badge.width() - 5)
        y = max(rect.top(), rect.top() + (rect.height() - badge.height()) // 2)
        badge.move(x, y)
        badge.raise_()

    def eventFilter(self, obj, event) -> bool:  # type: ignore[override]
        tabs = getattr(self, "tabs", None)
        if tabs is not None and obj is tabs.tabBar():
            if event.type() in (QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.Move):
                QTimer.singleShot(0, self._position_nav_badge)
        return super().eventFilter(obj, event)

    # ------------------------------------------------------------- refresh
    def refresh_all(self, select_id: Optional[str] = None, *, async_conflicts: bool = False) -> None:
        self.manager.refresh()
        self.manager.invalidate_index()
        if not async_conflicts:
            self.conflict_result = self.manager.compute_conflicts()
            self._rebuild_conflict_map()
        else:
            self.conflict_result = {
                "conflicts": [],
                "per_mod": {},
                "summary": {},
                "total": 0,
                "active_total": 0,
                "involved_mods": 0,
            }
            self._rebuild_conflict_map()
            self._update_nav_badge()
        self.refresh_category_tree()
        self.refresh_mods(select_id=select_id)
        self.refresh_conflicts_view()
        self.refresh_deploy_view()
        self._coverage_dirty = True
        if hasattr(self, "coverage_tab_index") and self.tabs.currentIndex() == self.coverage_tab_index:
            self.refresh_coverage()
        self._update_header()
        if async_conflicts:
            self._recompute_conflicts_async()
        if not self._tasks:
            total = len(self.manager.items)
            self.statusBar().showMessage(
                f"已载入 {total} 个模组 | 冲突路径 {self.conflict_result['total']} 条"
                f" | 已启用之间冲突 {self.conflict_result['active_total']} 条"
            )

    def _recompute_conflicts_async(self) -> None:
        if self.is_task_active("conflicts"):
            self._conflict_dirty = True
            return
        self._conflict_dirty = False

        def work() -> dict:
            return self.manager.compute_conflicts()

        def done(result: dict) -> None:
            if self._conflict_dirty:
                return
            self._apply_conflict_result(result)

        def failed(msg: str) -> None:
            self._conflict_dirty = False
            self.statusBar().showMessage(f"冲突计算失败：{msg}", 6000)

        def finished() -> None:
            if self._conflict_dirty:
                self._recompute_conflicts_async()

        if not self.start_task(
            "conflicts", "正在分析冲突...", work,
            on_success=done, on_error=failed, on_finished=finished,
            with_progress=False,
        ):
            self._conflict_dirty = True

    def _apply_conflict_result(self, result: dict) -> None:
        self.conflict_result = result
        self._rebuild_conflict_map()
        current_id = self._current_item.id if self._current_item is not None else None
        self.refresh_mods(select_id=current_id, refresh_detail=False)
        if hasattr(self, "conf_table"):
            self.refresh_conflicts_view()
        if self._current_item is not None:
            self.update_mod_conflicts_text(self._current_item)
        self._update_nav_badge()
        self.statusBar().showMessage(
            f"冲突路径 {result.get('total', 0)} 条 | 已启用之间冲突 {result.get('active_total', 0)} 条",
            5000,
        )

    # ---------------------------------------------------------- async tasks
    def is_task_active(self, key: str) -> bool:
        return key in self._tasks

    def active_mutation_key(self) -> Optional[str]:
        """Return an active repository/deployment mutation task key, if any."""
        for key in self._tasks:
            if key in ("import", "restore_all", "studio_pack") or key.startswith(("toggle:", "move:")):
                return key
        return None

    def start_task(
        self,
        key: str,
        title: str,
        fn: Callable[..., Any],
        *,
        on_success: Optional[Callable[[Any], None]] = None,
        on_error: Optional[Callable[[str], None]] = None,
        on_finished: Optional[Callable[[], None]] = None,
        with_progress: bool = False,
        progress_max: int = 100,
    ) -> bool:
        if key in self._tasks:
            self.statusBar().showMessage("任务正在进行中，请稍候", 2500)
            return False
        worker = TaskWorker(fn, with_progress=with_progress, title=title, parent=self)
        self._tasks[key] = worker
        self._task_callbacks[key] = (on_success, on_error, on_finished)
        if with_progress:
            self._progress_tasks.add(key)
            self.task_progress.setVisible(True)
            self.task_progress.setRange(0, max(1, int(progress_max)))
            self.task_progress.setValue(0)
            self.task_label.setText(title)
        if title:
            self.statusBar().showMessage(title)
        worker.signals.progress.connect(
            lambda done, total, msg, k=key: self._on_task_progress(k, done, total, msg)
        )
        worker.signals.succeeded.connect(
            lambda result, k=key: self._on_task_succeeded(k, result)
        )
        worker.signals.failed.connect(
            lambda msg, k=key: self._on_task_failed(k, msg)
        )
        worker.signals.done.connect(lambda k=key: self._on_task_done(k))
        worker.start()
        return True

    def _on_task_progress(self, key: str, done: int, total: int, msg: str) -> None:
        if key not in self._tasks:
            return
        self.task_progress.setRange(0, max(1, int(total)))
        self.task_progress.setValue(max(0, min(int(done), int(total))))
        if msg:
            self.task_label.setText(msg[:80])
            self.statusBar().showMessage(msg[:160])

    def _on_task_succeeded(self, key: str, result: Any) -> None:
        callbacks = self._task_callbacks.get(key)
        if not callbacks or callbacks[0] is None:
            return
        try:
            callbacks[0](result)
        except Exception as exc:
            logger.exception("task success callback failed key=%s", key)
            QMessageBox.warning(self, "界面更新失败", str(exc))

    def _on_task_failed(self, key: str, msg: str) -> None:
        logger.error("task failed key=%s msg=%s", key, msg)
        callbacks = self._task_callbacks.get(key)
        cb = callbacks[1] if callbacks else None
        if cb is not None:
            try:
                cb(msg)
            except Exception as exc:
                logger.exception("task error callback failed key=%s", key)
                QMessageBox.warning(self, "操作失败", f"{msg}\n{exc}")
        else:
            QMessageBox.warning(self, "操作失败", msg)

    def _on_task_done(self, key: str) -> None:
        worker = self._tasks.pop(key, None)
        callbacks = self._task_callbacks.pop(key, (None, None, None))
        self._progress_tasks.discard(key)
        if worker is not None:
            try:
                worker.wait(800)
            except Exception:
                pass
            worker.deleteLater()
        if not self._progress_tasks:
            self.task_progress.setVisible(False)
            self.task_label.setText("")
        cb = callbacks[2]
        if cb is not None:
            try:
                cb()
            except Exception:
                logger.exception("task finished callback failed key=%s", key)

    # -------------------------------------------------------------- shutdown
    def closeEvent(self, event) -> None:  # type: ignore[override]
        try:
            if hasattr(self, "audio_ctrl"):
                self.audio_ctrl.release()
        except Exception:
            pass
        dlg = getattr(self, "_video_dialog", None)
        if dlg is not None:
            try:
                dlg.close()
            except Exception:
                pass
        for worker in list(self._tasks.values()):
            try:
                worker.wait(5000)
                if worker.isRunning():
                    worker.wait()
            except Exception:
                pass
        super().closeEvent(event)
