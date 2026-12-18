"""Deploy/restore page mixin."""
from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from ... import preview
from .. import icons
from ..dialogs.preview import ModelViewerDialog
from ..formatting import esc
from ..theme import Colors, mono_font
from ..widgets.common import Card, make_button


class DeployPageMixin:
    def _build_deploy_tab(self, tab: Optional[QWidget] = None) -> None:
        if tab is None:
            tab = QWidget()
            self.tabs.addTab(tab, icons.icon("deploy", Colors.MUTED), "部署与还原")
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        info_card = Card()
        info_lay = QVBoxLayout(info_card)
        info_lay.setContentsMargins(14, 12, 14, 12)
        info = QLabel(
            "部署机制\n"
            "- Addons：启用时硬链接到 left4dead2/addons/ 并写入 addonlist.txt（1/0 与顺序），停用时移除链接并置 0。\n"
            "- Media / Sound：首次覆盖原版文件前自动备份到仓库的 backup/；部署优先使用硬链接（同分区免管理员），"
            "停用时删除部署文件并按备份还原原版；每个模组的部署清单保存在 data/deployed/。\n"
            "- 所有部署均记录 Manifest，可一键还原；部署失败会自动回滚已写入的文件。"
        )
        info.setWordWrap(True)
        info.setObjectName("muted")
        info_lay.addWidget(info)
        lay.addWidget(info_card)

        summary_card = Card()
        summary_lay = QVBoxLayout(summary_card)
        summary_lay.setContentsMargins(14, 10, 14, 10)
        self.lbl_deploy_summary = QLabel("")
        self.lbl_deploy_summary.setWordWrap(True)
        summary_lay.addWidget(self.lbl_deploy_summary)
        self.lbl_env = QLabel("")
        self.lbl_env.setWordWrap(True)
        self.lbl_env.setObjectName("muted")
        summary_lay.addWidget(self.lbl_env)
        lay.addWidget(summary_card)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.btn_restore2 = make_button(
            "全部停用并还原原版",
            icon_name="rotate-ccw",
            variant="dangerOutline",
            icon_color=Colors.DANGER,
            tooltip="停用所有管理器启用的模组并还原 media/sound 原版备份",
        )
        self.btn_restore2.clicked.connect(self.on_restore_all)
        btn_cache = make_button("snd_rebuildaudiocache 说明", icon_name="info")
        btn_cache.clicked.connect(self.on_audio_cache_hint)
        btn_viewer = make_button("安装模型查看器 (HLMV)", icon_name="monitor")
        btn_viewer.clicked.connect(self.open_model_viewer_dialog)
        row.addWidget(self.btn_restore2)
        row.addWidget(btn_cache)
        row.addWidget(btn_viewer)
        row.addStretch(1)
        lay.addLayout(row)

        list_card = Card()
        list_lay = QVBoxLayout(list_card)
        list_lay.setContentsMargins(10, 10, 10, 10)
        self.txt_deploy_list = QPlainTextEdit()
        self.txt_deploy_list.setReadOnly(True)
        self.txt_deploy_list.setFont(mono_font(9))
        list_lay.addWidget(self.txt_deploy_list)
        lay.addWidget(list_card, 1)

    def refresh_deploy_view(self) -> None:
        if not hasattr(self, "lbl_deploy_summary"):
            return
        sm = self.manager.deployed_summary()
        addons = sm["addons"]
        media = sm["media"]
        sound = sm["sound"]
        g = self.manager.game_root
        lines = [
            f"<b>游戏目录：</b>{esc(str(g) if g else '未设置')}<br>"
            f"<b>addonlist.txt：</b>{esc(str(g / 'addonlist.txt') if g else '-')}<br>"
            f"<b>已启用：</b>Addons {len(addons)} 个 · Media {len(media)} 个 · Sound {len(sound)} 个；"
            f"原版备份文件 {sm['backup_files']} 个",
        ]
        self.lbl_deploy_summary.setText("<br>".join(lines))
        ff = preview.ffmpeg_path()
        ff_src = preview.ffmpeg_source()
        ff_text = (
            f"{'内置 imageio-ffmpeg' if ff_src == 'bundled' else ff_src}"
            f"{' (' + str(ff) + ')' if ff else ''}"
        )
        probe_text = preview.ffprobe_path() or "未单独安装（使用 ffmpeg 解析元数据）"
        try:
            import srctools  # noqa: F401
            vtf_text = "srctools 可用"
        except Exception:
            vtf_text = "缺失（pip install srctools）"
        mv = self.manager.model_viewer_path()
        mv_text = str(mv) if mv else "未安装（可在下方“安装模型查看器”中配置 HLMV）"
        self.lbl_env.setText(
            f"预览依赖自检：FFmpeg = {ff_text} · ffprobe = {probe_text} · VTF 解码 = {vtf_text} · "
            f"音频 = QtMultimedia · 文本/图片 = 内置<br>3D 模型查看器：{esc(mv_text)}"
        )
        out = []
        for label, key in (("Addons", "addons"), ("Media", "media"), ("Sound", "sound")):
            out.append(f"【{label}】")
            if not sm[key]:
                out.append("  (无)")
            for it in sm[key]:
                out.append(f"  - {it['name']}  [{it['id']}]")
            out.append("")
        self.txt_deploy_list.setPlainText("\n".join(out))

    def open_model_viewer_dialog(self) -> None:
        dlg = ModelViewerDialog(self.manager, self)
        dlg._refresh_cb = self.refresh_deploy_view
        dlg.exec()
        self.refresh_deploy_view()

    def on_audio_cache_hint(self) -> None:
        QMessageBox.information(self, "散装语音爆音修复", self.manager.audio_cache_hint())

    def on_restore_all(self) -> None:
        if self.active_mutation_key() is not None:
            self.statusBar().showMessage("其他仓库/部署操作正在进行中，请稍候", 2500)
            return
        ret = QMessageBox.question(
            self, "确认还原",
            "将停用所有由本管理器启用的模组，并还原 media / sound 的原版备份文件。继续吗？",
        )
        if ret != QMessageBox.StandardButton.Yes:
            return

        def work() -> None:
            self.manager.restore_all()

        def done(_result: object) -> None:
            self.refresh_all(async_conflicts=True)
            self.statusBar().showMessage("已全部停用并还原原版", 5000)

        def failed(msg: str) -> None:
            QMessageBox.critical(self, "还原失败", msg)
            self.refresh_all(async_conflicts=True)

        def finished() -> None:
            if hasattr(self, "btn_restore"):
                self.btn_restore.setEnabled(True)
            if hasattr(self, "btn_restore2"):
                self.btn_restore2.setEnabled(True)

        self.btn_restore.setEnabled(False)
        self.btn_restore2.setEnabled(False)
        if not self.start_task(
            "restore_all", "正在停用并还原原版...", work,
            on_success=done, on_error=failed, on_finished=finished,
            with_progress=False,
        ):
            self.btn_restore.setEnabled(True)
            self.btn_restore2.setEnabled(True)
