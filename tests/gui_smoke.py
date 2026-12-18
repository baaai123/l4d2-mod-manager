"""Headless GUI smoke test: builds a sandbox, launches MainWindow offscreen,
exercises async previews/imports/studio, navigation, theme and conflict badges."""
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QLabel,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QTreeWidget,
)
from l4d2_manager.core import ModManager
from l4d2_manager.vpk import write_vpk
from l4d2_manager.gui import MainWindow
from l4d2_manager.ui import icons, theme


def info(title):
    return f'"AddonInfo"\n{{\n addontitle "{title}"\n addonauthor "tester"\n}}\n'.encode("utf-8")


def tiny_wav_bytes():
    import io, wave
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(b"\x00\x00\x00\x00" * 2000)
    return buf.getvalue()


def wait_until(predicate, label, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if predicate():
            return
        time.sleep(0.01)
    QApplication.processEvents()
    raise AssertionError(f"timeout waiting for {label}")


def collect_widget_texts(root):
    texts = []
    for w in root.findChildren(QLabel):
        texts.append(w.text())
    for w in root.findChildren(QPushButton):
        texts.append(w.text())
    for w in root.findChildren(QToolButton):
        texts.append(w.text())
    for w in root.findChildren(QCheckBox):
        texts.append(w.text())
    for w in root.findChildren(QTreeWidget):
        def walk(item):
            texts.append(item.text(0))
            for i in range(item.childCount()):
                walk(item.child(i))
        for i in range(w.topLevelItemCount()):
            walk(w.topLevelItem(i))
    return texts


def main():
    td = tempfile.TemporaryDirectory()
    root = Path(td.name)
    game = root / "left4dead2"
    (game / "addons").mkdir(parents=True)
    (game / "media").mkdir()
    (game / "sound").mkdir()
    (game / "gameinfo.txt").write_text("game", encoding="utf-8")
    (game / "media" / "l4d2_background01.bik").write_bytes(b"OLD")
    (game / "addonlist.txt").write_bytes(b'"AddonList"\r\n{\r\n}\r\n')
    # synthetic vanilla update pack (for coverage radar + VTF studio)
    from l4d2_manager import studio as _studio
    from l4d2_manager.vpk import write_vpk as _write_vpk
    from PIL import Image as _Image
    _img = _Image.new("RGB", (64, 64), (10, 200, 30))
    _vtf, _ = _studio.encode_vtf(_img, target_path="materials/effects/flashlight001.vtf", version="7.4")
    _write_vpk(str(root / "update" / "pak01_dir.vpk"), {
        "models/survivors/survivor_namvet.mdl": b"IDST\x00\x00\x00\x00",
        "materials/effects/flashlight001.vtf": _vtf,
    })

    pack = root / "pack"
    p1 = pack / "modA.vpk"
    p2 = pack / "modB.vpk"
    write_vpk(str(p1), {
        "addoninfo.txt": info("Mod A 中文标题"),
        "addonimage.jpg": b"\xff\xd8\xff\xe0fake",
        "models/shared.mdl": b"AAA",
        "scripts/vscripts/test.nut": b"if (true) { printl(\"hello from VPK\"); }\n",
        "sound/weapons/machinergun_m60/gunother/rifle_slideforward.wav": tiny_wav_bytes(),
    })
    write_vpk(str(p2), {
        "addoninfo.txt": info("Mod B"),
        "models/shared.mdl": b"BBB",
    })
    p3 = pack / "新建文件夹" / "人物" / "人物bill.vpk"
    write_vpk(str(p3), {
        "addoninfo.txt": info("Bill Mod"),
        "models/shared.mdl": b"CCC",
    })
    (pack / "media").mkdir()
    (pack / "media" / "l4d2_background01.bik").write_bytes(b"NEWMEDIA")
    (pack / "sound" / "player").mkdir(parents=True)
    (pack / "sound" / "player" / "x.wav").write_bytes(b"RIFF")

    mgr = ModManager(data_dir=root / "data")
    mgr.config.set_game_root(str(game))
    mgr.import_pack(pack)
    mgr.refresh()
    app = QApplication(sys.argv)
    win = MainWindow(mgr)
    win.show()
    app.processEvents()
    assert win.mod_table.rowCount() == 5, win.mod_table.rowCount()
    assert win.tabs.count() == 5, win.tabs.count()

    # ---- UI shell / design tokens / icons / no emoji / import menu
    qss = app.styleSheet()
    for token in (theme.Colors.BG, theme.Colors.SURFACE, theme.Colors.SURFACE_2, theme.Colors.BORDER,
                  theme.Colors.ACCENT, theme.Colors.DANGER):
        assert token in qss, token
    for forbidden in ("box-shadow", "backdrop-filter", "display: grid", "display: flex", "transition:"):
        assert forbidden not in qss.lower(), forbidden
    assert not icons.icon("folder", theme.Colors.ACCENT, 16).isNull()
    assert icons.pixmap("alert", theme.Colors.DANGER, 16).width() == 16
    assert win.cat_tree.indentation() == 14
    assert win.mod_table.showGrid() is False
    assert win.mod_table.verticalHeader().defaultSectionSize() == 38
    assert win.btn_restore.property("variant") == "dangerOutline"
    assert win.btn_import_menu.menu() is not None and len(win.btn_import_menu.menu().actions()) == 4
    assert "导入" in win.btn_import_menu.text()
    banned = set("▶■↑↓●○⚠•←")
    for txt in collect_widget_texts(win):
        assert not (set(txt) & banned), f"banned symbol in widget text: {txt!r}"
        for ch in txt:
            cp = ord(ch)
            assert not (0x1F300 <= cp <= 0x1FAFF or 0x2600 <= cp <= 0x27BF), f"emoji in text: {txt!r}"

    # ---- async worker + duplicate-start protection
    smoke_result = []
    started = win.start_task(
        "smoke_task", "smoke async", lambda: (time.sleep(0.05), 7)[1],
        on_success=lambda r: smoke_result.append(r), with_progress=False,
    )
    assert started
    assert win.start_task("smoke_task", "dup", lambda: 0, with_progress=False) is False
    wait_until(lambda: smoke_result == [7], "async worker result")
    wait_until(lambda: not win.is_task_active("smoke_task"), "async worker cleanup")

    # progress feedback for a worker using the progress callback
    progress_result = []
    started = win.start_task(
        "smoke_progress", "smoke progress",
        lambda progress: (progress(1, 2, "step 1"), time.sleep(0.05), progress(2, 2, "step 2"), "done")[-1],
        on_success=lambda r: progress_result.append(r), with_progress=True, progress_max=2,
    )
    assert started
    assert win.task_progress.isVisible()
    assert win.task_progress.maximum() == 2
    wait_until(lambda: progress_result == ["done"], "progress worker result")
    wait_until(lambda: not win.is_task_active("smoke_progress"), "progress worker cleanup")
    assert not win.task_progress.isVisible()

    # Player mode by default: file tree hidden, auto preview works.
    assert not win.chk_dev_mode.isChecked()
    assert not win.file_tree.isVisible()
    assert win.asset_row.isVisibleTo(win)
    # Category tree has nested multi-level path 人物/Bill.
    root_item = win.cat_tree.topLevelItem(0)
    assert "全部分类 (5)" in root_item.text(0)
    char_node = None
    bill_node = None
    for i in range(root_item.childCount()):
        ch = root_item.child(i)
        if ch.text(0).startswith("人物"):
            char_node = ch
            for j in range(ch.childCount()):
                if ch.child(j).text(0).startswith("Bill"):
                    bill_node = ch.child(j)
    assert char_node is not None and bill_node is not None
    # Selecting a single-item category must select and show that item.
    win.cat_tree.setCurrentItem(bill_node)
    app.processEvents()
    assert win.mod_table.rowCount() == 1, win.mod_table.rowCount()
    assert len(win.mod_table.selectionModel().selectedRows()) == 1
    assert win._current_item is not None and win._current_item.title.startswith("Bill Mod")
    # Back to all categories; previous single-row selection bug regression check.
    win.cat_tree.setCurrentItem(root_item)
    app.processEvents()
    assert win.mod_table.rowCount() == 5
    win.cat_tree.setCurrentItem(bill_node)
    app.processEvents()
    assert win.mod_table.rowCount() == 1
    assert win._current_item.title.startswith("Bill Mod")
    win.cat_tree.setCurrentItem(root_item)
    app.processEvents()
    mgr.refresh()
    a = next(i for i in mgr.items.values() if i.title.startswith("Mod A"))
    win.show_item(a)
    app.processEvents()
    # auto preview picks the audio asset first (decoded off the GUI thread)
    wait_until(lambda: win.cmb_asset.count() >= 1, "asset candidates")
    wait_until(lambda: "rifle_slideforward.wav" in win.lbl_audio.text().replace("\u200b", ""), "audio preview")
    wait_until(lambda: win.prev_stack.currentWidget() is win.page_audio, "audio preview page")
    win.grab().save("/tmp/l4d2_manager_player.png")

    # Switch on developer mode -> raw file tree + filter visible.
    win.chk_dev_mode.setChecked(True)
    app.processEvents()
    assert mgr.config.dev_mode
    assert win.file_tree.isVisible()
    win.show_item(a)
    app.processEvents()
    win.edt_tree_filter.setText("test.nut")
    win.populate_tree()
    item = None
    for i in range(win.file_tree.topLevelItemCount()):
        top = win.file_tree.topLevelItem(i)
        if top.text(0) == "scripts":
            child1 = top.child(0)
            if child1 and child1.childCount():
                item = child1.child(0)
            else:
                item = child1
    assert item is not None
    win.file_tree.setCurrentItem(item)
    win.on_tree_selection()
    wait_until(lambda: "hello from VPK" in win.txt_preview.toPlainText(), "text preview")
    # Long path audio preview: must wrap and not squeeze the file tree.
    win.edt_tree_filter.setText("rifle_slideforward")
    win.populate_tree()
    leaf = None
    stack = [win.file_tree.topLevelItem(i) for i in range(win.file_tree.topLevelItemCount())]
    while stack:
        node = stack.pop()
        if node.data(0, 0x0100):
            leaf = node
            break
        stack.extend(node.child(i) for i in range(node.childCount()))
    assert leaf is not None
    win.file_tree.setCurrentItem(leaf)
    win.on_tree_selection()
    wait_until(lambda: "rifle_slideforward.wav" in win.lbl_audio.text().replace("\u200b", ""), "long path audio")
    assert "sound/" not in win.lbl_sel_file.text()  # toolbar only shows basename
    assert win.file_tree.width() >= 200, win.file_tree.width()
    assert win.prev_stack.width() > 100, win.prev_stack.width()
    assert win.lbl_audio.sizePolicy().horizontalPolicy() == QSizePolicy.Policy.Ignored
    win.grab().save("/tmp/l4d2_manager_library.png")
    # reset filter and select Mod A for subsequent checks
    win.edt_tree_filter.setText("")
    win.populate_tree()
    win.show_item(a)
    app.processEvents()

    # toggle A and B via the synchronous compatibility API path
    b = next(i for i in mgr.items.values() if i.title == "Mod B")
    win._toggle_mod(a.id, True)
    win._toggle_mod(b.id, True)
    app.processEvents()
    assert mgr.is_enabled(a.id) and mgr.is_enabled(b.id)
    assert win.conflict_result["active_total"] >= 1
    # dynamic nav badge should reflect active conflicts
    assert win._nav_badge.isVisible()
    assert win._nav_badge.text() == str(win.conflict_result["active_total"])

    # conflicts tab
    win.tabs.setCurrentIndex(1)
    app.processEvents()
    assert win.conf_table.rowCount() >= 1
    win.conf_table.selectRow(0)
    win.on_conflict_selection()
    assert "shared.mdl" in win.txt_conf_detail.toPlainText()

    # media tab & async thumbnail/info
    win.tabs.setCurrentIndex(0)
    m = next(i for i in mgr.items.values() if i.category == "media")
    win.show_item(m)
    app.processEvents()
    win.preview_file(m.files[0])
    wait_until(lambda: "l4d2_background01.bik" in win.lbl_video.text().replace("\u200b", ""), "video preview")
    assert win.prev_stack.currentWidget() is win.page_video

    # coverage radar tab (vanilla index + analysis run in worker)
    win.tabs.setCurrentIndex(win.coverage_tab_index)
    app.processEvents()
    wait_until(lambda: win._coverage_result is not None, "coverage result")
    assert win.cov_progress.maximum() > 0
    # pick a synthetic slot and verify detail/buttons update
    cov_items = win._coverage_result["items"]
    bill_item = next(it for it in cov_items if it["id"] == "survivor_bill")
    slot_name, slot_data = next(iter(bill_item["slots"].items()))
    win.on_cov_slot_clicked(bill_item, slot_name, slot_data)
    assert win.btn_cov_search.isEnabled()

    # studio VTF tab: load vanilla vtf target and generate/enable a mod (async)
    from PySide6.QtWidgets import QMessageBox as _QMB
    _orig_info = _QMB.information
    _orig_warn = _QMB.warning
    _orig_crit = _QMB.critical
    _warnings = []
    _QMB.information = staticmethod(lambda *a, **k: _QMB.StandardButton.Ok)
    _QMB.warning = staticmethod(lambda *a, **k: _warnings.append(a) or _QMB.StandardButton.Ok)
    _QMB.critical = staticmethod(lambda *a, **k: _warnings.append(a) or _QMB.StandardButton.Ok)
    try:
        win.tabs.setCurrentIndex(win.studio_tab_index)
        win.studio_tabs.setCurrentIndex(0)
        win.studio_load_target("materials/effects/flashlight001.vtf", source="vanilla")
        wait_until(lambda: win._studio_source_img is not None, "studio target image")
        wait_until(lambda: "VTF 7.4" in win.lbl_studio_orig_info.text(), "studio target metadata")
        assert win.lbl_studio_orig_info.text().strip()
        wait_until(lambda: not win.is_task_active("studio_preview"), "studio preview worker")
        win.edt_studio_title.setText("Smoke VTF Mod")
        win.on_studio_pack_vtf()
        wait_until(
            lambda: any(it.title == "Smoke VTF Mod" and mgr.is_enabled(it.id) for it in mgr.items.values()),
            "studio VTF mod enabled",
        )
        wait_until(lambda: not win.is_task_active("studio_pack"), "studio pack worker done")
        app.processEvents()
        assert not _warnings, _warnings
        assert any(it.title == "Smoke VTF Mod" and mgr.is_enabled(it.id) for it in mgr.items.values())
    finally:
        _QMB.information = _orig_info
        _QMB.warning = _orig_warn
        _QMB.critical = _orig_crit

    # deploy tab
    win.tabs.setCurrentIndex(4)
    app.processEvents()
    wait_until(lambda: "Addons 3 个" in win.lbl_deploy_summary.text(), "deploy summary")
    win.grab().save("/tmp/l4d2_manager_smoke.png")

    # async toggle path via the custom switch delegate + duplicate guard + badge refresh
    from PySide6.QtCore import Qt as _Qt
    from PySide6.QtTest import QTest as _QTest
    row_a = next(
        r for r in range(win.mod_table.rowCount())
        if win.mod_table.item(r, 1).text().startswith("Mod A")
    )
    switch_rect = win.mod_table.visualRect(win.mod_table.model().index(row_a, 0))
    _QTest.mouseClick(
        win.mod_table.viewport(),
        _Qt.MouseButton.LeftButton,
        _Qt.KeyboardModifier.NoModifier,
        switch_rect.center(),
    )
    wait_until(
        lambda: not mgr.is_enabled(a.id) and not win.is_task_active(f"toggle:{a.id}"),
        "async toggle disabled",
    )
    assert win.mod_table.isEnabled()
    wait_until(lambda: not win.is_task_active("conflicts"), "conflicts after async toggle")
    assert win.conflict_result["active_total"] == 0
    assert not win._nav_badge.isVisible()

    # async import through the UI handler (folder dialog + message box patched)
    from PySide6.QtWidgets import QFileDialog as _QFD
    import_pack = root / "pack_async"
    write_vpk(str(import_pack / "async_mod.vpk"), {
        "addoninfo.txt": info("Import Async Mod"),
        "models/async.mdl": b"ASYNC",
    })
    _orig_dir = _QFD.getExistingDirectory
    _orig_info2 = _QMB.information
    _info_calls = []
    _QFD.getExistingDirectory = staticmethod(lambda *a, **k: str(import_pack))
    _QMB.information = staticmethod(lambda *a, **k: _info_calls.append(a) or _QMB.StandardButton.Ok)
    try:
        win.on_import_pack()
        assert not win.btn_import_menu.isEnabled()
        wait_until(lambda: not win.is_task_active("import"), "async import worker")
        wait_until(
            lambda: any(it.title == "Import Async Mod" for it in mgr.items.values()),
            "async imported item",
        )
        assert win.btn_import_menu.isEnabled()
        assert win.mod_table.isEnabled()
        assert any("导入完成" in str(call[1]) for call in _info_calls)
    finally:
        _QFD.getExistingDirectory = _orig_dir
        _QMB.information = _orig_info2

    # async restore-all through the UI handler
    _orig_question = _QMB.question
    _QMB.question = staticmethod(lambda *a, **k: _QMB.StandardButton.Yes)
    try:
        win.on_restore_all()
        wait_until(lambda: not win.is_task_active("restore_all"), "async restore worker")
        assert all(not mgr.enabled_ids(c) for c in ("addons", "media", "sound"))
        assert "Addons 0 个" in win.lbl_deploy_summary.text()
    finally:
        _QMB.question = _orig_question
    wait_until(lambda: not win.is_task_active("conflicts"), "conflicts after restore")
    print("GUI smoke OK; rows:", win.mod_table.rowCount(),
          "conflicts:", win.conflict_result["total"],
          "active:", win.conflict_result["active_total"])
    win.close()
    app.processEvents()
    wait_until(lambda: not win._tasks, "all workers stopped")
    td.cleanup()


if __name__ == "__main__":
    main()
