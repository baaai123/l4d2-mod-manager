"""In-app studio page mixin: VTF, audio, VMT and Bink tools."""
from __future__ import annotations

import io
import os
import re
import time
from pathlib import Path
from typing import Any, Optional

from PySide6.QtCore import QFileSystemWatcher, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QScrollArea,
    QSizePolicy,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ... import preview, studio
from ...models import ModItem
from ...vanilla import VanillaIndex
from ...vpk import normalize_path
from .. import icons
from ..dialogs.preview import PathPickerDialog
from ..formatting import fmt_size
from ..theme import Colors, mono_font
from ..widgets.common import Card, make_button


class StudioPageMixin:
    # ------------------------------------------------------------------- build
    def _build_studio_tab(self, tab: Optional[QWidget] = None) -> None:
        if tab is None:
            tab = QWidget()
            self.tabs.addTab(tab, icons.icon("wand", Colors.MUTED), "制作工坊")
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)
        self.studio_tabs = QTabWidget()
        self.studio_tabs.setDocumentMode(True)
        lay.addWidget(self.studio_tabs)
        self._build_studio_vtf_tab()
        self._build_studio_audio_tab()
        self._build_studio_vmt_tab()
        self._build_studio_video_tab()

    def _build_studio_vtf_tab(self) -> None:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(2, 10, 2, 10)
        v.setSpacing(10)
        self.studio_tabs.addTab(scroll, icons.icon("image", Colors.MUTED), "平面贴图 (VTF)")
        scroll.setWidget(w)

        target_card = Card()
        top_lay = QVBoxLayout(target_card)
        top_lay.setContentsMargins(12, 10, 12, 10)
        top_lay.setSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(8)
        lbl_target = QLabel("目标 VTF 路径")
        lbl_target.setObjectName("muted")
        row.addWidget(lbl_target)
        self.cmb_studio_preset = QComboBox()
        self.cmb_studio_preset.addItem("预设模板...", "")
        self.cmb_studio_preset.setMinimumWidth(160)
        self.cmb_studio_preset.currentIndexChanged.connect(self.on_studio_preset_changed)
        row.addWidget(self.cmb_studio_preset)
        self.edt_studio_target = QLineEdit()
        self.edt_studio_target.setPlaceholderText("materials/vgui/.../xxx.vtf")
        self.edt_studio_target.textChanged.connect(lambda *_: self.studio_update_preview())
        row.addWidget(self.edt_studio_target, 1)
        b1 = make_button("原版索引", icon_name="database")
        b1.setToolTip("从原版索引选择 VTF 靶点")
        b1.clicked.connect(self.on_studio_pick_vanilla_vtf)
        b2 = make_button("仓库二改", icon_name="package")
        b2.setToolTip("从仓库模组 VPK 里选 .vtf 二改")
        b2.clicked.connect(self.on_studio_pick_repo_vtf)
        row.addWidget(b1)
        row.addWidget(b2)
        top_lay.addLayout(row)
        v.addWidget(target_card)

        orig_row = QHBoxLayout()
        orig_row.setSpacing(12)
        self.lbl_studio_orig = QLabel("原图模板")
        self.lbl_studio_orig.setObjectName("videoScreen")
        self.lbl_studio_orig.setFixedSize(140, 140)
        self.lbl_studio_orig.setAlignment(Qt.AlignmentFlag.AlignCenter)
        orig_row.addWidget(self.lbl_studio_orig)
        ocol = QVBoxLayout()
        ocol.setSpacing(6)
        self.lbl_studio_orig_info = QLabel("选择右侧的原版 VTF 或仓库模组 VTF 作为靶点，会自动解码原图预览。")
        self.lbl_studio_orig_info.setWordWrap(True)
        self.lbl_studio_orig_info.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_studio_orig_info.setObjectName("muted")
        ocol.addWidget(self.lbl_studio_orig_info)
        r2 = QHBoxLayout()
        r2.setSpacing(8)
        btn_export = make_button("导出原图 PNG 模板并打开", icon_name="image")
        btn_export.clicked.connect(self.on_studio_export_template)
        btn_import = make_button("导入图片 (PNG/JPG/WebP)", icon_name="import")
        btn_import.clicked.connect(self.on_studio_import_image)
        r2.addWidget(btn_export)
        r2.addWidget(btn_import)
        r2.addStretch(1)
        ocol.addLayout(r2)
        self.lbl_studio_template_state = QLabel("")
        self.lbl_studio_template_state.setWordWrap(True)
        self.lbl_studio_template_state.setObjectName("statusOk")
        ocol.addWidget(self.lbl_studio_template_state)
        ocol.addStretch(1)
        orig_row.addLayout(ocol, 1)
        v.addLayout(orig_row)

        opts_card = Card()
        opts = QGridLayout(opts_card)
        opts.setContentsMargins(12, 10, 12, 10)
        opts.setHorizontalSpacing(10)
        opts.setVerticalSpacing(8)
        opts.addWidget(QLabel("适配方式"), 0, 0)
        self.cmb_studio_fit = QComboBox()
        for m in studio.FIT_MODES:
            self.cmb_studio_fit.addItem(m)
        self.cmb_studio_fit.currentIndexChanged.connect(lambda *_: self.studio_update_preview())
        opts.addWidget(self.cmb_studio_fit, 0, 1)
        opts.addWidget(QLabel("输出尺寸"), 0, 2)
        self.cmb_studio_res = QComboBox()
        for r in ["自动 (按2的幂)", "256x256", "512x512", "1024x1024", "2048x2048", "1024x512", "2048x1024"]:
            self.cmb_studio_res.addItem(r)
        self.cmb_studio_res.currentIndexChanged.connect(lambda *_: self.studio_update_preview())
        opts.addWidget(self.cmb_studio_res, 0, 3)
        self.chk_studio_border = QCheckBox("手电筒四周黑边 8px")
        self.chk_studio_border.toggled.connect(lambda *_: self.studio_update_preview())
        opts.addWidget(self.chk_studio_border, 0, 4)

        opts.addWidget(QLabel("VTF 版本"), 1, 0)
        self.cmb_studio_ver = QComboBox()
        self.cmb_studio_ver.addItems(["7.4", "7.2"])
        opts.addWidget(self.cmb_studio_ver, 1, 1)
        opts.addWidget(QLabel("压缩格式"), 1, 2)
        self.cmb_studio_fmt = QComboBox()
        self.cmb_studio_fmt.addItem("自动 (UI->BGRA / 透明->DXT5 / 不透明->DXT1)", "auto")
        for f in ("DXT1", "DXT5", "BGRA8888"):
            self.cmb_studio_fmt.addItem(f, f)
        self.cmb_studio_fmt.currentIndexChanged.connect(lambda *_: self.studio_update_preview())
        opts.addWidget(self.cmb_studio_fmt, 1, 3)
        self.chk_studio_nomip = QCheckBox("NO_MIP")
        self.chk_studio_nomip.setChecked(True)
        self.chk_studio_clamp_s = QCheckBox("CLAMP_S")
        self.chk_studio_clamp_s.setChecked(True)
        self.chk_studio_clamp_t = QCheckBox("CLAMP_T")
        self.chk_studio_clamp_t.setChecked(True)
        opts.addWidget(self.chk_studio_nomip, 1, 4)
        flags_row = QHBoxLayout()
        flags_row.setSpacing(8)
        flags_row.addWidget(self.chk_studio_clamp_s)
        flags_row.addWidget(self.chk_studio_clamp_t)
        flags_row.addStretch(1)
        opts.addLayout(flags_row, 2, 4)
        v.addWidget(opts_card)

        self.lbl_studio_preview = QLabel("导入图片或选择靶点后显示处理预览")
        self.lbl_studio_preview.setObjectName("videoScreen")
        self.lbl_studio_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_studio_preview.setMinimumHeight(240)
        v.addWidget(self.lbl_studio_preview)
        self.lbl_studio_img_info = QLabel("")
        self.lbl_studio_img_info.setWordWrap(True)
        self.lbl_studio_img_info.setObjectName("muted")
        v.addWidget(self.lbl_studio_img_info)

        meta_card = Card()
        meta = QGridLayout(meta_card)
        meta.setContentsMargins(12, 10, 12, 10)
        meta.setHorizontalSpacing(10)
        meta.setVerticalSpacing(8)
        meta.addWidget(QLabel("Mod 名称"), 0, 0)
        self.edt_studio_title = QLineEdit()
        self.edt_studio_title.setPlaceholderText("留空则自动命名")
        meta.addWidget(self.edt_studio_title, 0, 1)
        meta.addWidget(QLabel("作者"), 0, 2)
        self.edt_studio_author = QLineEdit()
        meta.addWidget(self.edt_studio_author, 0, 3)
        meta.addWidget(QLabel("分类"), 1, 0)
        self.edt_studio_cat = QLineEdit("制作/贴图")
        meta.addWidget(self.edt_studio_cat, 1, 1)
        meta.addWidget(QLabel("描述"), 1, 2)
        self.edt_studio_desc = QLineEdit()
        meta.addWidget(self.edt_studio_desc, 1, 3)
        v.addWidget(meta_card)

        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        self.btn_studio_pack = make_button(
            "编码 VTF 并生成/启用 Mod", icon_name="wand", variant="primary"
        )
        self.btn_studio_pack.clicked.connect(self.on_studio_pack_vtf)
        self.lbl_studio_status = QLabel("")
        self.lbl_studio_status.setWordWrap(True)
        self.lbl_studio_status.setObjectName("muted")
        self.lbl_studio_status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        bottom.addWidget(self.btn_studio_pack)
        bottom.addWidget(self.lbl_studio_status, 1)
        v.addLayout(bottom)
        v.addStretch(1)

        self._studio_watcher = QFileSystemWatcher(self)
        self._studio_watcher.fileChanged.connect(self.on_studio_watch_changed)
        self._studio_reload_timer = QTimer(self)
        self._studio_reload_timer.setSingleShot(True)
        self._studio_reload_timer.setInterval(350)
        self._studio_reload_timer.timeout.connect(self._studio_reload_template)

    def _build_studio_audio_tab(self) -> None:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(2, 10, 2, 10)
        v.setSpacing(10)
        self.studio_tabs.addTab(w, icons.icon("music", Colors.MUTED), "语音/音效 (WAV)")

        src_card = Card()
        src_lay = QVBoxLayout(src_card)
        src_lay.setContentsMargins(12, 10, 12, 10)
        src_lay.setSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(QLabel("源音频 (mp3/flac/ogg/wav)"))
        self.edt_audio_src = QLineEdit()
        self.edt_audio_src.setPlaceholderText("选择要转换的音频文件...")
        row.addWidget(self.edt_audio_src, 1)
        b = make_button("选择音频", icon_name="music")
        b.clicked.connect(self.on_audio_pick_source)
        row.addWidget(b)
        src_lay.addLayout(row)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(QLabel("目标 WAV 虚拟路径"))
        self.edt_audio_target = QLineEdit()
        self.edt_audio_target.setPlaceholderText("sound/player/survivor/voice/coach/xxx.wav")
        row.addWidget(self.edt_audio_target, 1)
        b1 = make_button("原版索引", icon_name="database")
        b1.clicked.connect(self.on_audio_pick_vanilla_target)
        b2 = make_button("仓库模组", icon_name="package")
        b2.clicked.connect(self.on_audio_pick_repo_target)
        row.addWidget(b1)
        row.addWidget(b2)
        src_lay.addLayout(row)
        self.lbl_audio_ref = QLabel("未选择原版参考音频")
        self.lbl_audio_ref.setWordWrap(True)
        self.lbl_audio_ref.setObjectName("muted")
        src_lay.addWidget(self.lbl_audio_ref)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(QLabel("声道对齐"))
        self.cmb_audio_channels = QComboBox()
        self.cmb_audio_channels.addItem("跟随原版（无参考则单声道）", None)
        self.cmb_audio_channels.addItem("1 声道 (mono)", 1)
        self.cmb_audio_channels.addItem("2 声道 (stereo)", 2)
        row.addWidget(self.cmb_audio_channels)
        row.addWidget(QLabel("采样率: 44100 Hz · PCM 16-bit（L4D2 标准）"))
        row.addStretch(1)
        src_lay.addLayout(row)
        v.addWidget(src_card)

        meta_card = Card()
        meta = QGridLayout(meta_card)
        meta.setContentsMargins(12, 10, 12, 10)
        meta.setHorizontalSpacing(10)
        meta.setVerticalSpacing(8)
        meta.addWidget(QLabel("Mod 名称"), 0, 0)
        self.edt_audio_title = QLineEdit()
        meta.addWidget(self.edt_audio_title, 0, 1)
        meta.addWidget(QLabel("作者"), 0, 2)
        self.edt_audio_author = QLineEdit()
        meta.addWidget(self.edt_audio_author, 0, 3)
        meta.addWidget(QLabel("分类"), 1, 0)
        self.edt_audio_cat = QLineEdit("制作/语音")
        meta.addWidget(self.edt_audio_cat, 1, 1)
        meta.addWidget(QLabel("描述"), 1, 2)
        self.edt_audio_desc = QLineEdit()
        meta.addWidget(self.edt_audio_desc, 1, 3)
        v.addWidget(meta_card)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.btn_audio_pack = make_button(
            "转换并打包/启用 Mod", icon_name="wand", variant="primary"
        )
        self.btn_audio_pack.clicked.connect(self.on_audio_pack)
        self.lbl_audio_status = QLabel("")
        self.lbl_audio_status.setObjectName("muted")
        self.lbl_audio_status.setWordWrap(True)
        self.lbl_audio_status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addWidget(self.btn_audio_pack)
        row.addWidget(self.lbl_audio_status, 1)
        v.addLayout(row)
        self.lbl_audio_warning = QLabel("")
        self.lbl_audio_warning.setWordWrap(True)
        self.lbl_audio_warning.setObjectName("statusWarn")
        v.addWidget(self.lbl_audio_warning)
        v.addStretch(1)
        self._audio_ref_bytes: Optional[bytes] = None

    def _build_studio_vmt_tab(self) -> None:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(2, 10, 2, 10)
        v.setSpacing(10)
        self.studio_tabs.addTab(w, icons.icon("code", Colors.MUTED), "材质属性 (VMT)")

        top_card = Card()
        top_lay = QVBoxLayout(top_card)
        top_lay.setContentsMargins(12, 10, 12, 10)
        top_lay.setSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(QLabel("目标 VMT 路径"))
        self.edt_vmt_target = QLineEdit()
        self.edt_vmt_target.setPlaceholderText("materials/.../xxx.vmt")
        row.addWidget(self.edt_vmt_target, 1)
        b1 = make_button("原版索引", icon_name="database")
        b1.clicked.connect(self.on_vmt_pick_vanilla)
        b2 = make_button("仓库模组", icon_name="package")
        b2.clicked.connect(self.on_vmt_pick_repo)
        row.addWidget(b1)
        row.addWidget(b2)
        top_lay.addLayout(row)
        opts = QHBoxLayout()
        opts.setSpacing(8)
        self.chk_vmt_selfillum = QCheckBox("加自发光 ($selfillum 1)")
        self.chk_vmt_noenv = QCheckBox("去反光 (移除 $envmap)")
        self.chk_vmt_nophong = QCheckBox("关闭高光 ($phong 0)")
        self.edt_vmt_color2 = QLineEdit()
        self.edt_vmt_color2.setPlaceholderText("$color2 染色，如: 1 0.8 0.8（留空不改）")
        opts.addWidget(self.chk_vmt_selfillum)
        opts.addWidget(self.chk_vmt_noenv)
        opts.addWidget(self.chk_vmt_nophong)
        opts.addWidget(self.edt_vmt_color2, 1)
        top_lay.addLayout(opts)
        v.addWidget(top_card)

        self.txt_vmt = QPlainTextEdit()
        self.txt_vmt.setPlaceholderText("选择原版/仓库 .vmt 后自动载入，也可以直接粘贴或手写 VMT 文本。")
        self.txt_vmt.setFont(mono_font(9))
        v.addWidget(self.txt_vmt, 1)

        meta_card = Card()
        meta = QHBoxLayout(meta_card)
        meta.setContentsMargins(12, 10, 12, 10)
        meta.setSpacing(8)
        meta.addWidget(QLabel("Mod 名称"))
        self.edt_vmt_title = QLineEdit()
        meta.addWidget(self.edt_vmt_title, 1)
        meta.addWidget(QLabel("作者"))
        self.edt_vmt_author = QLineEdit()
        meta.addWidget(self.edt_vmt_author, 1)
        meta.addWidget(QLabel("分类"))
        self.edt_vmt_cat = QLineEdit("制作/材质")
        meta.addWidget(self.edt_vmt_cat, 1)
        v.addWidget(meta_card)

        row = QHBoxLayout()
        row.setSpacing(8)
        btn_pack = make_button("应用微调并打包/启用 Mod", icon_name="wand", variant="primary")
        btn_pack.clicked.connect(self.on_vmt_pack)
        self.btn_vmt_pack = btn_pack
        self.lbl_vmt_status = QLabel("")
        self.lbl_vmt_status.setObjectName("muted")
        self.lbl_vmt_status.setWordWrap(True)
        self.lbl_vmt_status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addWidget(btn_pack)
        row.addWidget(self.lbl_vmt_status, 1)
        v.addLayout(row)

    def _build_studio_video_tab(self) -> None:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(2, 10, 2, 10)
        v.setSpacing(10)
        self.studio_tabs.addTab(w, icons.icon("video", Colors.MUTED), "主页视频 (Bink)")
        card = Card()
        clay = QVBoxLayout(card)
        clay.setContentsMargins(14, 12, 14, 12)
        title_lbl = QLabel("Bink Video (.bik) 编码说明")
        title_lbl.setObjectName("sectionTitle")
        clay.addWidget(title_lbl)
        lbl = QLabel(
            "Bink 是 RAD Game Tools 的商业专有编码，FFmpeg（含内置 imageio-ffmpeg）只能解码 .bik，"
            "不能编码成 .bik。\n"
            "如果要制作 media/ 主页视频替换，请安装免费的 RAD Video Tools（含 binkc.exe），"
            "把 MP4/PNG 序列等转换成 L4D2 可用的 .bik，再导入管理器的 media 仓库即可。\n"
            "本管理器已内置 Bink 缩略图与播放预览（FFmpeg），导入 .bik 后可直接在“模组库”中预览。"
        )
        lbl.setWordWrap(True)
        lbl.setObjectName("muted")
        clay.addWidget(lbl)
        btn = make_button("打开 RAD Video Tools 官网（外部浏览器）", icon_name="external")
        btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://www.radgametools.com/bink.htm")))
        row = QHBoxLayout()
        row.addWidget(btn)
        row.addStretch(1)
        clay.addLayout(row)
        v.addWidget(card)
        v.addStretch(1)

    # -------------------------------------------------------------- presets
    def _init_studio_presets(self) -> None:
        try:
            self._catalog = self.load_catalog_helper()
        except Exception:
            self._catalog = {"templates": [], "items": [], "groups": []}
        if hasattr(self, "cmb_studio_preset"):
            for t in self._catalog.get("templates", []):
                self.cmb_studio_preset.addItem(t.get("name", t.get("id", "")), t.get("path", ""))
        if hasattr(self, "edt_studio_target"):
            self.studio_update_preview()

    def load_catalog_helper(self) -> dict:
        from ...coverage import load_catalog
        return load_catalog()

    def on_studio_preset_changed(self, idx: int) -> None:
        if idx <= 0:
            return
        path = self.cmb_studio_preset.itemData(idx)
        if path:
            self.studio_load_target(path, source="vanilla")
        self.cmb_studio_preset.setCurrentIndex(0)

    # --------------------------------------------------------- target loading
    def studio_load_target(self, path: str, source: str = "vanilla", mod_id: Optional[str] = None) -> None:
        path = normalize_path(path)
        self._studio_target_path = path
        self.edt_studio_target.blockSignals(True)
        self.edt_studio_target.setText(path)
        self.edt_studio_target.blockSignals(False)
        self._studio_source_img = None
        self._studio_original_img = None
        self._studio_original_vtf = None
        self.lbl_studio_orig_info.setText("正在加载靶点...")
        self.lbl_studio_orig.setPixmap(QPixmap())
        self.lbl_studio_orig.setText("加载中")
        self._studio_load_token += 1
        token = self._studio_load_token
        if self.is_task_active("studio_load"):
            self._pending_studio_load = (path, source, mod_id, token)
            return
        self._pending_studio_load = None
        self._start_studio_load_worker(path, source, mod_id, token)

    def _start_studio_load_worker(self, path: str, source: str, mod_id: Optional[str], token: int) -> None:
        def work() -> dict[str, Any]:
            orig: Optional[bytes] = None
            vi: Optional[VanillaIndex] = None
            load_error = ""
            try:
                if source == "vanilla":
                    vi = self._vanilla_index
                    if vi is None:
                        g = self.manager.require_game_root()
                        cache = self.manager.data_dir / "vanilla_index.json"
                        vi = VanillaIndex.load_or_build(g, cache)
                    if vi.has(path):
                        orig = vi.read(path)
                elif source == "repo":
                    it = self.manager.items.get(mod_id or "")
                    if it is not None:
                        orig = self.manager.read_mod_file(it, path)
            except Exception as exc:
                load_error = str(exc)
            info_text = ""
            img = None
            if orig:
                try:
                    from srctools import vtf as _vtf
                    tex = _vtf.VTF.read(io.BytesIO(orig))
                    ver = f"{tex.version[0]}.{tex.version[1]}"
                    flag_names = [f.name for f in _vtf.VTFFlags if f in tex.flags]
                    info_text = (
                        f"原图: {tex.width}x{tex.height} · VTF {ver} · {tex.format.name}"
                        f" · 标志: {', '.join(flag_names) or '无'} · {fmt_size(len(orig))}"
                    )
                    img = studio.decode_vtf(orig)
                except Exception as exc:
                    info_text = f"原文件存在但解码失败: {exc}"
                    img = None
            return {
                "path": path,
                "source": source,
                "orig": orig,
                "vi": vi,
                "img": img,
                "info_text": info_text,
                "load_error": load_error,
            }

        def done(result: dict[str, Any]) -> None:
            if token != self._studio_load_token:
                return
            if result.get("vi") is not None:
                self._vanilla_index = result["vi"]
            if result.get("load_error"):
                self.lbl_studio_status.setText(f"加载靶点失败: {result['load_error']}")
            orig = result.get("orig")
            img = result.get("img")
            if orig:
                self._studio_original_vtf = orig
                if img is not None:
                    self._studio_source_img = img.copy()
                    self._studio_original_img = img.copy()
                    self._show_studio_orig(img)
                    self.lbl_studio_orig_info.setText(result.get("info_text") or "")
                else:
                    self._studio_source_img = None
                    self._studio_original_img = None
                    self.lbl_studio_orig.setText("无法解码")
                    self.lbl_studio_orig_info.setText(result.get("info_text") or "原文件存在但解码失败")
            else:
                self._studio_original_vtf = None
                self._studio_original_img = None
                self._studio_source_img = None
                self.lbl_studio_orig_info.setText(
                    "原版/来源模组中没有该路径的 VTF（将作为全新贴图制作）。请导入图片或导出模板。"
                )
                self.lbl_studio_orig.setText("无原图")
            stem = Path(path).stem
            if not self.edt_studio_title.text().strip() or self.edt_studio_title.text().startswith("贴图替换 - "):
                self.edt_studio_title.setText(f"贴图替换 - {stem}")
            if "flashlight" in path.lower():
                self.chk_studio_border.setChecked(True)
            self.studio_update_preview()

        def failed(msg: str) -> None:
            if token != self._studio_load_token:
                return
            self.lbl_studio_status.setText(f"加载靶点失败: {msg}")
            self.lbl_studio_orig_info.setText("加载靶点失败")
            self.lbl_studio_orig.setText("无原图")

        def finished() -> None:
            pending = getattr(self, "_pending_studio_load", None)
            self._pending_studio_load = None
            if pending is not None:
                p_path, p_source, p_mod_id, p_token = pending
                if p_token == self._studio_load_token:
                    self._start_studio_load_worker(p_path, p_source, p_mod_id, p_token)

        if not self.start_task(
            "studio_load", "正在加载贴图靶点...", work,
            on_success=done, on_error=failed, on_finished=finished,
            with_progress=False,
        ):
            self._pending_studio_load = (path, source, mod_id, token)

    def _show_studio_orig(self, img) -> None:
        png = preview.pil_to_png_bytes(img)
        pm = QPixmap()
        if pm.loadFromData(png):
            self.lbl_studio_orig.setPixmap(
                pm.scaled(
                    self.lbl_studio_orig.size(),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )

    # ------------------------------------------------------------- pickers
    def _vanilla_for_picker(self) -> VanillaIndex:
        vi = self._vanilla_index
        if vi is None:
            g = self.manager.require_game_root()
            cache = self.manager.data_dir / "vanilla_index.json"
            vi = VanillaIndex.load_or_build(g, cache)
        return vi

    def on_studio_pick_vanilla_vtf(self) -> None:
        if self.is_task_active("pick_vanilla"):
            return

        def work() -> tuple[VanillaIndex, list[tuple[str, str]]]:
            vi = self._vanilla_for_picker()
            return vi, [(k, k) for k in sorted(vi.keys()) if k.endswith(".vtf")]

        def done(result: tuple[VanillaIndex, list[tuple[str, str]]]) -> None:
            vi, entries = result
            self._vanilla_index = vi
            dlg = PathPickerDialog("选择原版 .vtf 靶点", entries, self)
            if dlg.exec() == QDialog.DialogCode.Accepted:
                p = dlg.selected_payload()
                if p:
                    self.studio_load_target(p, source="vanilla")

        def failed(msg: str) -> None:
            QMessageBox.warning(self, "原版索引不可用", msg)

        self.start_task(
            "pick_vanilla", "正在读取原版索引...", work,
            on_success=done, on_error=failed, with_progress=False,
        )

    def on_studio_pick_repo_vtf(self) -> None:
        if self.is_task_active("pick_repo"):
            return

        def work() -> list[tuple[str, tuple[str, str]]]:
            entries: list[tuple[str, tuple[str, str]]] = []
            for it in self.manager.items.values():
                if it.category != "addons":
                    continue
                try:
                    vpk = self.manager.get_vpk(it)
                except Exception:
                    continue
                for e in vpk.entries:
                    if e.path.lower().endswith(".vtf"):
                        entries.append((f"{it.title}  ::  {e.path}", (it.id, e.path)))
            return entries

        def done(entries: list[tuple[str, tuple[str, str]]]) -> None:
            if not entries:
                QMessageBox.information(self, "仓库模组 VTF", "仓库的 VPK 里没有找到 .vtf 文件。")
                return
            dlg = PathPickerDialog("选择仓库模组里的 .vtf（二改补丁）", entries, self)
            if dlg.exec() == QDialog.DialogCode.Accepted:
                payload = dlg.selected_payload()
                if payload:
                    mod_id, path = payload
                    it = self.manager.items.get(mod_id)
                    self.studio_load_target(path, source="repo", mod_id=mod_id)
                    if it:
                        self.edt_studio_desc.setText(f"二改自 {it.title} 的 {path}（高优先级补丁 VPK）")

        def failed(msg: str) -> None:
            QMessageBox.warning(self, "扫描仓库失败", msg)

        self.start_task(
            "pick_repo", "正在扫描仓库 VPK...", work,
            on_success=done, on_error=failed, with_progress=False,
        )

    def on_studio_export_template(self) -> None:
        img = self._studio_original_img or self._studio_source_img
        if img is None:
            QMessageBox.information(self, "导出模板", "请先选择原版/仓库靶点或导入图片。")
            return
        target = self.edt_studio_target.text().strip() or "texture"
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", Path(target).stem) or "texture"
        out_dir = self.manager.data_dir / "studio"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"template_{safe}.png"
        img.save(str(out_path), format="PNG")
        if self._studio_template_png:
            try:
                self._studio_watcher.removePath(self._studio_template_png)
            except Exception:
                pass
        self._studio_template_png = str(out_path)
        if str(out_path) not in self._studio_watcher.files():
            self._studio_watcher.addPath(str(out_path))
        self.lbl_studio_template_state.setText(
            f"已导出模板 PNG：{out_path}\n用 PS/画图/GIMP 编辑并按 Ctrl+S 保存，管理器会自动热重载预览。"
        )
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(out_path)))

    def on_studio_watch_changed(self, path: str) -> None:
        if path != self._studio_template_png:
            return
        if os.path.exists(path):
            try:
                if path not in self._studio_watcher.files():
                    self._studio_watcher.addPath(path)
            except Exception:
                pass
        self._studio_reload_timer.start()

    def _studio_reload_template(self) -> None:
        p = self._studio_template_png
        if not p or not os.path.isfile(p):
            return
        self._load_image_file_async(p, "检测到模板 PNG 更新，已热重载")

    def _load_image_file_async(self, path: str, ok_prefix: str) -> None:
        def work():
            from PIL import Image
            with Image.open(path) as im:
                im.load()
                return im.convert("RGBA").copy()

        def done(img) -> None:
            self._studio_source_img = img
            self.studio_update_preview()
            self.lbl_studio_status.setText(f"{ok_prefix}：{os.path.basename(path)}")

        def failed(msg: str) -> None:
            self.lbl_studio_status.setText(f"图片加载失败（可能正在保存）: {msg}")

        self.start_task(
            "studio_img_load", "正在读取图片...", work,
            on_success=done, on_error=failed, with_progress=False,
        )

    def on_studio_import_image(self) -> None:
        f, _ = QFileDialog.getOpenFileName(
            self, "选择图片", "",
            "图片 (*.png *.jpg *.jpeg *.webp *.bmp *.tga);;所有文件 (*)",
        )
        if not f:
            return
        self._load_image_file_async(f, "已导入图片")

    def _studio_resolution(self) -> tuple[Optional[int], Optional[int]]:
        txt = self.cmb_studio_res.currentText()
        if txt.startswith("自动"):
            return None, None
        if "x" in txt:
            a, b = txt.split("x", 1)
            return int(a), int(b)
        n = int(txt)
        return n, n

    # -------------------------------------------------------------- preview
    def studio_update_preview(self) -> None:
        if not hasattr(self, "lbl_studio_preview"):
            return
        img = self._studio_source_img
        if img is None:
            self.lbl_studio_preview.setPixmap(QPixmap())
            self.lbl_studio_preview.setText("导入图片或选择靶点后显示处理预览")
            self.lbl_studio_img_info.setText("")
            return
        try:
            tw, th = self._studio_resolution()
        except Exception as exc:
            self.lbl_studio_preview.setText(f"预览失败: {exc}")
            return
        fit = self.cmb_studio_fit.currentText()
        border = self.chk_studio_border.isChecked()
        target_text = self.edt_studio_target.text()
        fmt = self.cmb_studio_fmt.currentData() or "auto"
        img_copy = img.copy()
        self._studio_preview_token += 1
        token = self._studio_preview_token
        if self.is_task_active("studio_preview"):
            self._pending_studio_preview = True
            return
        self._pending_studio_preview = False

        def work() -> tuple[bytes, int, int, str]:
            proc = studio.process_image(img_copy, tw, th, fit)
            if border:
                proc = studio.add_black_border(proc, 8)
            fmt_preview = studio.auto_format(target_text, proc, fmt)
            png = preview.pil_to_png_bytes(proc)
            info_text = (
                f"输出分辨率: {proc.width}x{proc.height} · 适配: {fit} · 自动格式: {fmt_preview}"
                + (" · 已加黑边 8px" if border else "")
                + "（海报/头像/UI 建议 NO_MIP + CLAMP；手电筒建议黑边）"
            )
            w, h = proc.size
            try:
                proc.close()
            except Exception:
                pass
            return png, w, h, info_text

        def done(result: tuple[bytes, int, int, str]) -> None:
            if token != self._studio_preview_token:
                return
            png, _w, _h, info_text = result
            pm = QPixmap()
            if pm.loadFromData(png):
                target_w = max(260, self.lbl_studio_preview.width() - 20)
                if pm.width() > target_w:
                    pm = pm.scaledToWidth(target_w, Qt.TransformationMode.SmoothTransformation)
                self.lbl_studio_preview.setPixmap(pm)
            self.lbl_studio_img_info.setText(info_text)

        def failed(msg: str) -> None:
            if token == self._studio_preview_token:
                self.lbl_studio_preview.setText(f"预览失败: {msg}")

        def finished() -> None:
            if self._pending_studio_preview:
                self._pending_studio_preview = False
                self.studio_update_preview()

        if not self.start_task(
            "studio_preview", "", work,
            on_success=done, on_error=failed, on_finished=finished,
            with_progress=False,
        ):
            self._pending_studio_preview = True

    # -------------------------------------------------------------- packaging
    def _finish_created_mod(
        self,
        item: ModItem,
        category: str,
        title: str,
        *,
        select: bool = True,
    ) -> None:
        self.manager.refresh()
        self.manager.set_item_category(item.id, category)
        self.manager.enable(item.id)
        self.refresh_all(select_id=item.id if select else None, async_conflicts=True)
        self._mark_coverage_dirty()

    def on_studio_pack_vtf(self) -> None:
        target = normalize_path(self.edt_studio_target.text().strip())
        if not target.lower().endswith(".vtf"):
            QMessageBox.warning(self, "目标路径", "目标路径必须以 .vtf 结尾。")
            return
        img = self._studio_source_img
        if img is None:
            QMessageBox.warning(self, "缺少图片", "请先导入图片，或选择原版/仓库 VTF 作为模板。")
            return
        if self.active_mutation_key() is not None:
            self.statusBar().showMessage("正在执行其他仓库/部署操作，请稍候", 2500)
            return
        try:
            tw, th = self._studio_resolution()
        except Exception as exc:
            QMessageBox.warning(self, "尺寸无效", str(exc))
            return
        version = self.cmb_studio_ver.currentText()
        fmt = self.cmb_studio_fmt.currentData() or "auto"
        no_mip = self.chk_studio_nomip.isChecked()
        clamp_s = self.chk_studio_clamp_s.isChecked()
        clamp_t = self.chk_studio_clamp_t.isChecked()
        fit_mode = self.cmb_studio_fit.currentText()
        border = 8 if self.chk_studio_border.isChecked() else 0
        title = self.edt_studio_title.text().strip() or f"贴图替换 - {Path(target).stem}"
        author = self.edt_studio_author.text().strip()
        desc = self.edt_studio_desc.text().strip()
        category = self.edt_studio_cat.text().strip() or "制作/贴图"
        img_copy = img.copy()
        self.btn_studio_pack.setEnabled(False)

        def work() -> dict[str, Any]:
            vtf_bytes, info = studio.encode_vtf(
                img_copy, version=version, fmt=fmt, target_path=target,
                no_mip=no_mip, clamp_s=clamp_s, clamp_t=clamp_t,
                fit_mode=fit_mode, target_w=tw, target_h=th, black_border=border,
            )
            out_dir = self.manager.data_dir / "studio"
            out_dir.mkdir(parents=True, exist_ok=True)
            base = re.sub(r"[^A-Za-z0-9_.-]+", "_", Path(target).stem)[:30] or "texture"
            out = out_dir / f"texture_{base}_{int(time.time() * 1000)}.vpk"
            studio.make_texture_addon(
                out, title=title, author=author, description=desc,
                category=category, target_path=target, vtf_bytes=vtf_bytes, cover_img=img_copy,
            )
            imported = self.manager.repo.import_addons([out])
            return {
                "out": str(out),
                "info": info,
                "item": imported[-1],
                "title": title,
                "target": target,
                "category": category,
            }

        def done(result: dict[str, Any]) -> None:
            info = result["info"]
            self._finish_created_mod(result["item"], result["category"], result["title"])
            self.lbl_studio_status.setText(
                f"已生成并启用：{result['title']} -> {result['target']}"
                f"（{info['width']}x{info['height']} · VTF {info['version']} · "
                f"{info['format']} · {fmt_size(info['size'])}）"
            )
            QMessageBox.information(
                self, "生成完成",
                f"已生成 VPK 并导入/启用：\n{result['out']}\n\n"
                f"虚拟路径：{result['target']}\nVTF: {info['width']}x{info['height']} · "
                f"版本 {info['version']} · 格式 {info['format']} · "
                f"NO_MIP={info['no_mip']} · CLAMP={info['clamp_s']},{info['clamp_t']}\n"
                f"分类：{result['category']}",
            )

        def failed(msg: str) -> None:
            QMessageBox.warning(self, "生成失败", msg)

        def finished() -> None:
            self.btn_studio_pack.setEnabled(True)

        if not self.start_task(
            "studio_pack", "正在编码 VTF 并生成 Mod...", work,
            on_success=done, on_error=failed, on_finished=finished,
            with_progress=False,
        ):
            self.btn_studio_pack.setEnabled(True)

    # --------------------------------------------------------- audio studio
    def _pick_vanilla_wav(self) -> Optional[str]:
        vi = self._vanilla_for_picker()
        self._vanilla_index = vi
        entries = [(k, k) for k in sorted(vi.keys()) if k.endswith(".wav")]
        dlg = PathPickerDialog("选择原版 .wav 目标/参考", entries, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            return dlg.selected_payload()
        return None

    def on_audio_pick_source(self) -> None:
        f, _ = QFileDialog.getOpenFileName(
            self, "选择要替换的音频", "",
            "音频 (*.mp3 *.flac *.ogg *.wav *.m4a *.aac);;所有文件 (*)",
        )
        if f:
            self.edt_audio_src.setText(f)
            if not self.edt_audio_title.text().strip():
                self.edt_audio_title.setText(f"语音替换 - {Path(f).stem}")

    def on_audio_pick_vanilla_target(self) -> None:
        if self.is_task_active("pick_vanilla"):
            return

        def work() -> tuple[VanillaIndex, list[tuple[str, str]]]:
            vi = self._vanilla_for_picker()
            return vi, [(k, k) for k in sorted(vi.keys()) if k.endswith(".wav")]

        def done(result: tuple[VanillaIndex, list[tuple[str, str]]]) -> None:
            vi, entries = result
            self._vanilla_index = vi
            dlg = PathPickerDialog("选择原版 .wav 目标/参考", entries, self)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            p = dlg.selected_payload()
            if not p:
                return
            self.edt_audio_target.setText(p)
            self._load_audio_ref_bytes(vi.read(p), p, f"原版参考：{p}")

        def failed(msg: str) -> None:
            QMessageBox.warning(self, "原版索引不可用", msg)

        self.start_task(
            "pick_vanilla", "正在读取原版索引...", work,
            on_success=done, on_error=failed, with_progress=False,
        )

    def _load_audio_ref_bytes(self, ref: bytes, path: str, label_prefix: str) -> None:
        def work() -> dict[str, Any]:
            return studio.wav_info_bytes(ref) or {}

        def done(info: dict[str, Any]) -> None:
            self._audio_ref_bytes = ref
            if info:
                self.lbl_audio_ref.setText(
                    f"{label_prefix}\n时长 {info['duration']:.3f}s · {info['sample_rate']} Hz · "
                    f"{info['channels']} 声道 · {info['bits']} bit"
                )
            else:
                self.lbl_audio_ref.setText(f"{label_prefix}（非 WAV 或无法解析）")

        def failed(msg: str) -> None:
            self.lbl_audio_ref.setText(f"读取原版参考失败: {msg}")

        self.start_task(
            "audio_ref", "正在解析音频参考...", work,
            on_success=done, on_error=failed, with_progress=False,
        )

    def on_audio_pick_repo_target(self) -> None:
        if self.is_task_active("pick_repo"):
            return

        def work() -> list[tuple[str, tuple[str, str]]]:
            entries: list[tuple[str, tuple[str, str]]] = []
            for it in self.manager.items.values():
                if it.category != "addons":
                    continue
                try:
                    vpk = self.manager.get_vpk(it)
                except Exception:
                    continue
                for e in vpk.entries:
                    if e.path.lower().endswith(".wav"):
                        entries.append((f"{it.title}  ::  {e.path}", (it.id, e.path)))
            return entries

        def done(entries: list[tuple[str, tuple[str, str]]]) -> None:
            if not entries:
                QMessageBox.information(self, "仓库音频", "仓库的 VPK 里没有找到 .wav 文件。")
                return
            dlg = PathPickerDialog("选择原版/仓库 .wav 目标", entries, self)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            payload = dlg.selected_payload()
            if not payload:
                return
            mod_id, path = payload
            self.edt_audio_target.setText(path)
            it = self.manager.items.get(mod_id)
            if it is None:
                return

            def read_work() -> bytes:
                return self.manager.read_mod_file(it, path)

            def read_done(ref: bytes) -> None:
                self._load_audio_ref_bytes(ref, path, f"参考（{it.title}）：{path}")

            def read_failed(msg: str) -> None:
                self.lbl_audio_ref.setText(f"读取参考失败: {msg}")

            self.start_task(
                "audio_ref", "正在读取音频参考...", read_work,
                on_success=read_done, on_error=read_failed, with_progress=False,
            )

        def failed(msg: str) -> None:
            QMessageBox.warning(self, "扫描仓库失败", msg)

        self.start_task(
            "pick_repo", "正在扫描仓库 VPK...", work,
            on_success=done, on_error=failed, with_progress=False,
        )

    def on_audio_pack(self) -> None:
        src_path = self.edt_audio_src.text().strip()
        target = normalize_path(self.edt_audio_target.text().strip())
        if not src_path or not os.path.isfile(src_path):
            QMessageBox.warning(self, "音频制作", "请选择源音频文件。")
            return
        if not target.lower().endswith(".wav"):
            QMessageBox.warning(self, "音频制作", "目标路径必须以 .wav 结尾。")
            return
        if self.active_mutation_key() is not None:
            self.statusBar().showMessage("正在执行其他仓库/部署操作，请稍候", 2500)
            return
        ref = self._audio_ref_bytes
        chan_sel = self.cmb_audio_channels.currentData()
        title = self.edt_audio_title.text().strip() or f"语音替换 - {Path(target).stem}"
        author = self.edt_audio_author.text().strip()
        desc = self.edt_audio_desc.text().strip()
        category = self.edt_audio_cat.text().strip() or "制作/语音"
        self.btn_audio_pack.setEnabled(False)

        def work() -> dict[str, Any]:
            ref_bytes = ref
            if ref_bytes is None:
                try:
                    vi = self._vanilla_index
                    if vi is None:
                        vi = VanillaIndex.load_or_build(
                            self.manager.require_game_root(),
                            self.manager.data_dir / "vanilla_index.json",
                        )
                    if vi.has(target):
                        ref_bytes = vi.read(target)
                except Exception:
                    ref_bytes = None
            with open(src_path, "rb") as f:
                data = f.read()
            wav_bytes, res = studio.convert_audio_to_wav(
                data, os.path.basename(src_path), reference_wav=ref_bytes, channels=chan_sel,
            )
            info = res["info"]
            warning = res["warning"]
            out_dir = self.manager.data_dir / "studio"
            out_dir.mkdir(parents=True, exist_ok=True)
            base = re.sub(r"[^A-Za-z0-9_.-]+", "_", Path(target).stem)[:30] or "audio"
            out = out_dir / f"audio_{base}_{int(time.time() * 1000)}.vpk"
            studio.make_audio_addon(
                out, title=title, author=author, description=desc,
                category=category, target_path=target, wav_bytes=wav_bytes,
            )
            imported = self.manager.repo.import_addons([out])
            return {
                "out": str(out),
                "info": info,
                "warning": warning,
                "item": imported[-1],
                "title": title,
                "target": target,
                "category": category,
            }

        def done(result: dict[str, Any]) -> None:
            info = result["info"]
            warning = result["warning"]
            self.lbl_audio_warning.setText(
                ("注意：" + warning) if warning else ""
            )
            self._finish_created_mod(result["item"], result["category"], result["title"])
            self.lbl_audio_status.setText(
                f"已生成并启用：{result['title']} -> {result['target']}"
                f"（{info.get('sample_rate')} Hz · {info.get('channels')} 声道 · "
                f"{info.get('bits')} bit · {info.get('duration', 0):.2f}s）"
            )
            msg = (
                f"已转换并生成/启用 Mod：\n{result['out']}\n\n"
                f"目标：{result['target']}\n音频：{info.get('sample_rate')} Hz · "
                f"{info.get('channels')} 声道 · {info.get('bits')} bit · "
                f"时长 {info.get('duration', 0):.2f}s\n分类：{result['category']}"
            )
            if warning:
                msg += "\n\n注意：" + warning
            QMessageBox.information(self, "语音替换完成", msg)

        def failed(msg: str) -> None:
            QMessageBox.warning(self, "转换失败", msg)

        def finished() -> None:
            self.btn_audio_pack.setEnabled(True)

        if not self.start_task(
            "studio_pack", "正在转换音频并生成 Mod...", work,
            on_success=done, on_error=failed, on_finished=finished,
            with_progress=False,
        ):
            self.btn_audio_pack.setEnabled(True)

    # --------------------------------------------------------- VMT studio
    def on_vmt_pick_vanilla(self) -> None:
        if self.is_task_active("pick_vanilla"):
            return

        def work() -> tuple[VanillaIndex, list[tuple[str, str]]]:
            vi = self._vanilla_for_picker()
            return vi, [(k, k) for k in sorted(vi.keys()) if k.endswith(".vmt")]

        def done(result: tuple[VanillaIndex, list[tuple[str, str]]]) -> None:
            vi, entries = result
            self._vanilla_index = vi
            dlg = PathPickerDialog("选择原版 .vmt", entries, self)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            p = dlg.selected_payload()
            if not p:
                return
            self.edt_vmt_target.setText(p)
            try:
                self.txt_vmt.setPlainText(preview.decode_text_bytes(vi.read(p)))
                if not self.edt_vmt_title.text().strip():
                    self.edt_vmt_title.setText(f"材质微调 - {Path(p).stem}")
            except Exception as exc:
                self.lbl_vmt_status.setText(f"读取失败: {exc}")

        def failed(msg: str) -> None:
            QMessageBox.warning(self, "原版索引不可用", msg)

        self.start_task(
            "pick_vanilla", "正在读取原版索引...", work,
            on_success=done, on_error=failed, with_progress=False,
        )

    def on_vmt_pick_repo(self) -> None:
        if self.is_task_active("pick_repo"):
            return

        def work() -> list[tuple[str, tuple[str, str]]]:
            entries: list[tuple[str, tuple[str, str]]] = []
            for it in self.manager.items.values():
                if it.category != "addons":
                    continue
                try:
                    vpk = self.manager.get_vpk(it)
                except Exception:
                    continue
                for e in vpk.entries:
                    if e.path.lower().endswith(".vmt"):
                        entries.append((f"{it.title}  ::  {e.path}", (it.id, e.path)))
            return entries

        def done(entries: list[tuple[str, tuple[str, str]]]) -> None:
            if not entries:
                QMessageBox.information(self, "仓库 VMT", "仓库的 VPK 里没有找到 .vmt 文件。")
                return
            dlg = PathPickerDialog("选择仓库模组 .vmt", entries, self)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            payload = dlg.selected_payload()
            if not payload:
                return
            mod_id, p = payload
            self.edt_vmt_target.setText(p)
            try:
                self.txt_vmt.setPlainText(
                    preview.decode_text_bytes(self.manager.read_mod_file(self.manager.items[mod_id], p))
                )
                if not self.edt_vmt_title.text().strip():
                    self.edt_vmt_title.setText(f"材质微调 - {Path(p).stem}")
            except Exception as exc:
                self.lbl_vmt_status.setText(f"读取失败: {exc}")

        def failed(msg: str) -> None:
            QMessageBox.warning(self, "扫描仓库失败", msg)

        self.start_task(
            "pick_repo", "正在扫描仓库 VPK...", work,
            on_success=done, on_error=failed, with_progress=False,
        )

    def on_vmt_pack(self) -> None:
        target = normalize_path(self.edt_vmt_target.text().strip())
        text = self.txt_vmt.toPlainText()
        if not target.lower().endswith(".vmt") or not text.strip():
            QMessageBox.warning(self, "VMT 制作", "请填写目标 .vmt 路径并提供 VMT 文本。")
            return
        if self.active_mutation_key() is not None:
            self.statusBar().showMessage("正在执行其他仓库/部署操作，请稍候", 2500)
            return
        selfillum = self.chk_vmt_selfillum.isChecked()
        color2 = self.edt_vmt_color2.text().strip() or None
        no_phong = self.chk_vmt_nophong.isChecked()
        remove_envmap = self.chk_vmt_noenv.isChecked()
        title = self.edt_vmt_title.text().strip() or f"材质微调 - {Path(target).stem}"
        author = self.edt_vmt_author.text().strip()
        category = self.edt_vmt_cat.text().strip() or "制作/材质"
        self.btn_vmt_pack.setEnabled(False)

        def work() -> dict[str, Any]:
            new_text = studio.tweak_vmt(
                text, selfillum=selfillum, color2=color2,
                no_phong=no_phong, remove_envmap=remove_envmap,
            )
            out_dir = self.manager.data_dir / "studio"
            out_dir.mkdir(parents=True, exist_ok=True)
            base = re.sub(r"[^A-Za-z0-9_.-]+", "_", Path(target).stem)[:30] or "material"
            out = out_dir / f"vmt_{base}_{int(time.time() * 1000)}.vpk"
            studio.make_vmt_addon(
                out, title=title, author=author, description="VMT 属性微调",
                category=category, target_path=target, vmt_text=new_text,
            )
            imported = self.manager.repo.import_addons([out])
            return {
                "out": str(out),
                "item": imported[-1],
                "title": title,
                "target": target,
                "category": category,
            }

        def done(result: dict[str, Any]) -> None:
            self._finish_created_mod(result["item"], result["category"], result["title"])
            self.lbl_vmt_status.setText(f"已生成并启用：{result['title']} -> {result['target']}")
            QMessageBox.information(
                self, "VMT 制作完成",
                f"已生成/启用：\n{result['out']}\n目标：{result['target']}",
            )

        def failed(msg: str) -> None:
            QMessageBox.warning(self, "VMT 生成失败", msg)

        def finished() -> None:
            self.btn_vmt_pack.setEnabled(True)

        if not self.start_task(
            "studio_pack", "正在生成 VMT Mod...", work,
            on_success=done, on_error=failed, on_finished=finished,
            with_progress=False,
        ):
            self.btn_vmt_pack.setEnabled(True)
