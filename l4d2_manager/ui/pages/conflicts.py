"""Conflict center page mixin."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...constants import CONFLICT_CATEGORY_ORDER
from ...models import ModItem
from .. import icons
from ..formatting import fmt_size
from ..theme import Colors, mono_font
from ..widgets.common import Card


class ConflictsPageMixin:
    def _build_conflicts_tab(self, tab: Optional[QWidget] = None) -> None:
        if tab is None:
            tab = QWidget()
            self.tabs.addTab(tab, icons.icon("alert", Colors.MUTED), "冲突中心")
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        bar_card = Card()
        bar = QHBoxLayout(bar_card)
        bar.setContentsMargins(10, 8, 10, 8)
        bar.setSpacing(8)
        self.edt_conf_search = QLineEdit()
        self.edt_conf_search.setPlaceholderText("搜索冲突路径或模组名...")
        self.edt_conf_search.addAction(
            icons.icon("search", Colors.MUTED, 15),
            QLineEdit.ActionPosition.LeadingPosition,
        )
        self.edt_conf_search.setClearButtonEnabled(True)
        self.edt_conf_search.textChanged.connect(self.refresh_conflicts_view)
        self.cmb_conf_cat = QComboBox()
        self.cmb_conf_cat.addItem("全部分类", "all")
        for c in CONFLICT_CATEGORY_ORDER:
            self.cmb_conf_cat.addItem(c, c)
        self.cmb_conf_cat.currentIndexChanged.connect(self.refresh_conflicts_view)
        self.chk_conf_active = QCheckBox("仅显示已启用模组间的冲突")
        self.chk_conf_active.toggled.connect(self.refresh_conflicts_view)
        self.lbl_conf_stats = QLabel("")
        self.lbl_conf_stats.setObjectName("muted")
        self.lbl_conf_stats.setProperty("mono", "true")
        bar.addWidget(self.edt_conf_search, 1)
        bar.addWidget(self.cmb_conf_cat)
        bar.addWidget(self.chk_conf_active)
        bar.addWidget(self.lbl_conf_stats)
        lay.addWidget(bar_card)

        split = QSplitter(Qt.Orientation.Vertical)
        split.setChildrenCollapsible(False)
        lay.addWidget(split, 1)
        self.conf_table = QTableWidget(0, 6)
        self.conf_table.setHorizontalHeaderLabels(
            ["类别", "内部路径", "涉及模组", "已启用冲突", "内容相同", "覆盖者"]
        )
        self.conf_table.verticalHeader().setVisible(False)
        self.conf_table.setShowGrid(False)
        self.conf_table.verticalHeader().setDefaultSectionSize(34)
        self.conf_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.conf_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.conf_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.conf_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.conf_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for c in (2, 3, 4, 5):
            self.conf_table.horizontalHeader().setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        self.conf_table.itemSelectionChanged.connect(self.on_conflict_selection)
        split.addWidget(self.conf_table)
        self.txt_conf_detail = QPlainTextEdit()
        self.txt_conf_detail.setReadOnly(True)
        self.txt_conf_detail.setMaximumHeight(205)
        self.txt_conf_detail.setFont(mono_font(9))
        self.txt_conf_detail.setPlaceholderText("选择一条冲突查看涉及模组、启用状态与覆盖顺序。")
        split.addWidget(self.txt_conf_detail)
        split.setStretchFactor(0, 4)
        split.setStretchFactor(1, 1)
        split.setSizes([520, 190])
        self._conf_view_rows: list[dict] = []

    def _rebuild_conflict_map(self) -> None:
        mapping: dict[str, set[str]] = {}
        for rec in self.conflict_result.get("conflicts", []):
            for ref in rec["mods"]:
                if not ref.get("external"):
                    mapping.setdefault(ref["id"], set()).add(rec["path"])
        self._conflict_paths_by_mod = mapping

    def refresh_conflicts_view(self) -> None:
        if not hasattr(self, "conf_table"):
            return
        q = self.edt_conf_search.text().strip().lower()
        cat = self.cmb_conf_cat.currentData()
        active_only = self.chk_conf_active.isChecked()
        rows = []
        for rec in self.conflict_result.get("conflicts", []):
            if cat != "all" and rec["category"] != cat:
                continue
            if active_only and not rec["active_conflict"]:
                continue
            if q:
                hay = rec["path"].lower() + " " + " ".join(r["name"].lower() for r in rec["mods"])
                if q not in hay:
                    continue
            rows.append(rec)
        self._conf_view_rows = rows
        self.conf_table.setRowCount(len(rows))
        danger = QColor(Colors.DANGER)
        danger_soft = QColor("#FCA5A5")
        for i, rec in enumerate(rows):
            self.conf_table.setItem(i, 0, QTableWidgetItem(rec["category"]))
            p_item = QTableWidgetItem(rec["path"])
            if rec["active_conflict"]:
                p_item.setForeground(danger_soft)
                f = p_item.font()
                f.setBold(True)
                p_item.setFont(f)
            elif rec["identical"]:
                p_item.setForeground(QColor(Colors.MUTED))
            self.conf_table.setItem(i, 1, p_item)
            self.conf_table.setItem(i, 2, QTableWidgetItem(str(len(rec["mods"]))))
            active_item = QTableWidgetItem("是" if rec["active_conflict"] else "否")
            if rec["active_conflict"]:
                active_item.setForeground(danger)
            self.conf_table.setItem(i, 3, active_item)
            self.conf_table.setItem(i, 4, QTableWidgetItem("是" if rec["identical"] else "否"))
            self.conf_table.setItem(i, 5, QTableWidgetItem(rec.get("winner") or "-"))
        self.lbl_conf_stats.setText(
            f"显示 {len(rows)} / 总 {self.conflict_result.get('total', 0)} 条，"
            f"已启用冲突 {self.conflict_result.get('active_total', 0)} 条"
        )

    def on_conflict_selection(self) -> None:
        rows = self.conf_table.selectionModel().selectedRows()
        if not rows:
            return
        idx = rows[0].row()
        if idx < 0 or idx >= len(self._conf_view_rows):
            return
        rec = self._conf_view_rows[idx]
        lines = [
            f"冲突路径：{rec['path']}",
            f"分类：{rec['category']}    内容相同：{'是（重复文件）' if rec['identical'] else '否（不同内容会互相覆盖）'}",
            f"已启用冲突：{'是' if rec['active_conflict'] else '否'}",
            "",
            "涉及模组：",
        ]
        for r in rec["mods"]:
            mark = "[已启用]" if r["active"] else "[未启用]"
            win = "  <- 当前覆盖者（排位最后）" if rec.get("winner_id") == r["id"] else ""
            crc = f"CRC={r['crc']:08x}" if r.get("crc") is not None else "CRC=-"
            lines.append(
                f"  {mark}  [{r['category']}] {r['name']}  ({crc}, {fmt_size(r['size'])}){win}"
            )
        lines.append("")
        lines.append("说明：同一路径被多个模组修改时，按启用/加载顺序排位靠后者覆盖靠前者；")
        lines.append("可到“模组库”选中 addon 后用“提高/降低加载优先级”调整。")
        self.txt_conf_detail.setPlainText("\n".join(lines))

    def update_mod_conflicts_text(self, item: ModItem) -> None:
        recs = []
        for rec in self.conflict_result.get("conflicts", []):
            if any(r["id"] == item.id for r in rec["mods"]):
                recs.append(rec)
        if not recs:
            self.txt_mod_conflicts.setPlainText("此模组没有内部路径冲突。")
            return
        lines = [f"此模组涉及 {len(recs)} 条冲突路径：", ""]
        for rec in recs:
            flags = []
            if rec["active_conflict"]:
                flags.append("已启用冲突")
            if rec["identical"]:
                flags.append("内容相同")
            others = [
                f"{r['name']}[{'启用' if r['active'] else '未启用'}]"
                for r in rec["mods"] if r["id"] != item.id
            ]
            lines.append(f"- {rec['path']}  ({rec['category']}{', ' + ', '.join(flags) if flags else ''})")
            lines.append(f"    与: {'; '.join(others)}")
            if rec.get("winner"):
                lines.append(f"    当前覆盖者: {rec['winner']}")
        self.txt_mod_conflicts.setPlainText("\n".join(lines))

    def _update_nav_badge(self) -> None:
        badge = getattr(self, "_nav_badge", None)
        if badge is None:
            return
        active = int(self.conflict_result.get("active_total", 0))
        total = int(self.conflict_result.get("total", 0))
        if active > 0:
            badge.setText(str(active))
            badge.setToolTip(f"已启用模组间冲突 {active} 条 · 总冲突 {total} 条")
            badge.setVisible(True)
            badge.adjustSize()
            if hasattr(self, "_position_nav_badge"):
                self._position_nav_badge()
        else:
            badge.setVisible(False)
            badge.setToolTip(f"当前无已启用冲突 · 总冲突 {total} 条")
