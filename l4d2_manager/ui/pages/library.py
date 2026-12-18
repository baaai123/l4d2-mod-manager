"""Mod library page mixin: toolbar, category tree, table and preview cards."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from PySide6.QtCore import QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ... import preview
from ...classifier import media_slot
from ...constants import CATEGORY_LABELS, TAG_ORDER
from ...errors import ConflictError, ManagerError
from ...models import ModItem, atomic_write_bytes
from ...vpk import VPKError, normalize_path
from .. import icons
from ..dialogs.preview import BinkPlayerDialog, ModelViewerDialog
from ..formatting import esc, fmt_size, split_path_html
from ..theme import Colors, mono_font
from ..widgets.audio import AudioController
from ..widgets.common import (
    CATEGORY_COUNT_ROLE,
    CATEGORY_NAME_ROLE,
    CONFLICT_COUNT_ROLE,
    Card,
    CategoryTreeDelegate,
    ConflictBadgeDelegate,
    ModToggleDelegate,
    RoundedImageLabel,
    icon_button,
    make_button,
)


class LibraryPageMixin:
    # ------------------------------------------------------------------- build
    def _build_library_tab(self, tab: Optional[QWidget] = None) -> None:
        if tab is None:
            tab = QWidget()
            self.tabs.addTab(tab, icons.icon("layers", Colors.MUTED), "模组库")
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        toolbar = Card()
        bar = QHBoxLayout(toolbar)
        bar.setContentsMargins(10, 8, 10, 8)
        bar.setSpacing(8)
        self.edt_search = QLineEdit()
        self.edt_search.setPlaceholderText("搜索名称 / 分类 / 作者 / 文件名...")
        self.edt_search.addAction(
            icons.icon("search", Colors.MUTED, 15),
            QLineEdit.ActionPosition.LeadingPosition,
        )
        self.edt_search.setClearButtonEnabled(True)
        self.edt_search.textChanged.connect(lambda *_: self.refresh_mods())
        self.chk_conflict_only = QCheckBox("仅显示有冲突")
        self.chk_conflict_only.toggled.connect(lambda *_: self.refresh_mods())

        self.btn_import_menu = QToolButton()
        self.btn_import_menu.setText("导入")
        self.btn_import_menu.setIcon(icons.icon("import", Colors.TEXT, 15))
        self.btn_import_menu.setIconSize(QSize(15, 15))
        self.btn_import_menu.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btn_import_menu.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_import_menu.setMinimumWidth(86)
        self.btn_import_menu.setCursor(Qt.CursorShape.PointingHandCursor)
        menu = QMenu(self.btn_import_menu)
        self.act_import_pack = menu.addAction(icons.icon("package", Colors.MUTED, 15), "导入整合包...")
        self.act_import_pack.triggered.connect(self.on_import_pack)
        self.act_import_vpk = menu.addAction(icons.icon("file", Colors.MUTED, 15), "导入 VPK 文件...")
        self.act_import_vpk.triggered.connect(self.on_import_vpk)
        self.act_import_media = menu.addAction(icons.icon("video", Colors.MUTED, 15), "导入 media 文件夹...")
        self.act_import_media.triggered.connect(lambda: self.on_import_loose("media"))
        self.act_import_sound = menu.addAction(icons.icon("music", Colors.MUTED, 15), "导入 sound 文件夹...")
        self.act_import_sound.triggered.connect(lambda: self.on_import_loose("sound"))
        self.btn_import_menu.setMenu(menu)
        # Backward-compatible attribute for older callers / tooltip helpers.
        self.btn_import_pack = self.btn_import_menu

        self.btn_refresh = icon_button("refresh", "刷新仓库与冲突")
        self.btn_refresh.clicked.connect(self.on_manual_refresh)

        bar.addWidget(self.edt_search, 1)
        bar.addWidget(self.chk_conflict_only)
        bar.addWidget(self.btn_import_menu)
        bar.addWidget(self.btn_refresh)
        lay.addWidget(toolbar)

        self._library_splitter = QSplitter(Qt.Orientation.Horizontal)
        self._library_splitter.setChildrenCollapsible(False)
        lay.addWidget(self._library_splitter, 1)

        # Left: multi-level category tree
        self.cat_tree = QTreeWidget()
        self.cat_tree.setHeaderLabel("分类")
        self.cat_tree.setMinimumWidth(220)
        self.cat_tree.setMaximumWidth(340)
        self.cat_tree.setIndentation(14)
        self.cat_tree.setUniformRowHeights(True)
        self.cat_tree.setItemDelegate(CategoryTreeDelegate(self.cat_tree))
        self.cat_tree.itemSelectionChanged.connect(self.on_cat_tree_selection)
        self._library_splitter.addWidget(self.cat_tree)

        # Middle: mod table
        self.mod_table = QTableWidget(0, 6)
        self.mod_table.setHorizontalHeaderLabels(["启用", "名称", "分类", "大小", "文件", "冲突"])
        self.mod_table.verticalHeader().setVisible(False)
        self.mod_table.verticalHeader().setDefaultSectionSize(38)
        self.mod_table.setShowGrid(False)
        self.mod_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.mod_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.mod_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.mod_table.setItemDelegateForColumn(0, ModToggleDelegate(self.mod_table))
        self.mod_table.setItemDelegateForColumn(5, ConflictBadgeDelegate(self.mod_table))
        header = self.mod_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self.mod_table.setColumnWidth(0, 58)
        self.mod_table.setColumnWidth(5, 72)
        self.mod_table.itemChanged.connect(self.on_mod_item_changed)
        self.mod_table.itemSelectionChanged.connect(self.on_mod_selection_changed)
        self._library_splitter.addWidget(self.mod_table)

        # Right: detail tabs
        detail = QWidget()
        dlay = QVBoxLayout(detail)
        dlay.setContentsMargins(0, 0, 0, 0)
        self.detail_tabs = QTabWidget()
        self.detail_tabs.setObjectName("detailTabs")
        self.detail_tabs.setDocumentMode(True)
        dlay.addWidget(self.detail_tabs, 1)
        self._library_splitter.addWidget(detail)
        self._library_splitter.setStretchFactor(0, 0)
        self._library_splitter.setStretchFactor(1, 3)
        self._library_splitter.setStretchFactor(2, 4)
        self._library_splitter.setSizes([235, 440, 720])

        # ---- overview + preview sub-tab
        self.tab_preview = QWidget()
        self.detail_tabs.addTab(self.tab_preview, "信息与预览")
        playout = QVBoxLayout(self.tab_preview)
        playout.setContentsMargins(0, 8, 0, 0)
        playout.setSpacing(10)

        info_card = Card("infoCard")
        card = QHBoxLayout(info_card)
        card.setContentsMargins(12, 12, 12, 12)
        card.setSpacing(14)
        self.cover_label = RoundedImageLabel("无封面")
        self.cover_label.setFixedSize(168, 200)
        card.addWidget(self.cover_label)
        info_col = QVBoxLayout()
        info_col.setSpacing(6)
        self.lbl_title = QLabel("请选择左侧模组")
        self.lbl_title.setObjectName("title")
        self.lbl_title.setWordWrap(True)
        self.lbl_meta = QLabel("")
        self.lbl_meta.setWordWrap(True)
        self.lbl_meta.setObjectName("muted")
        self.lbl_meta.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_desc = QLabel("")
        self.lbl_desc.setWordWrap(True)
        self.lbl_desc.setObjectName("muted")
        self.lbl_desc.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        info_col.addWidget(self.lbl_title)
        info_col.addWidget(self.lbl_meta)
        info_col.addWidget(self.lbl_desc)
        info_col.addStretch(1)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.btn_toggle = make_button("启用 / 部署", icon_name="power", variant="primary")
        self.btn_toggle.clicked.connect(self.on_toggle_current)
        self.btn_edit_cat = make_button(
            "设置分类",
            icon_name="folder-tree",
            tooltip="手动设置多级分类，用 / 分隔，例如：人物/Bill",
        )
        self.btn_edit_cat.clicked.connect(self.on_edit_category)
        self.btn_up = icon_button("arrow-up", "提高加载优先级（排位靠后优先覆盖）")
        self.btn_up.clicked.connect(lambda: self.on_move_addon(-1))
        self.btn_down = icon_button("arrow-down", "降低加载优先级")
        self.btn_down.clicked.connect(lambda: self.on_move_addon(1))
        self.btn_open_conflicts = icon_button("alert", "查看全部冲突")
        self.btn_open_conflicts.clicked.connect(lambda: self.tabs.setCurrentIndex(1))
        btn_row.addWidget(self.btn_toggle)
        btn_row.addWidget(self.btn_edit_cat)
        btn_row.addWidget(self.btn_up)
        btn_row.addWidget(self.btn_down)
        btn_row.addWidget(self.btn_open_conflicts)
        btn_row.addStretch(1)
        info_col.addLayout(btn_row)
        card.addLayout(info_col, 1)
        playout.addWidget(info_card)

        preview_card = Card("previewCard")
        pv_card_lay = QVBoxLayout(preview_card)
        pv_card_lay.setContentsMargins(10, 10, 10, 10)
        pv_card_lay.setSpacing(8)

        self.tree_filter_widget = QWidget()
        hint_row = QHBoxLayout(self.tree_filter_widget)
        hint_row.setContentsMargins(0, 0, 0, 0)
        hint_row.setSpacing(8)
        hint_lbl = QLabel("内容")
        hint_lbl.setObjectName("muted")
        self.edt_tree_filter = QLineEdit()
        self.edt_tree_filter.setPlaceholderText("过滤内部路径（如 models、sound、vtf、wav）...")
        self.edt_tree_filter.addAction(
            icons.icon("filter", Colors.MUTED, 14),
            QLineEdit.ActionPosition.LeadingPosition,
        )
        self.edt_tree_filter.setClearButtonEnabled(True)
        self._tree_timer = QTimer(self)
        self._tree_timer.setSingleShot(True)
        self._tree_timer.setInterval(250)
        self._tree_timer.timeout.connect(self.populate_tree)
        self.edt_tree_filter.textChanged.connect(lambda *_: self._tree_timer.start())
        self.lbl_tree_count = QLabel("")
        self.lbl_tree_count.setObjectName("muted")
        self.lbl_tree_count.setProperty("mono", "true")
        hint_row.addWidget(hint_lbl)
        hint_row.addWidget(self.edt_tree_filter, 1)
        hint_row.addWidget(self.lbl_tree_count)
        pv_card_lay.addWidget(self.tree_filter_widget)

        prev_split = QSplitter(Qt.Orientation.Horizontal)
        prev_split.setChildrenCollapsible(False)
        pv_card_lay.addWidget(prev_split, 1)

        self.file_tree = QTreeWidget()
        self.file_tree.setHeaderLabels(["路径 / 文件", "大小"])
        self.file_tree.setUniformRowHeights(True)
        self.file_tree.setMinimumWidth(220)
        self.file_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.file_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.file_tree.itemSelectionChanged.connect(self.on_tree_selection)
        prev_split.addWidget(self.file_tree)

        preview_wrap = QWidget()
        preview_wrap.setMinimumWidth(0)
        pv_lay = QVBoxLayout(preview_wrap)
        pv_lay.setContentsMargins(4, 0, 0, 0)
        pv_lay.setSpacing(6)

        self.asset_row = QWidget()
        ar = QHBoxLayout(self.asset_row)
        ar.setContentsMargins(0, 0, 0, 0)
        ar.setSpacing(8)
        preview_lbl = QLabel("内容预览")
        preview_lbl.setObjectName("muted")
        ar.addWidget(preview_lbl)
        self.cmb_asset = QComboBox()
        self.cmb_asset.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.cmb_asset.currentIndexChanged.connect(self.on_asset_combo_changed)
        ar.addWidget(self.cmb_asset, 1)
        pv_lay.addWidget(self.asset_row)

        sel_row = QHBoxLayout()
        sel_row.setContentsMargins(0, 0, 0, 0)
        sel_row.setSpacing(8)
        self.lbl_sel_file = QLabel("未选择文件")
        self.lbl_sel_file.setObjectName("muted")
        self.lbl_sel_file.setProperty("mono", "true")
        self.lbl_sel_file.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_sel_file.setMinimumWidth(0)
        self.btn_open_model = make_button("用 HLMV 打开", icon_name="monitor")
        self.btn_open_model.setToolTip("用 HLMV 打开当前 .mdl（未安装时会提示安装）")
        self.btn_open_model.setVisible(False)
        self.btn_open_model.clicked.connect(self.on_open_model_viewer)
        self.btn_open_external = make_button("系统打开", icon_name="external")
        self.btn_open_external.setToolTip("把当前文件提取到 data/external_preview/ 并用系统关联程序打开")
        self.btn_open_external.setEnabled(False)
        self.btn_open_external.clicked.connect(self.on_open_external)
        sel_row.addWidget(self.lbl_sel_file, 1)
        sel_row.addWidget(self.btn_open_model)
        sel_row.addWidget(self.btn_open_external)
        pv_lay.addLayout(sel_row)

        self.prev_stack = QStackedWidget()
        self.prev_stack.setMinimumWidth(0)
        pv_lay.addWidget(self.prev_stack, 1)
        prev_split.addWidget(preview_wrap)
        prev_split.setStretchFactor(0, 5)
        prev_split.setStretchFactor(1, 4)
        prev_split.setSizes([240, 300])
        self._prev_split = prev_split
        self._preview_wrap = preview_wrap

        # page 0: info
        self.page_info = QWidget()
        p0 = QVBoxLayout(self.page_info)
        p0.setContentsMargins(0, 0, 0, 0)
        self.lbl_file_info = QLabel("选择一个文件查看预览")
        self.lbl_file_info.setWordWrap(True)
        self.lbl_file_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_file_info.setAlignment(Qt.AlignmentFlag.AlignTop)
        p0.addWidget(self.lbl_file_info)
        p0.addStretch(1)
        self.prev_stack.addWidget(self.page_info)

        # page 1: text
        self.page_text = QWidget()
        p1 = QVBoxLayout(self.page_text)
        p1.setContentsMargins(0, 0, 0, 0)
        self.txt_preview = QPlainTextEdit()
        self.txt_preview.setReadOnly(True)
        self.txt_preview.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.txt_preview.setFont(mono_font(9))
        p1.addWidget(self.txt_preview)
        self.prev_stack.addWidget(self.page_text)

        # page 2: image
        self.page_image = QWidget()
        p2 = QVBoxLayout(self.page_image)
        p2.setContentsMargins(0, 0, 0, 0)
        self.img_scroll = QScrollArea()
        self.img_scroll.setWidgetResizable(True)
        self.img_label = QLabel()
        self.img_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.img_scroll.setWidget(self.img_label)
        p2.addWidget(self.img_scroll, 1)
        self.prev_stack.addWidget(self.page_image)

        # page 3: audio
        self.page_audio = QWidget()
        p3 = QVBoxLayout(self.page_audio)
        p3.setContentsMargins(0, 0, 0, 0)
        p3.setSpacing(8)
        self.lbl_audio = QLabel("")
        self.lbl_audio.setWordWrap(True)
        self.lbl_audio.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.audio_ctrl = AudioController()
        self.lbl_audio_hint = QLabel(
            "提示：若替换散装语音后出现刺啦爆音，是 sound.cache 时长对齐问题；"
            "可在游戏控制台执行 snd_rebuildaudiocache 重建缓存。"
        )
        self.lbl_audio_hint.setWordWrap(True)
        self.lbl_audio_hint.setObjectName("statusWarn")
        p3.addWidget(self.lbl_audio)
        p3.addWidget(self.audio_ctrl)
        p3.addWidget(self.lbl_audio_hint)
        p3.addStretch(1)
        self.prev_stack.addWidget(self.page_audio)

        # page 4: video
        self.page_video = QWidget()
        p4 = QVBoxLayout(self.page_video)
        p4.setContentsMargins(0, 0, 0, 0)
        p4.setSpacing(8)
        self.lbl_video_thumb = QLabel("")
        self.lbl_video_thumb.setObjectName("videoScreen")
        self.lbl_video_thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_video_thumb.setMinimumHeight(200)
        self.lbl_video = QLabel("")
        self.lbl_video.setWordWrap(True)
        self.lbl_video.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.btn_play_video = make_button("在管理器内播放 (FFmpeg 解码)", icon_name="play")
        self.btn_play_video.clicked.connect(self.on_play_video)
        self.lbl_video_hint = QLabel("Bink 视频预览依赖 FFmpeg / ffprobe（需在 PATH 中）。")
        self.lbl_video_hint.setObjectName("muted")
        self.lbl_video_hint.setWordWrap(True)
        p4.addWidget(self.lbl_video_thumb, 1)
        p4.addWidget(self.lbl_video)
        p4.addWidget(self.btn_play_video)
        p4.addWidget(self.lbl_video_hint)
        self.prev_stack.addWidget(self.page_video)

        pv_card_lay.addWidget(preview_card, 1)
        playout.addWidget(preview_card, 1)

        for lbl in (
            self.lbl_title, self.lbl_meta, self.lbl_desc, self.lbl_file_info,
            self.lbl_audio, self.lbl_audio_hint, self.lbl_video, self.lbl_video_hint,
        ):
            lbl.setWordWrap(True)
            lbl.setMinimumWidth(0)
            lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

        # ---- conflicts for current mod sub-tab
        self.tab_mod_conflicts = QWidget()
        cm = QVBoxLayout(self.tab_mod_conflicts)
        cm.setContentsMargins(0, 8, 0, 0)
        self.txt_mod_conflicts = QPlainTextEdit()
        self.txt_mod_conflicts.setReadOnly(True)
        self.txt_mod_conflicts.setFont(mono_font(9))
        cm.addWidget(self.txt_mod_conflicts)
        self.detail_tabs.addTab(self.tab_mod_conflicts, "此模组冲突")

    # -------------------------------------------------------------- header/text
    def _refresh_pack_tooltip(self) -> None:
        pr = self.manager.config.pack_root
        if hasattr(self, "btn_import_menu"):
            if pr:
                self.btn_import_menu.setToolTip(f"导入菜单；默认整合包目录: {pr}")
                if hasattr(self, "act_import_pack"):
                    self.act_import_pack.setToolTip(f"默认整合包目录: {pr}")
            else:
                self.btn_import_menu.setToolTip("导入整合包 / VPK / media / sound")
                if hasattr(self, "act_import_pack"):
                    self.act_import_pack.setToolTip("选择包含 media / sound / *.vpk 的整合包目录")

    # ----------------------------------------------------------- category tree
    def refresh_category_tree(self) -> None:
        if not hasattr(self, "cat_tree"):
            return
        prev_path = list(getattr(self, "_selected_cat_path", []))
        children: dict[str, Any] = {}
        for it in self.manager.items.values():
            node = children
            for part in it.cat_path:
                node = node.setdefault(part, {})

        def count_path(prefix: tuple[str, ...]) -> int:
            n = len(prefix)
            return sum(1 for it in self.manager.items.values() if tuple(it.cat_path[:n]) == prefix)

        def top_rank(name: str) -> int:
            return TAG_ORDER.index(name) if name in TAG_ORDER else len(TAG_ORDER)

        self.cat_tree.blockSignals(True)
        self.cat_tree.clear()
        root_text = f"全部分类 ({len(self.manager.items)})"
        root = QTreeWidgetItem([root_text])
        root.setData(0, Qt.ItemDataRole.UserRole, json.dumps([], ensure_ascii=False))
        root.setData(0, CATEGORY_NAME_ROLE, "全部分类")
        root.setData(0, CATEGORY_COUNT_ROLE, len(self.manager.items))
        self.cat_tree.addTopLevelItem(root)
        target_item = root
        target_path: list[str] = []

        def add_children(parent: QTreeWidgetItem, node: dict[str, Any], path: list[str]) -> None:
            nonlocal target_item, target_path
            names = sorted(node.keys(), key=lambda x: (top_rank(x) if len(path) == 0 else 0, x.lower()))
            for name in names:
                p = path + [name]
                cnt = count_path(tuple(p))
                child = QTreeWidgetItem(parent, [f"{name} ({cnt})"])
                child.setData(0, Qt.ItemDataRole.UserRole, json.dumps(p, ensure_ascii=False))
                child.setData(0, CATEGORY_NAME_ROLE, name)
                child.setData(0, CATEGORY_COUNT_ROLE, cnt)
                parent.addChild(child)
                if p == prev_path:
                    target_item = child
                    target_path = p
                if node[name]:
                    add_children(child, node[name], p)

        add_children(root, children, [])
        self.cat_tree.expandAll()
        self.cat_tree.setCurrentItem(target_item)
        self.cat_tree.blockSignals(False)
        self._selected_cat_path = target_path
        self._refresh_pack_tooltip()

    def on_cat_tree_selection(self) -> None:
        cur = self.cat_tree.currentItem()
        if cur is None:
            return
        raw = cur.data(0, Qt.ItemDataRole.UserRole)
        try:
            path = json.loads(raw) if raw else []
        except Exception:
            path = []
        self._selected_cat_path = list(path)
        self.refresh_mods()

    def on_edit_category(self) -> None:
        item = self._current_item
        if item is None:
            return
        text, ok = QInputDialog.getText(
            self, "设置分类",
            "多级分类用 / 分隔（例如：人物/Bill）：",
            text=item.category_path_str,
        )
        if not ok:
            return
        try:
            self.manager.set_item_category(item.id, text)
        except Exception as exc:
            QMessageBox.warning(self, "设置分类失败", str(exc))
            return
        self.refresh_category_tree()
        self.refresh_mods(select_id=item.id)
        self._recompute_conflicts_async()
        self.refresh_conflicts_view()
        if self._current_item is not None:
            updated = self.manager.items.get(item.id)
            if updated is not None:
                self.show_item(updated)
        self.statusBar().showMessage(f"已设置分类：{self.manager.items[item.id].category_path_str}", 4000)

    # ----------------------------------------------------------------- mods
    def refresh_mods(
        self,
        select_id: Optional[str] = None,
        *,
        refresh_detail: bool = True,
    ) -> None:
        if not hasattr(self, "mod_table"):
            return
        self._loading = True
        self.mod_table.blockSignals(True)
        self.mod_table.clearSelection()
        if select_id is None and self._current_item is not None:
            select_id = self._current_item.id
        sel_path = tuple(self._selected_cat_path)
        q = self.edt_search.text().strip().lower()
        only_conf = self.chk_conflict_only.isChecked()
        rows: list[tuple[ModItem, str, int]] = []
        for mid, it in self.manager.items.items():
            cpath = tuple(it.cat_path)
            if sel_path and cpath[:len(sel_path)] != sel_path:
                continue
            disp_name = it.title if it.category == "addons" else it.name
            hay = " ".join([
                disp_name, it.name, it.category_path_str, it.filename, it.author, mid,
            ]).lower()
            if q and q not in hay:
                continue
            ccount = len(self._conflict_paths_by_mod.get(mid, ()))
            if only_conf and ccount == 0:
                continue
            rows.append((it, disp_name, ccount))

        def path_rank(it: ModItem) -> tuple:
            cp = it.cat_path
            top = cp[0] if cp else "未分类"
            return (
                TAG_ORDER.index(top) if top in TAG_ORDER else len(TAG_ORDER),
                tuple(p.lower() for p in cp),
            )

        rows.sort(key=lambda r: (path_rank(r[0]), r[1].lower()))
        self.mod_table.setRowCount(len(rows))
        sel_row = -1
        for i, (it, disp_name, ccount) in enumerate(rows):
            chk = QTableWidgetItem("")
            chk.setFlags(
                chk.flags()
                | Qt.ItemFlag.ItemIsUserCheckable
                | Qt.ItemFlag.ItemIsSelectable
                | Qt.ItemFlag.ItemIsEnabled
            )
            chk.setCheckState(Qt.CheckState.Checked if self.manager.is_enabled(it.id) else Qt.CheckState.Unchecked)
            chk.setData(Qt.ItemDataRole.UserRole, it.id)
            self.mod_table.setItem(i, 0, chk)
            name_item = QTableWidgetItem(disp_name)
            name_item.setData(Qt.ItemDataRole.UserRole, it.id)
            tip = f"类型: {CATEGORY_LABELS.get(it.category, it.category)}\n分类: {it.category_path_str}"
            if it.category == "addons" and it.filename:
                tip += f"\n文件名: {it.filename}"
            if self.manager.config.dev_mode:
                tip += f"\nID: {it.id}"
            name_item.setToolTip(tip)
            self.mod_table.setItem(i, 1, name_item)
            tag_item = QTableWidgetItem(it.category_path_str)
            tag_item.setToolTip(tip)
            self.mod_table.setItem(i, 2, tag_item)
            size_item = QTableWidgetItem(fmt_size(it.size))
            size_item.setTextAlignment(int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter))
            self.mod_table.setItem(i, 3, size_item)
            files_n = len(it.files) if it.category != "addons" else "-"
            files_item = QTableWidgetItem(str(files_n))
            files_item.setTextAlignment(int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter))
            self.mod_table.setItem(i, 4, files_item)
            c_item = QTableWidgetItem(str(ccount) if ccount else "0")
            c_item.setData(CONFLICT_COUNT_ROLE, ccount)
            c_item.setTextAlignment(int(Qt.AlignmentFlag.AlignCenter))
            self.mod_table.setItem(i, 5, c_item)
            if select_id is not None and it.id == select_id:
                sel_row = i

        if refresh_detail:
            target_row = sel_row if sel_row >= 0 else (0 if rows else -1)
        else:
            target_row = sel_row
        if target_row >= 0:
            self.mod_table.selectRow(target_row)
        self.mod_table.blockSignals(False)
        self._loading = False
        if refresh_detail:
            if target_row >= 0:
                self.show_item(rows[target_row][0])
            else:
                self.show_item(None)
        self._refresh_pack_tooltip()

    def on_mod_selection_changed(self) -> None:
        if self._loading:
            return
        rows = self.mod_table.selectionModel().selectedRows()
        if not rows:
            self.show_item(None)
            return
        row = rows[0].row()
        it = self.mod_table.item(row, 0)
        mid = it.data(Qt.ItemDataRole.UserRole) if it else None
        item = self.manager.items.get(mid)
        self.show_item(item)

    def show_item(self, item: Optional[ModItem]) -> None:
        self._current_item = item
        self._preview_token += 1
        self._pending_preview_path = None
        self._pending_preview_token = None
        if item is None:
            self._pending_cover_item = None
            self.lbl_title.setText("请选择左侧模组")
            self.lbl_meta.setText("")
            self.lbl_desc.setText("")
            self.cover_label.set_image(None)
            self.file_tree.clear()
            self._current_preview_file = None
            self.lbl_sel_file.setText("未选择文件")
            self.lbl_sel_file.setToolTip("")
            self.btn_open_external.setEnabled(False)
            self.btn_open_model.setVisible(False)
            self.lbl_file_info.setText("选择一个文件查看预览")
            self.prev_stack.setCurrentWidget(self.page_info)
            self.btn_toggle.setEnabled(False)
            self.btn_up.setEnabled(False)
            self.btn_down.setEnabled(False)
            self.btn_open_conflicts.setEnabled(False)
            self.txt_mod_conflicts.setPlainText("")
            return
        enabled = self.manager.is_enabled(item.id)
        disp = item.title if item.category == "addons" else item.name
        self.lbl_title.setText(esc(disp))
        dev = self.manager.config.dev_mode
        cat_disp = " / ".join(esc(p) for p in item.cat_path)
        status_color = Colors.SUCCESS if enabled else Colors.DANGER
        meta_lines = [
            f"分类：<b>{cat_disp}</b>",
            f"类型：{esc(CATEGORY_LABELS.get(item.category, item.category))}",
            f"状态：<span style='color:{status_color}'><b>{'已启用' if enabled else '未启用'}</b></span>",
            f"大小：{fmt_size(item.size)}",
            f"文件数：{len(item.files) if item.category != 'addons' else len(self.manager.mod_entries_for_display(item))}",
        ]
        if item.category == "addons":
            if dev:
                meta_lines.append(f"VPK 文件：{esc(item.filename)}")
            if item.author:
                meta_lines.append(f"作者：{esc(item.author)}")
            if item.version:
                meta_lines.append(f"版本：{esc(item.version)}")
        if dev:
            meta_lines.append(f"ID：{esc(item.id)}")
        if item.category in ("media", "sound"):
            slots = sorted({media_slot(r) for r in item.files}) if item.category == "media" else []
            if slots:
                meta_lines.append("槽位：" + esc(", ".join(slots)))
        self.lbl_meta.setText("<br>".join(meta_lines))
        desc = item.description.strip()
        self.lbl_desc.setText(f"<i>{esc(desc[:600])}</i>" if desc else "")

        self.cover_label.set_image(None)
        self._load_cover_async(item)

        self.btn_toggle.setEnabled(True)
        self.btn_toggle.setText("停用 / 还原" if enabled else "启用 / 部署")
        self.btn_toggle.setIcon(
            icons.icon("rotate-ccw" if enabled else "power", Colors.ACCENT_TEXT, 15)
        )
        is_addon_enabled = item.category == "addons" and enabled
        self.btn_up.setEnabled(is_addon_enabled)
        self.btn_down.setEnabled(is_addon_enabled)
        conflicts_n = len(self._conflict_paths_by_mod.get(item.id, ()))
        self.btn_open_conflicts.setEnabled(conflicts_n > 0)
        self.btn_open_conflicts.setToolTip(
            f"查看 {conflicts_n} 条冲突" if conflicts_n else "此模组没有路径冲突"
        )

        self._tree_entries = self.manager.mod_entries_for_display(item)
        self._current_preview_file = None
        self.lbl_sel_file.setText("未选择文件")
        self.lbl_sel_file.setToolTip("")
        self.btn_open_external.setEnabled(False)
        self.btn_open_model.setVisible(False)
        self.update_mod_conflicts_text(item)
        self.populate_asset_selector(item)
        if dev:
            self.populate_tree()
            self.lbl_file_info.setText(
                f"<b>{esc(disp)}</b><br>共 {len(self._tree_entries)} 个内部文件。<br>"
                "在左侧树中选择文件可预览文本、贴图(VTF)、音频或 Bink 视频；"
                "其他类型可点右上方“系统打开”。"
            )
            self.prev_stack.setCurrentWidget(self.page_info)
        else:
            self.file_tree.clear()
            cands = getattr(self, "_asset_candidates", [])
            if cands:
                self._loading_asset = True
                self.cmb_asset.setCurrentIndex(0)
                self._loading_asset = False
                self.preview_file(cands[0])
            else:
                self.lbl_file_info.setText(
                    f"<b>{esc(disp)}</b><br>此模组没有可直接预览的图片/音频/视频内容，"
                    "可切换到开发者模式查看内部文件，或点击“系统打开”。"
                )
                self.prev_stack.setCurrentWidget(self.page_info)
        self.apply_dev_mode()

    def on_dev_mode_toggled(self, checked: bool) -> None:
        old = self.manager.config.dev_mode
        try:
            self.manager.config.set_dev_mode(bool(checked))
        except OSError as exc:
            self.chk_dev_mode.blockSignals(True)
            self.chk_dev_mode.setChecked(old)
            self.chk_dev_mode.blockSignals(False)
            QMessageBox.warning(self, "保存设置失败", f"无法保存开发者模式: {exc}")
            return
        self.apply_dev_mode()
        if self._current_item is not None:
            self.show_item(self._current_item)
        self.refresh_mods(
            select_id=self._current_item.id if self._current_item else None,
            refresh_detail=False,
        )

    def apply_dev_mode(self) -> None:
        dev = bool(self.chk_dev_mode.isChecked()) if hasattr(self, "chk_dev_mode") else False
        if hasattr(self, "tree_filter_widget"):
            self.tree_filter_widget.setVisible(dev)
            self.file_tree.setVisible(dev)
            self.asset_row.setVisible(not dev)
            if hasattr(self, "detail_tabs"):
                self.detail_tabs.setTabVisible(1, dev)

    # ------------------------------------------------------------- cover async
    def _load_cover_async(self, item: ModItem) -> None:
        if self.is_task_active("cover"):
            self._pending_cover_item = item
            return
        self._start_cover_worker(item)

    def _start_cover_worker(self, item: ModItem) -> None:
        self._pending_cover_item = None

        def work() -> Optional[bytes]:
            return self.manager.get_cover_image_bytes(item)

        def done(data: Optional[bytes]) -> None:
            current = self._current_item
            if current is None or current.id != item.id:
                return
            if not data:
                self.cover_label.set_image(None)
                return
            pm = QPixmap()
            if pm.loadFromData(data):
                self.cover_label.set_image(pm)
            else:
                self.cover_label.set_image(None)

        def failed(_msg: str) -> None:
            current = self._current_item
            if current is not None and current.id == item.id:
                self.cover_label.set_image(None)

        if not self.start_task(
            "cover", "", work,
            on_success=done, on_error=failed, on_finished=self._cover_task_finished,
            with_progress=False,
        ):
            self._pending_cover_item = item

    def _cover_task_finished(self) -> None:
        pending = getattr(self, "_pending_cover_item", None)
        if pending is not None:
            self._pending_cover_item = None
            cur = self._current_item
            if cur is not None and cur.id == pending.id:
                self._start_cover_worker(pending)

    # ------------------------------------------------------------ tree/content
    def _preview_candidates_for(self, item: ModItem) -> list[str]:
        entries = self._tree_entries

        def ext_of(p: str) -> str:
            return preview.file_ext(p)

        if item.category == "media":
            pool = [p for p in entries if ext_of(p) in preview.VIDEO_EXTS]
            return pool[:1000]
        if item.category == "sound":
            pool = [p for p in entries if ext_of(p) in preview.AUDIO_EXTENSIONS]
            return pool[:1000]
        images = [
            p for p in entries
            if ext_of(p) in preview.IMAGE_EXTENSIONS
            and p.rsplit("/", 1)[-1].lower() not in (
                "addonimage.jpg", "addonimage.png", "addonimage.bmp", "addonimage.vtf"
            )
        ]
        audios = [p for p in entries if ext_of(p) in preview.AUDIO_EXTENSIONS]
        models = [p for p in entries if ext_of(p) == "mdl"]

        def key(p: str) -> tuple[int, str]:
            e = ext_of(p)
            rank = (
                0 if e in ("jpg", "jpeg", "png", "bmp") else
                1 if e == "vtf" else
                2 if e in preview.AUDIO_EXTENSIONS else
                3 if e == "mdl" else 4
            )
            return (rank, p.lower())

        pool = sorted(images, key=key) + sorted(audios, key=key) + sorted(models, key=key)
        if not pool:
            texts = [p for p in entries if ext_of(p) in ("txt", "vmt", "cfg", "nut")]
            pool = sorted(texts)[:100]
        return pool[:1000]

    def populate_asset_selector(self, item: ModItem) -> None:
        cands = self._preview_candidates_for(item)
        self._asset_candidates = cands
        self._loading_asset = True
        self.cmb_asset.clear()
        seen: set[str] = set()
        for p in cands:
            base = p.rsplit("/", 1)[-1]
            label = base if base not in seen else p
            seen.add(base)
            self.cmb_asset.addItem(label, p)
            idx = self.cmb_asset.count() - 1
            self.cmb_asset.setItemData(idx, p, Qt.ItemDataRole.ToolTipRole)
        self._loading_asset = False

    def on_asset_combo_changed(self, idx: int) -> None:
        if getattr(self, "_loading_asset", False):
            return
        if idx < 0 or idx >= self.cmb_asset.count():
            return
        path = self.cmb_asset.itemData(idx, Qt.ItemDataRole.UserRole)
        if path:
            self.preview_file(path)

    def populate_tree(self) -> None:
        self.audio_ctrl.stop()
        self.file_tree.clear()
        item = self._current_item
        if item is None:
            self.lbl_tree_count.setText("")
            return
        q = self.edt_tree_filter.text().strip().lower()
        entries = [p for p in self._tree_entries if not q or q in p.lower()]
        total = len(self._tree_entries)
        shown = entries[:4000]
        self.lbl_tree_count.setText(
            f"显示 {len(shown)} / 匹配 {len(entries)} / 共 {total}"
            if len(entries) > len(shown) else f"{len(entries)} 项"
        )
        conflict_set = {p.lower() for p in self._conflict_paths_by_mod.get(item.id, set())}
        nodes: dict[str, QTreeWidgetItem] = {}
        for path in shown:
            parts = path.split("/")
            prefix = ""
            parent = self.file_tree.invisibleRootItem()
            for idx, part in enumerate(parts):
                prefix = part if idx == 0 else prefix + "/" + part
                is_last = idx == len(parts) - 1
                node = nodes.get(prefix)
                if node is None:
                    node = QTreeWidgetItem(parent, [part, ""])
                    if not is_last:
                        node.setExpanded(False)
                    nodes[prefix] = node
                    parent = node
                else:
                    parent = node
                if is_last:
                    node.setData(0, Qt.ItemDataRole.UserRole, path)
                    try:
                        size = self.manager.mod_file_size(item, path)
                        node.setText(1, fmt_size(size))
                    except Exception:
                        node.setText(1, "?")
                    node.setToolTip(0, path)
                    if path.lower() in conflict_set:
                        danger = QColor(Colors.DANGER)
                        for col in (0, 1):
                            node.setForeground(col, danger)
                        node.setToolTip(0, f"冲突: {path}")
        if len(shown) <= 120:
            self.file_tree.expandAll()
        else:
            self.file_tree.expandToDepth(0)
        self._shown_paths = list(shown)

    def on_tree_selection(self) -> None:
        items = self.file_tree.selectedItems()
        if not items:
            return
        path = items[0].data(0, Qt.ItemDataRole.UserRole)
        if not path:
            return
        self._current_preview_file = path
        base = path.rsplit("/", 1)[-1]
        self.lbl_sel_file.setText(f"已选: {base}")
        self.lbl_sel_file.setToolTip(path)
        self.btn_open_external.setEnabled(True)
        self.preview_file(path)

    # --------------------------------------------------------------- previews
    def preview_file(self, path: str) -> None:
        item = self._current_item
        if item is None:
            return
        self._current_preview_file = path
        base = path.rsplit("/", 1)[-1]
        self.lbl_sel_file.setText(f"已选: {base}")
        self.lbl_sel_file.setToolTip(path)
        self.btn_open_external.setEnabled(True)
        ext = preview.file_ext(path)
        self.btn_open_model.setVisible(item.category == "addons" and ext == "mdl")
        self.audio_ctrl.stop()
        self._preview_token += 1
        token = self._preview_token
        if self.is_task_active("preview"):
            self._pending_preview_path = path
            self._pending_preview_token = token
            return
        self._pending_preview_path = None
        self._pending_preview_token = None
        self._start_preview_worker(item, path, token)

    def _prepare_preview_data(self, item: ModItem, path: str) -> dict[str, Any]:
        ext = preview.file_ext(path)
        if item.category == "media":
            fp = item.payload_dir / normalize_path(path)
            if not fp.is_file():
                return {
                    "kind": "info",
                    "html": f"{split_path_html(path)}<br><span style='color:{Colors.DANGER}'>文件不存在</span>",
                }
            if ext in preview.VIDEO_EXTS:
                info = preview.video_info_file(str(fp))
                thumb = preview.video_thumbnail_png(str(fp))
                return {
                    "kind": "video",
                    "path": path,
                    "info": info,
                    "thumb": thumb,
                    "ffmpeg": preview.ffmpeg_path() is not None,
                }
            if ext in preview.IMAGE_EXTENSIONS:
                raw = fp.read_bytes()
                img = preview.decode_image_bytes(raw, ext)
                return {
                    "kind": "image",
                    "png": preview.pil_to_png_bytes(img),
                    "size": len(raw),
                    "width": img.width,
                    "height": img.height,
                    "path": path,
                }
            if ext in preview.AUDIO_EXTENSIONS:
                data = fp.read_bytes()
                info = preview.audio_info_bytes(data, path)
                return {"kind": "audio", "data": data, "info": info, "path": path}
            return {
                "kind": "info",
                "html": f"{split_path_html(path)}<br>大小：{fmt_size(fp.stat().st_size)}",
            }
        if item.category == "sound":
            fp = item.payload_dir / normalize_path(path)
            size = fp.stat().st_size
            if ext in preview.AUDIO_EXTENSIONS:
                data = fp.read_bytes()
                info = preview.audio_info_bytes(data, path)
                return {"kind": "audio", "data": data, "info": info, "path": path}
            return {
                "kind": "info",
                "html": f"{split_path_html(path)}<br>大小：{fmt_size(size)}<br>类型：.{esc(ext)}",
            }
        # addon VPK
        raw = self.manager.read_mod_file(item, path)
        size = len(raw)
        if ext in preview.AUDIO_EXTENSIONS:
            info = preview.audio_info_bytes(raw, path)
            return {"kind": "audio", "data": raw, "info": info, "path": path}
        if ext in preview.IMAGE_EXTENSIONS:
            img = preview.decode_image_bytes(raw, ext)
            return {
                "kind": "image",
                "png": preview.pil_to_png_bytes(img),
                "size": size,
                "width": img.width,
                "height": img.height,
                "path": path,
            }
        if ext in preview.TEXT_EXTENSIONS or ext in ("vdf", "res"):
            txt = preview.decode_text_bytes(raw)
            if len(txt) > 300_000:
                txt = txt[:300_000] + "\n\n...（已截断，文件过大）"
            return {"kind": "text", "text": txt}
        extra = ""
        if ext in ("mdl", "vvd", "vtx", "dx90.vtx", "phy"):
            extra = (
                "<br><i>点击右上方“用 HLMV 打开”预览（首次使用会提示安装/检测 HLMV）；"
                "也可用“系统打开”。</i>"
            )
        return {
            "kind": "info",
            "html": f"{split_path_html(path)}<br>大小：{fmt_size(size)}<br>类型：.{esc(ext)}{extra}",
        }

    def _start_preview_worker(self, item: ModItem, path: str, token: int) -> None:
        def work() -> dict[str, Any]:
            return self._prepare_preview_data(item, path)

        def done(result: dict[str, Any]) -> None:
            if token != self._preview_token:
                return
            current = self._current_item
            if current is None or current.id != item.id:
                return
            if self._current_preview_file != path:
                return
            self._apply_preview_result(item, path, result)

        def failed(msg: str) -> None:
            if token != self._preview_token:
                return
            self._show_info(
                f"{split_path_html(path)}<br><span style='color:{Colors.DANGER}'>预览失败：{esc(msg)}</span>"
            )

        self.start_task(
            "preview", "", work,
            on_success=done, on_error=failed, on_finished=self._preview_task_finished,
            with_progress=False,
        )

    def _preview_task_finished(self) -> None:
        pending_path = getattr(self, "_pending_preview_path", None)
        pending_token = getattr(self, "_pending_preview_token", None)
        self._pending_preview_path = None
        self._pending_preview_token = None
        if pending_path is not None and pending_token is not None:
            item = self._current_item
            if item is not None and pending_token == self._preview_token:
                self._start_preview_worker(item, pending_path, pending_token)

    def _apply_preview_result(self, item: ModItem, path: str, result: dict[str, Any]) -> None:
        kind = result.get("kind")
        if kind == "info":
            self._show_info(result.get("html", ""))
        elif kind == "text":
            self.txt_preview.setPlainText(result.get("text", ""))
            self.prev_stack.setCurrentWidget(self.page_text)
        elif kind == "image":
            self._show_image_bytes(result["png"])
            self.lbl_file_info.setText(
                f"{path} · {fmt_size(result.get('size', 0))} · "
                f"{result.get('width', 0)}x{result.get('height', 0)}"
            )
        elif kind == "audio":
            self._show_audio_preview(result["data"], path, info=result.get("info"))
        elif kind == "video":
            self._apply_video_result(path, result)

    def _preview_media_file(self, item: ModItem, path: str) -> None:
        self.preview_file(path)

    def _apply_video_result(self, path: str, result: dict[str, Any]) -> None:
        item = self._current_item
        if item is None:
            return
        fp = item.payload_dir / normalize_path(path)
        self._video_path = str(fp)
        self._video_title = path
        info = result["info"]
        meta_lines = [
            split_path_html(path),
            f"槽位：{esc(media_slot(path))} · 大小：{fmt_size(info.size)}",
            f"分辨率：{info.width}x{info.height} · 时长：{info.duration:.2f} 秒 · 编码：{esc(info.codec)}",
        ]
        self.lbl_video.setText("<br>".join(meta_lines))
        ffmpeg_ok = bool(result.get("ffmpeg"))
        self.btn_play_video.setEnabled(ffmpeg_ok)
        self.lbl_video_hint.setText(
            "FFmpeg 可用：点击播放可在管理器内解码播放。"
            if ffmpeg_ok else "未找到 ffmpeg：无法生成缩略图/播放，可自行安装 ffmpeg 或使用外部播放器。"
        )
        thumb = result.get("thumb")
        if thumb:
            pm = QPixmap()
            if pm.loadFromData(thumb):
                self.lbl_video_thumb.setPixmap(
                    pm.scaled(
                        max(320, self.lbl_video_thumb.width()), 300,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )
            else:
                self.lbl_video_thumb.setText("缩略图解码失败")
        else:
            self.lbl_video_thumb.setPixmap(QPixmap())
            self.lbl_video_thumb.setText("无缩略图（需要 ffmpeg）")
        self.prev_stack.setCurrentWidget(self.page_video)

    def _show_info(self, html_text: str) -> None:
        self.lbl_file_info.setText(html_text)
        self.prev_stack.setCurrentWidget(self.page_info)

    def _show_image_bytes(self, png_bytes: bytes) -> None:
        pm = QPixmap()
        if not pm.loadFromData(png_bytes):
            self._show_info("图片解码失败")
            return
        max_w = max(300, self.img_scroll.viewport().width() - 20)
        if pm.width() > max_w:
            pm = pm.scaledToWidth(max_w, Qt.TransformationMode.SmoothTransformation)
        self.img_label.setPixmap(pm)
        self.prev_stack.setCurrentWidget(self.page_image)

    def _show_audio_preview(
        self,
        data: bytes,
        path: str,
        info: Optional[preview.AudioInfo] = None,
    ) -> None:
        if info is None:
            info = preview.audio_info_bytes(data, path)
        lines = [
            split_path_html(path),
            f"大小：{fmt_size(len(data))}",
            f"格式：{esc(info.format)} · 采样率：{info.sample_rate} Hz · 声道：{info.channels} · 位深：{info.bits or '-'} bit",
            f"时长：{info.duration:.3f} 秒",
        ]
        self.lbl_audio.setText("<br>".join(lines))
        self.audio_ctrl.load_bytes(data, path)
        self.prev_stack.setCurrentWidget(self.page_audio)

    def on_play_video(self) -> None:
        if not self._video_path:
            return
        if not preview.ffmpeg_path():
            QMessageBox.information(
                self, "缺少 FFmpeg",
                "未找到 ffmpeg，无法在管理器内播放 .bik 视频。可重新运行 run.bat 安装依赖。",
            )
            return
        dlg = BinkPlayerDialog(self._video_path, self._video_title, self)
        dlg.show()
        dlg.start()
        self._video_dialog = dlg

    def on_open_external(self) -> None:
        item = self._current_item
        rel = getattr(self, "_current_preview_file", None)
        if item is None or not rel:
            return
        if self.is_task_active("open_external"):
            return
        self.btn_open_external.setEnabled(False)

        def work() -> str:
            rel_n = normalize_path(rel)
            if item.category == "addons":
                data = self.manager.read_mod_file(item, rel)
                dest = self.manager.data_dir / "external_preview" / item.id / rel_n
                atomic_write_bytes(dest, data)
                return str(dest)
            target = item.payload_dir / rel_n
            if not target.is_file():
                raise ManagerError(f"源文件不存在: {target}")
            return str(target)

        def done(target: str) -> None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(target))
            self.statusBar().showMessage(f"已用系统程序打开: {target}", 6000)

        def failed(msg: str) -> None:
            QMessageBox.warning(self, "打开失败", msg)

        def finished() -> None:
            if self._current_item is not None and self._current_preview_file:
                self.btn_open_external.setEnabled(True)

        if not self.start_task(
            "open_external", "正在准备外部打开...", work,
            on_success=done, on_error=failed, on_finished=finished,
            with_progress=False,
        ):
            self.btn_open_external.setEnabled(True)

    def on_open_model_viewer(self) -> None:
        item = self._current_item
        rel = getattr(self, "_current_preview_file", None)
        if item is None or not rel:
            return
        if preview.file_ext(rel) != "mdl":
            return
        if self.is_task_active("hlmv"):
            self.statusBar().showMessage("HLMV 正在准备中，请稍候", 2500)
            return
        if not self.manager.model_viewer_path():
            dlg = ModelViewerDialog(self.manager, self)
            dlg._refresh_cb = self.refresh_deploy_view
            dlg.exec()
            self.refresh_deploy_view()
            if not self.manager.model_viewer_path():
                return
        self.btn_open_model.setEnabled(False)

        def work() -> Path:
            return self.manager.launch_model_viewer(item, rel)

        def done(mdl: Path) -> None:
            self.statusBar().showMessage(f"已启动 HLMV：{mdl}", 6000)

        def failed(msg: str) -> None:
            QMessageBox.warning(self, "无法打开模型", msg)

        def finished() -> None:
            self.btn_open_model.setEnabled(True)

        if not self.start_task(
            "hlmv", "正在提取模型依赖...", work,
            on_success=done, on_error=failed, on_finished=finished,
            with_progress=False,
        ):
            self.btn_open_model.setEnabled(True)

    # ------------------------------------------------------------ mod actions
    def on_toggle_current(self) -> None:
        item = self._current_item
        if item is None:
            return
        self._toggle_mod_async(item.id, not self.manager.is_enabled(item.id))

    def on_mod_item_changed(self, cell: QTableWidgetItem) -> None:
        if self._loading or cell.column() != 0:
            return
        mid = cell.data(Qt.ItemDataRole.UserRole)
        desired = cell.checkState() == Qt.CheckState.Checked
        if not mid:
            return
        self._toggle_mod_async(mid, desired)

    def _toggle_mod(self, mod_id: str, desired: bool) -> None:
        """Synchronous compatibility helper (also used by tests/smoke)."""
        item = self.manager.items.get(mod_id)
        if item is None:
            return
        if desired == self.manager.is_enabled(mod_id):
            return
        try:
            if desired:
                self.manager.enable(mod_id)
                msg = f"已启用：{item.name}"
            else:
                self.manager.disable(mod_id)
                msg = f"已停用：{item.name}"
        except (ConflictError, ManagerError, VPKError, OSError) as exc:
            self.statusBar().showMessage(f"操作失败：{exc}", 8000)
            QMessageBox.warning(self, "无法切换", str(exc))
            self.refresh_all(select_id=mod_id)
            return
        self.statusBar().showMessage(msg, 5000)
        self.conflict_result = self.manager.compute_conflicts()
        self._rebuild_conflict_map()
        self.refresh_mods(select_id=mod_id)
        self.refresh_conflicts_view()
        self._update_nav_badge()
        self.refresh_deploy_view()
        self._mark_coverage_dirty()
        if self._current_item and self._current_item.id == mod_id:
            self.show_item(self.manager.items[mod_id])

    def _toggle_mod_async(self, mod_id: str, desired: bool) -> None:
        item = self.manager.items.get(mod_id)
        if item is None:
            return
        if desired == self.manager.is_enabled(mod_id):
            return
        key = f"toggle:{mod_id}"
        if self.is_task_active(key):
            self.statusBar().showMessage("该模组的切换任务正在进行中", 2500)
            self.refresh_mods(select_id=mod_id, refresh_detail=False)
            if self._current_item is not None and self._current_item.id == mod_id:
                enabled = self.manager.is_enabled(mod_id)
                self.btn_toggle.setText("停用 / 还原" if enabled else "启用 / 部署")
            return
        other = self.active_mutation_key()
        if other is not None and other != key:
            self.statusBar().showMessage("其他仓库/部署操作正在进行中，请稍候", 2500)
            self.refresh_mods(select_id=mod_id, refresh_detail=False)
            if self._current_item is not None and self._current_item.id == mod_id:
                enabled = self.manager.is_enabled(mod_id)
                self.btn_toggle.setText("停用 / 还原" if enabled else "启用 / 部署")
            return

        def work() -> None:
            if desired:
                self.manager.enable(mod_id)
            else:
                self.manager.disable(mod_id)

        def done(_result: object) -> None:
            self.statusBar().showMessage(
                f"{'已启用' if desired else '已停用'}：{item.name}", 5000
            )
            self.refresh_mods(select_id=mod_id)
            self.refresh_deploy_view()
            self._mark_coverage_dirty()
            self._recompute_conflicts_async()

        def failed(msg: str) -> None:
            QMessageBox.warning(self, "无法切换", msg)
            self.refresh_all(select_id=mod_id, async_conflicts=True)

        def finished() -> None:
            if hasattr(self, "mod_table"):
                self.mod_table.setEnabled(True)
            if hasattr(self, "btn_toggle"):
                self.btn_toggle.setEnabled(self._current_item is not None)

        if hasattr(self, "mod_table"):
            self.mod_table.setEnabled(False)
        self.btn_toggle.setEnabled(False)
        if not self.start_task(
            key, f"正在{'启用' if desired else '停用'} {item.name}...", work,
            on_success=done, on_error=failed, on_finished=finished,
            with_progress=False,
        ):
            if hasattr(self, "mod_table"):
                self.mod_table.setEnabled(True)
            self.btn_toggle.setEnabled(True)

    def on_move_addon(self, delta: int) -> None:
        item = self._current_item
        if item is None or item.category != "addons" or not self.manager.is_enabled(item.id):
            return
        key = f"move:{item.id}"
        if self.is_task_active(key):
            return
        other = self.active_mutation_key()
        if other is not None and other != key:
            self.statusBar().showMessage("其他仓库/部署操作正在进行中，请稍候", 2500)
            return
        self.btn_up.setEnabled(False)
        self.btn_down.setEnabled(False)

        def work() -> None:
            self.manager.move_addon(item.id, delta)

        def done(_result: object) -> None:
            self.refresh_mods(select_id=item.id, refresh_detail=False)
            self.refresh_conflicts_view()
            self._recompute_conflicts_async()
            self.refresh_deploy_view()
            self._mark_coverage_dirty()
            self.statusBar().showMessage("已调整 addonlist 顺序（排位靠后者覆盖靠前者）", 4000)

        def failed(msg: str) -> None:
            QMessageBox.warning(self, "调整顺序失败", msg)

        def finished() -> None:
            cur = self._current_item
            if cur is not None and cur.category == "addons":
                enabled = self.manager.is_enabled(cur.id)
                self.btn_up.setEnabled(enabled)
                self.btn_down.setEnabled(enabled)

        self.start_task(
            key, "正在调整加载顺序...", work,
            on_success=done, on_error=failed, on_finished=finished,
            with_progress=False,
        )

    # --------------------------------------------------------------- imports
    def _import_task_finished(self) -> None:
        if hasattr(self, "btn_import_menu"):
            self.btn_import_menu.setEnabled(True)
        if hasattr(self, "btn_refresh"):
            self.btn_refresh.setEnabled(True)
        if hasattr(self, "btn_restore"):
            self.btn_restore.setEnabled(True)
        if hasattr(self, "mod_table"):
            self.mod_table.setEnabled(True)
        if hasattr(self, "cat_tree"):
            self.cat_tree.setEnabled(True)

    def _begin_import_ui(self) -> None:
        self.btn_import_menu.setEnabled(False)
        self.btn_refresh.setEnabled(False)
        self.btn_restore.setEnabled(False)
        self.mod_table.setEnabled(False)
        self.cat_tree.setEnabled(False)

    def on_import_pack(self) -> None:
        other = self.active_mutation_key()
        if other is not None:
            self.statusBar().showMessage("其他仓库/部署操作正在进行中，请稍候", 2500)
            return
        pr = self.manager.config.pack_root
        start = str(pr) if pr and pr.is_dir() else str(Path(self.manager.data_dir).parent.parent)
        folder = QFileDialog.getExistingDirectory(self, "选择整合包目录（含 media / sound / VPK）", start)
        if not folder:
            return
        try:
            self.manager.config.set_pack_root(folder)
        except OSError as exc:
            QMessageBox.warning(self, "保存配置失败", f"无法保存整合包路径: {exc}")
            return
        self._begin_import_ui()

        def work(progress) -> dict:
            return self.manager.import_pack(folder, progress=progress)

        def done(result: dict) -> None:
            self.refresh_all(async_conflicts=True)
            QMessageBox.information(
                self, "导入完成",
                f"整合包：{folder}\n新增/导入：{result['imported']}，跳过已存在：{result['skipped']}\n"
                f"仓库现有模组：{result['total']} 个（其中 VPK {result['vpks']} 个）。",
            )

        def failed(msg: str) -> None:
            QMessageBox.critical(self, "导入失败", msg)

        if not self.start_task(
            "import", "正在导入整合包（硬链接，不占双倍空间）...", work,
            on_success=done, on_error=failed, on_finished=self._import_task_finished,
            with_progress=True, progress_max=100,
        ):
            self._import_task_finished()

    def on_import_vpk(self) -> None:
        if self.active_mutation_key() is not None:
            self.statusBar().showMessage("其他仓库/部署操作正在进行中，请稍候", 2500)
            return
        files, _ = QFileDialog.getOpenFileNames(
            self, "选择 VPK 文件", "", "VPK 模组 (*.vpk);;所有文件 (*)"
        )
        if not files:
            return
        self._begin_import_ui()

        def work(progress) -> list:
            return self.manager.repo.import_addons(files, progress=progress)

        def done(result: list) -> None:
            self.refresh_all(async_conflicts=True)
            self.statusBar().showMessage(f"已导入 VPK：{len(result)} 项", 4000)

        def failed(msg: str) -> None:
            QMessageBox.critical(self, "导入失败", msg)

        if not self.start_task(
            "import", "正在导入 VPK...", work,
            on_success=done, on_error=failed, on_finished=self._import_task_finished,
            with_progress=True, progress_max=max(1, len(files)),
        ):
            self._import_task_finished()

    def on_import_loose(self, category: str) -> None:
        if self.active_mutation_key() is not None:
            self.statusBar().showMessage("其他仓库/部署操作正在进行中，请稍候", 2500)
            return
        start = ""
        pr = self.manager.config.pack_root
        if pr and pr.is_dir():
            sub = pr / category
            if sub.is_dir():
                start = str(sub)
        label = "media (.bik 视频)" if category == "media" else "sound (wav/mp3 语音)"
        folder = QFileDialog.getExistingDirectory(self, f"选择 {label} 文件夹", start)
        if not folder:
            return
        self._begin_import_ui()

        def work(progress) -> list:
            if category == "media":
                return self.manager.repo.import_media([folder], progress=progress)
            return self.manager.repo.import_sound([folder], progress=progress)

        def done(_result: list) -> None:
            self.refresh_all(async_conflicts=True)
            self.statusBar().showMessage(f"已导入 {category} 文件夹", 4000)

        def failed(msg: str) -> None:
            QMessageBox.critical(self, "导入失败", msg)

        if not self.start_task(
            "import", "正在导入文件（硬链接）...", work,
            on_success=done, on_error=failed, on_finished=self._import_task_finished,
            with_progress=True, progress_max=100,
        ):
            self._import_task_finished()

    def on_manual_refresh(self) -> None:
        if self._tasks:
            self.statusBar().showMessage("后台任务进行中，稍后再刷新", 3000)
            return
        self.refresh_all(async_conflicts=True)

    # --------------------------------------------------------------- system
    def on_set_game_root(self) -> None:
        start = str(self.manager.game_root) if self.manager.game_root else ""
        folder = QFileDialog.getExistingDirectory(self, "选择 left4dead2 目录（或包含它的游戏根目录）", start)
        if not folder:
            return
        p = Path(folder)
        if not (p / "gameinfo.txt").is_file() and not (p / "addons").is_dir() and not (p / "left4dead2").is_dir():
            ret = QMessageBox.question(
                self, "目录确认",
                f"目录 {folder} 看起来不像 L4D2 的 left4dead2 目录。仍然使用吗？",
            )
            if ret != QMessageBox.StandardButton.Yes:
                return
        try:
            self.manager.config.set_game_root(folder)
        except OSError as exc:
            QMessageBox.warning(self, "保存配置失败", f"无法保存游戏目录: {exc}")
            return
        self._vanilla_index = None
        self._coverage_analyzer = None
        self._coverage_dirty = True
        self.refresh_all(async_conflicts=True)
        self.statusBar().showMessage(f"已设置游戏目录：{self.manager.config.game_root}", 5000)
