"""Coverage radar page mixin (vanilla index + semantic slots)."""
from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ...coverage import CoverageAnalyzer
from ...vanilla import VanillaIndex
from .. import icons
from ..formatting import esc, esc_wrap
from ..theme import Colors
from ..widgets.common import Card, make_button


class CoveragePageMixin:
    def _build_coverage_tab(self, tab: Optional[QWidget] = None) -> None:
        if tab is None:
            tab = QWidget()
            self.tabs.addTab(tab, icons.icon("activity", Colors.MUTED), "覆盖率雷达")
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        header_card = Card()
        top = QHBoxLayout(header_card)
        top.setContentsMargins(12, 8, 12, 8)
        top.setSpacing(10)
        title = QLabel("换装覆盖率雷达")
        title.setObjectName("sectionTitle")
        subtitle = QLabel("基于原版资产基准 + 物品语义分类")
        subtitle.setObjectName("muted")
        self.lbl_vanilla_status = QLabel("")
        self.lbl_vanilla_status.setObjectName("muted")
        self.lbl_vanilla_status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.btn_rescan_vanilla = make_button("重新扫描原版资产", icon_name="refresh")
        self.btn_rescan_vanilla.clicked.connect(self.on_rescan_vanilla)
        top.addWidget(title)
        top.addWidget(subtitle)
        top.addSpacing(8)
        top.addWidget(self.lbl_vanilla_status, 1)
        top.addWidget(self.btn_rescan_vanilla)
        lay.addWidget(header_card)

        progress_card = Card()
        pcard = QVBoxLayout(progress_card)
        pcard.setContentsMargins(12, 10, 12, 10)
        pcard.setSpacing(6)
        prow = QHBoxLayout()
        prow.setSpacing(12)
        self.cov_progress = QProgressBar()
        self.cov_progress.setFormat("%v / %m 槽位")
        self.cov_progress.setMinimumHeight(22)
        self.lbl_cov_summary = QLabel("")
        self.lbl_cov_summary.setObjectName("muted")
        prow.addWidget(self.cov_progress, 1)
        prow.addWidget(self.lbl_cov_summary)
        pcard.addLayout(prow)
        self.lbl_cov_groups = QLabel("")
        self.lbl_cov_groups.setWordWrap(True)
        self.lbl_cov_groups.setObjectName("muted")
        pcard.addWidget(self.lbl_cov_groups)
        lay.addWidget(progress_card)

        split = QSplitter(Qt.Orientation.Vertical)
        split.setChildrenCollapsible(False)
        lay.addWidget(split, 1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.cov_widget = QWidget()
        self.cov_layout = QVBoxLayout(self.cov_widget)
        self.cov_layout.setContentsMargins(2, 2, 2, 2)
        self.cov_layout.setSpacing(8)
        scroll.setWidget(self.cov_widget)
        split.addWidget(scroll)

        detail = Card()
        dlay = QVBoxLayout(detail)
        dlay.setContentsMargins(12, 10, 12, 10)
        dlay.setSpacing(6)
        self.lbl_cov_slot_title = QLabel("点击任意物品槽位查看详情")
        self.lbl_cov_slot_title.setObjectName("sectionTitle")
        self.lbl_cov_slot_title.setWordWrap(True)
        self.lbl_cov_slot_detail = QLabel("")
        self.lbl_cov_slot_detail.setWordWrap(True)
        self.lbl_cov_slot_detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_cov_slot_detail.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.btn_cov_search = make_button("在仓库里搜可用 Mod", icon_name="search")
        self.btn_cov_search.setEnabled(False)
        self.btn_cov_search.clicked.connect(self.on_cov_search_mods)
        self.btn_cov_make = make_button("直接制作替换 Mod", icon_name="wand")
        self.btn_cov_make.setEnabled(False)
        self.btn_cov_make.clicked.connect(self.on_cov_make_mod)
        row.addWidget(self.btn_cov_search)
        row.addWidget(self.btn_cov_make)
        row.addStretch(1)
        dlay.addWidget(self.lbl_cov_slot_title)
        dlay.addWidget(self.lbl_cov_slot_detail)
        dlay.addLayout(row)
        split.addWidget(detail)
        split.setStretchFactor(0, 5)
        split.setStretchFactor(1, 2)
        split.setSizes([520, 190])

    # ------------------------------------------------------------- lifecycle
    def on_main_tab_changed(self, index: int) -> None:
        if hasattr(self, "coverage_tab_index") and index == self.coverage_tab_index and self._coverage_dirty:
            self.refresh_coverage()

    def _mark_coverage_dirty(self) -> None:
        self._coverage_dirty = True
        if (
            hasattr(self, "coverage_tab_index")
            and self.tabs.currentIndex() == self.coverage_tab_index
        ):
            self.refresh_coverage()

    def ensure_vanilla(self, force: bool = False) -> VanillaIndex:
        if self._vanilla_index is not None and not force:
            return self._vanilla_index
        g = self.manager.require_game_root()
        cache = self.manager.data_dir / "vanilla_index.json"
        self._vanilla_index = VanillaIndex.load_or_build(g, cache, force=force)
        return self._vanilla_index

    def _load_coverage_bundle(self, force: bool) -> tuple[VanillaIndex, CoverageAnalyzer, dict]:
        vi = self._vanilla_index
        if vi is None or force:
            g = self.manager.require_game_root()
            cache = self.manager.data_dir / "vanilla_index.json"
            vi = VanillaIndex.load_or_build(g, cache, force=force)
        analyzer = CoverageAnalyzer(self.manager, vi, catalog=getattr(self, "_catalog", None))
        res = analyzer.analyze()
        return vi, analyzer, res

    def on_rescan_vanilla(self) -> None:
        if self.is_task_active("coverage"):
            self._coverage_dirty = True
            self._coverage_force = True
            self.statusBar().showMessage("覆盖率扫描进行中，完成后将重新计算", 3000)
            return
        self.refresh_coverage(force=True)

    def refresh_coverage(self, force: bool = False) -> None:
        if not hasattr(self, "cov_layout"):
            return
        if self.is_task_active("coverage"):
            self._coverage_dirty = True
            self._coverage_force = bool(getattr(self, "_coverage_force", False) or force)
            return
        self._coverage_dirty = False
        self._coverage_force = False
        self.lbl_vanilla_status.setText("正在扫描原版资产并计算覆盖率...")
        if hasattr(self, "btn_rescan_vanilla"):
            self.btn_rescan_vanilla.setEnabled(False)

        def work() -> tuple[VanillaIndex, CoverageAnalyzer, dict]:
            return self._load_coverage_bundle(force)

        def done(bundle: tuple[VanillaIndex, CoverageAnalyzer, dict]) -> None:
            vi, analyzer, res = bundle
            self._vanilla_index = vi
            if self._coverage_dirty:
                return
            self._coverage_analyzer = analyzer
            self._coverage_result = res
            self._render_coverage(vi, res)

        def failed(msg: str) -> None:
            self.lbl_vanilla_status.setObjectName("statusError")
            self.lbl_vanilla_status.setText(f"覆盖率计算失败: {msg}")
            style = self.lbl_vanilla_status.style()
            style.unpolish(self.lbl_vanilla_status)
            style.polish(self.lbl_vanilla_status)
            self.statusBar().showMessage(f"覆盖率计算失败: {msg}", 6000)

        def finished() -> None:
            if hasattr(self, "btn_rescan_vanilla"):
                self.btn_rescan_vanilla.setEnabled(True)
            if self._coverage_dirty:
                self.refresh_coverage(force=bool(getattr(self, "_coverage_force", False)))
            elif self._coverage_result is not None:
                self._update_coverage_frame()

        if not self.start_task(
            "coverage", "正在扫描原版资产并计算覆盖率...", work,
            on_success=done, on_error=failed, on_finished=finished,
            with_progress=False,
        ):
            if hasattr(self, "btn_rescan_vanilla"):
                self.btn_rescan_vanilla.setEnabled(True)

    def _update_coverage_frame(self) -> None:
        vi = self._vanilla_index
        res = self._coverage_result
        if vi is None or res is None:
            return
        self.lbl_vanilla_status.setObjectName("muted")
        labels = ", ".join(s["label"] for s in vi.sources)
        self.lbl_vanilla_status.setText(f"原版文件 {len(vi)}（{labels}）")
        style = self.lbl_vanilla_status.style()
        style.unpolish(self.lbl_vanilla_status)
        style.polish(self.lbl_vanilla_status)
        self.cov_progress.setMaximum(max(1, res["slot_total"]))
        self.cov_progress.setValue(res["slot_covered"])
        pct = res["slot_progress"] * 100.0
        files = res["files"]
        self.lbl_cov_summary.setText(
            f"槽位 {res['slot_covered']}/{res['slot_total']} ({pct:.1f}%) · "
            f"已启用 {files['active_total']} 路径（精确覆盖原版 {files['exact_cover']} · 模组新增 {files['mod_new']}）· "
            f"原版未覆盖 {files['vanilla_untouched']}"
        )
        gs = res["groups"]
        self.lbl_cov_groups.setText(" · ".join(
            f"<b>{esc(g)}</b> {gs[g]['covered']}/{gs[g]['total']}"
            for g in res["group_order"] if g in gs and gs[g]["total"]
        ))

    def _render_coverage(self, vi: VanillaIndex, res: dict[str, Any]) -> None:
        self._update_coverage_frame()
        gs = res["groups"]
        while self.cov_layout.count():
            item = self.cov_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        by_group: dict[str, list[dict]] = {}
        for it in res["items"]:
            by_group.setdefault(it["group"], []).append(it)
        for group in res["group_order"]:
            items = by_group.get(group)
            if not items:
                continue
            gs_rec = gs.get(group, {})
            header = QLabel(
                f"{esc(group)}  ·  {gs_rec.get('covered', 0)}/{gs_rec.get('total', 0)} 槽位  ·  {len(items)} 项"
            )
            header.setObjectName("sectionTitle")
            self.cov_layout.addWidget(header)
            grid = QGridLayout()
            grid.setSpacing(8)
            cols = 3
            for i, it in enumerate(items):
                card = Card("coverageCard")
                clay = QVBoxLayout(card)
                clay.setContentsMargins(10, 8, 10, 10)
                clay.setSpacing(6)
                title_lbl = QLabel(
                    f"<b>{esc(it['name'])}</b> <span style='color:{Colors.MUTED}'>"
                    f"{it['covered_slots']}/{it['total_slots']}</span>"
                )
                title_lbl.setWordWrap(True)
                title_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                clay.addWidget(title_lbl)
                for slot_name, sdata in it["slots"].items():
                    if sdata["covered"]:
                        if sdata["conflict"]:
                            state = "conflict"
                            badge = f"{sdata['winner']} +{len(sdata['mods']) - 1}"
                        else:
                            state = "covered"
                            badge = sdata["winner"]
                    else:
                        state = "missing"
                        badge = "未覆盖"
                    btn = make_button(f"{slot_name}\n{badge}")
                    btn.setProperty("coverage", state)
                    btn.setMinimumHeight(44)
                    btn.setToolTip(
                        "路径: " + ", ".join(sdata["patterns"])
                        + ("\n覆盖: " + ", ".join(m["name"] for m in sdata["mods"]) if sdata["mods"] else "")
                    )
                    btn.clicked.connect(
                        lambda checked=False, itm=it, sn=slot_name, sd=sdata:
                        self.on_cov_slot_clicked(itm, sn, sd)
                    )
                    clay.addWidget(btn)
                grid.addWidget(card, i // cols, i % cols)
            holder = QWidget()
            holder.setLayout(grid)
            self.cov_layout.addWidget(holder)
        self.cov_layout.addStretch(1)

    # --------------------------------------------------------------- actions
    def on_cov_slot_clicked(self, item: dict, slot_name: str, slot: dict) -> None:
        self._cov_selected_slot = (item, slot_name, slot)
        state = "已覆盖" if slot["covered"] else "未覆盖"
        if slot["conflict"]:
            state += "（存在冲突，橙色）"
        self.lbl_cov_slot_title.setText(f"{esc(item['name'])}  ·  {esc(slot_name)}  ·  {state}")
        pats = "<br>".join(f"&nbsp;&nbsp;- {esc_wrap(p)}" for p in slot["patterns"])
        mods = ""
        if slot["mods"]:
            mods = "<br><b>覆盖者：</b><br>" + "<br>".join(
                f"&nbsp;&nbsp;- {esc(m['name'])}" + ("（覆盖者）" if m["name"] == slot["winner"] else "")
                for m in slot["mods"]
            )
        mods_block = mods if mods else f"<span style='color:{Colors.DANGER}'>当前没有已启用模组覆盖此槽位</span>"
        detail = (
            f"<b>虚拟路径（支持通配）：</b><br>{pats}<br>"
            f"原版基准中存在：{'是' if slot['vanilla_exists'] else '否'}<br>"
            f"{mods_block}"
        )
        self.lbl_cov_slot_detail.setText(detail)
        self.btn_cov_search.setEnabled(True)
        has_concrete_vtf = any(
            p.lower().endswith(".vtf") and not any(ch in p for ch in "*?[")
            for p in slot["patterns"]
        )
        self.btn_cov_make.setEnabled(has_concrete_vtf)
        self.btn_cov_make.setToolTip(
            "" if has_concrete_vtf else "该槽位没有单个确定的 .vtf 目标（通配槽位）"
        )

    def on_cov_search_mods(self) -> None:
        if not self._cov_selected_slot or not self._coverage_analyzer:
            return
        if self.is_task_active("cov_search"):
            return
        item, slot_name, slot = self._cov_selected_slot
        analyzer = self._coverage_analyzer
        patterns = list(slot["patterns"])

        def work() -> list[dict]:
            hits: list[dict] = []
            seen: set[tuple[str, str]] = set()
            for pat in patterns:
                for h in analyzer.find_repo_mods_for_pattern(pat):
                    key = (h["id"], h["path"])
                    if key not in seen:
                        seen.add(key)
                        hits.append(h)
            return hits

        def done(hits: list[dict]) -> None:
            if not hits:
                QMessageBox.information(
                    self, "仓库搜索",
                    f"仓库中没有模组覆盖“{item['name']} / {slot_name}”。\n"
                    "可以点击“直接制作替换 Mod”用贴图工作台自制。",
                )
                return
            lines = [
                f"{'[已启用]' if h['enabled'] else '[未启用]'} {h['name']}  ({h['path']})"
                for h in hits[:80]
            ]
            if len(hits) > 80:
                lines.append(f"... 以及另外 {len(hits) - 80} 条")
            QMessageBox.information(self, "仓库中的可用 Mod", f"找到 {len(hits)} 个条目覆盖该槽位：\n\n" + "\n".join(lines))

        def failed(msg: str) -> None:
            QMessageBox.warning(self, "搜索失败", msg)

        self.start_task(
            "cov_search", "正在搜索仓库可用模组...", work,
            on_success=done, on_error=failed, with_progress=False,
        )

    def on_cov_make_mod(self) -> None:
        if not self._cov_selected_slot:
            return
        item, slot_name, slot = self._cov_selected_slot
        target = next((
            p for p in slot["patterns"]
            if p.lower().endswith(".vtf") and not any(ch in p for ch in "*?[")
        ), None)
        if not target:
            QMessageBox.information(self, "无法直接制作", "该槽位不是单个具体的 .vtf 路径。")
            return
        self.tabs.setCurrentIndex(self.studio_tab_index)
        self.studio_tabs.setCurrentIndex(0)
        self.studio_load_target(target, source="vanilla")
