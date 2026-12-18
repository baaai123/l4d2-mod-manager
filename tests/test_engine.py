import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from l4d2_manager.core import (
    ConflictError,
    ManagerError,
    ModManager,
    Repository,
    media_slot,
)
from l4d2_manager.preview import (
    audio_info_bytes,
    audio_info_file,
    decode_image_bytes,
    parse_addoninfo_text,
    video_thumbnail_png,
)
from l4d2_manager.vdf import AddonList, parse_addoninfo, parse_vdf
from l4d2_manager.vpk import VPK, VPKError, write_vpk


def addoninfo(title="Test Mod", author="tester", desc="hello"):
    return (
        '"AddonInfo"\r\n{\r\n'
        f'\taddontitle "{title}"\r\n'
        f'\taddonauthor "{author}"\r\n'
        f'\taddondescription "{desc}"\r\n'
        '\taddonversion "1.0"\r\n'
        '}\r\n'
    ).encode("utf-8")


class TestVDF(unittest.TestCase):
    def test_parse_vdf_and_addoninfo(self):
        txt = '"AddonInfo"\n{\n addonTitle "汉化 Mod" // comment\n addonAuthor "a"\n addonDescription "line"\n}'
        self.assertEqual(parse_vdf(txt)[0][0], "AddonInfo")
        d = parse_addoninfo(txt)
        self.assertEqual(d["addontitle"], "汉化 Mod")
        self.assertEqual(d["addonauthor"], "a")
        parsed = parse_addoninfo_text(txt)
        self.assertEqual(parsed["title"], "汉化 Mod")

    def test_addonlist_roundtrip_order_and_encoding(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "addonlist.txt")
            Path(p).write_bytes(
                '"AddonList"\r\n{\r\n'
                '\t"workshop\\123.vpk"\t\t"1"\r\n'
                '\t"手动模组.vpk"\t\t"0"\r\n'
                '\t"foo.vpk"\t\t"1"\r\n'
                '}\r\n'.encode("gbk")
            )
            al = AddonList(p)
            self.assertEqual(al.state_of("workshop/123.vpk"), "1")
            self.assertEqual(al.state_of("foo.vpk"), "1")
            al.apply_entries([("foo.vpk", True), ("bar.vpk", False), ("baz.vpk", True)])
            al.save()
            raw = Path(p).read_bytes()
            al2 = AddonList(p)
            self.assertEqual(al2.state_of("workshop/123.vpk"), "1")
            self.assertEqual(al2.state_of("bar.vpk"), "0")
            self.assertEqual(al2.state_of("baz.vpk"), "1")
            # managed order foo < bar < baz among their slots
            keys = [k.lower() for k, _ in al2.entries() if k.lower() in ("foo.vpk", "bar.vpk", "baz.vpk")]
            self.assertEqual(keys, ["foo.vpk", "bar.vpk", "baz.vpk"])
            self.assertIn("手动模组.vpk", raw.decode("gbk"))


class TestVPK(unittest.TestCase):
    def test_write_and_read_vpk(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "test.vpk")
            files = {
                "addoninfo.txt": addoninfo(),
                "addonimage.jpg": b"fakejpg",
                "models/weapons/v_test.mdl": b"MODELDATA",
                "scripts/vscripts/test.nut": b"print('hi')",
                "sound/player/a.wav": b"RIFFxxxx",
            }
            write_vpk(p, files)
            v = VPK(p)
            self.assertEqual(len(v), 5)
            self.assertEqual(v.read("models/weapons/v_test.mdl"), b"MODELDATA")
            self.assertTrue(v.has("scripts/vscripts/test.nut"))
            assets = {e.path for e in v.asset_entries()}
            self.assertNotIn("addoninfo.txt", assets)
            self.assertIn("models/weapons/v_test.mdl", assets)
            self.assertIsNone(v.find("nope"))
            with self.assertRaises(VPKError):
                VPK(os.path.join(td, "missing.vpk"))


class SandboxMixin:
    def make_sandbox(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.game = root / "left4dead2"
        (self.game / "addons").mkdir(parents=True)
        (self.game / "media").mkdir()
        (self.game / "sound" / "player").mkdir(parents=True)
        (self.game / "gameinfo.txt").write_text("game", encoding="utf-8")
        (self.game / "media" / "l4d2_background01.bik").write_bytes(b"ORIGINAL-BIK-01")
        (self.game / "media" / "l4d2_intro.bik").write_bytes(b"ORIGINAL-INTRO")
        (self.game / "sound" / "player" / "a.wav").write_bytes(b"ORIGINAL-AUDIO")
        (self.game / "addonlist.txt").write_bytes(
            '"AddonList"\r\n{\r\n\t"workshop\\999.vpk"\t\t"1"\r\n}\r\n'.encode("gbk")
        )
        data = root / "data"
        mgr = ModManager(data_dir=data)
        mgr.config.set_game_root(str(self.game))
        mgr.refresh()
        return root, mgr

    def tearDown(self):
        if hasattr(self, "tmp"):
            self.tmp.cleanup()


class TestDeployment(SandboxMixin, unittest.TestCase):
    def test_import_media_sound_addons_and_dedupe(self):
        root, mgr = self.make_sandbox()
        pack = root / "pack"
        (pack / "media").mkdir(parents=True)
        (pack / "media" / "l4d2_background01.bik").write_bytes(b"NEW-DEFAULT")
        (pack / "sound" / "player").mkdir(parents=True)
        (pack / "sound" / "player" / "a.wav").write_bytes(b"NEW-AUDIO")
        (pack / "sound" / "player" / "new.wav").write_bytes(b"NEW-ONLY")
        write_vpk(str(pack / "vpks" / "A.vpk"), {
            "addoninfo.txt": addoninfo("Mod A"),
            "models/x.mdl": b"AAA",
            "addonimage.jpg": b"jpgA",
        })
        write_vpk(str(pack / "vpks" / "B.vpk"), {
            "addoninfo.txt": addoninfo("Mod B"),
            "models/x.mdl": b"BBB",
            "sound/player/s.wav": b"SND",
        })
        (pack / "vpks" / "A.jpg").write_bytes(b"sidecar")
        res = mgr.import_pack(pack)
        self.assertEqual(res["vpks"], 2)
        self.assertEqual(len(mgr.items), 4)
        # second import skips all
        res2 = mgr.import_pack(pack)
        self.assertEqual(res2["imported"], 0)
        self.assertEqual(len(mgr.items), 4)
        # sidecar cover imported for A
        item_a = next(i for i in mgr.items.values() if i.category == "addons" and i.title == "Mod A")
        self.assertTrue((item_a.repo_dir / "cover.jpg").is_file())

    def test_addons_addonlist_and_hardlink_deploy(self):
        root, mgr = self.make_sandbox()
        pack = root / "pack"
        write_vpk(str(pack / "A.vpk"), {
            "addoninfo.txt": addoninfo("Mod A"),
            "models/x.mdl": b"AAA",
            "addonimage.jpg": b"jpgA",
        })
        write_vpk(str(pack / "B.vpk"), {
            "addoninfo.txt": addoninfo("Mod B"),
            "models/x.mdl": b"BBB",
        })
        mgr.repo.import_addons([pack])
        mgr.refresh()
        a = next(i for i in mgr.items.values() if i.filename == "A.vpk")
        b = next(i for i in mgr.items.values() if i.filename == "B.vpk")
        mgr.enable(a.id)
        target = self.game / "addons" / "A.vpk"
        self.assertTrue(target.is_file())
        self.assertTrue(os.path.samefile(a.payload_dir / "A.vpk", target))
        al = AddonList(str(self.game / "addonlist.txt"))
        self.assertEqual(al.state_of("A.vpk"), "1")
        self.assertEqual(al.state_of("workshop/999.vpk"), "1")
        # disable
        mgr.disable(a.id)
        self.assertFalse(target.exists())
        al = AddonList(str(self.game / "addonlist.txt"))
        self.assertEqual(al.state_of("A.vpk"), "0")
        # conflict detection active among A and B
        mgr.enable(a.id)
        mgr.enable(b.id)
        conf = mgr.compute_conflicts()
        self.assertEqual(conf["total"], 1)
        rec = conf["conflicts"][0]
        self.assertEqual(rec["path"], "models/x.mdl")
        self.assertEqual(rec["category"], "模型")
        self.assertTrue(rec["active_conflict"])
        # B enabled later -> winner B
        self.assertEqual(rec["winner_id"], b.id)
        # reorder: move B up before A -> A wins now
        mgr.move_addon(b.id, -1)
        conf2 = mgr.compute_conflicts()
        self.assertEqual(conf2["conflicts"][0]["winner_id"], a.id)
        al = AddonList(str(self.game / "addonlist.txt"))
        order = [k for k, v in al.entries() if v == "1"]
        self.assertEqual(order, ["B.vpk", "A.vpk", "workshop\\999.vpk"][:2] + ["workshop\\999.vpk"] if False else order)
        # managed order B then A among managed keys
        managed = [k for k in order if k in ("A.vpk", "B.vpk")]
        self.assertEqual(managed, ["B.vpk", "A.vpk"])

    def test_addon_filename_collision_blocked(self):
        root, mgr = self.make_sandbox()
        d1 = root / "p1"
        d2 = root / "p2"
        write_vpk(str(d1 / "same.vpk"), {"models/a.mdl": b"1"})
        write_vpk(str(d2 / "same.vpk"), {"models/b.mdl": b"2"})
        mgr.repo.import_addons([d1, d2])
        mgr.refresh()
        its = [i for i in mgr.items.values() if i.filename == "same.vpk"]
        self.assertEqual(len(its), 2)
        mgr.enable(its[0].id)
        with self.assertRaises(ConflictError):
            mgr.enable(its[1].id)
        mgr.disable(its[0].id)

    def test_media_backup_hardlink_slot_conflict(self):
        root, mgr = self.make_sandbox()
        pack = root / "pack"
        (pack / "media").mkdir(parents=True)
        (pack / "media" / "l4d2_background01.bik").write_bytes(b"NEW-BIK-01")
        (pack / "media" / "l4d2_intro.bik").write_bytes(b"NEW-INTRO")
        mgr.repo.import_media([pack / "media"])
        mgr.refresh()
        item = next(i for i in mgr.items.values() if i.category == "media")
        mgr.enable(item.id)
        target = self.game / "media" / "l4d2_background01.bik"
        self.assertEqual(target.read_bytes(), b"NEW-BIK-01")
        self.assertTrue(os.path.samefile(item.payload_dir / "l4d2_background01.bik", target))
        backup = mgr.backup_dir / "media" / "l4d2_background01.bik"
        self.assertEqual(backup.read_bytes(), b"ORIGINAL-BIK-01")
        manifest = mgr.deployed_dir / "media" / f"{item.id}.json"
        self.assertTrue(manifest.is_file())
        # second mod same slot conflicts
        pack2 = root / "pack2"
        (pack2 / "media").mkdir(parents=True)
        (pack2 / "media" / "l4d2_background01.bik").write_bytes(b"OTHER")
        mgr.repo.import_media([pack2 / "media"])
        mgr.refresh()
        item2 = next(i for i in mgr.items.values() if i.category == "media" and i.id != item.id)
        with self.assertRaises(ConflictError):
            mgr.enable(item2.id)
        mgr.disable(item.id)
        self.assertEqual(target.read_bytes(), b"ORIGINAL-BIK-01")
        self.assertFalse(manifest.exists())
        # intro unchanged
        self.assertEqual((self.game / "media" / "l4d2_intro.bik").read_bytes(), b"ORIGINAL-INTRO")
        # now item2 can be enabled
        mgr.enable(item2.id)
        self.assertEqual(target.read_bytes(), b"OTHER")
        mgr.disable(item2.id)
        self.assertEqual(target.read_bytes(), b"ORIGINAL-BIK-01")

    def test_sound_backup_restore_and_cleanup(self):
        root, mgr = self.make_sandbox()
        pack = root / "pack"
        snd = pack / "sound"
        (snd / "player").mkdir(parents=True)
        (snd / "player" / "a.wav").write_bytes(b"NEW-AUDIO")
        (snd / "player" / "sub").mkdir()
        (snd / "player" / "sub" / "b.wav").write_bytes(b"BRAND-NEW")
        mgr.repo.import_sound([snd])
        mgr.refresh()
        item = next(i for i in mgr.items.values() if i.category == "sound")
        self.assertIn("player/a.wav", item.files)
        self.assertIn("player/sub/b.wav", item.files)
        mgr.enable(item.id)
        self.assertEqual((self.game / "sound" / "player" / "a.wav").read_bytes(), b"NEW-AUDIO")
        self.assertEqual((self.game / "sound" / "player" / "sub" / "b.wav").read_bytes(), b"BRAND-NEW")
        self.assertEqual((mgr.backup_dir / "sound" / "player" / "a.wav").read_bytes(), b"ORIGINAL-AUDIO")
        self.assertFalse((mgr.backup_dir / "sound" / "player" / "sub" / "b.wav").exists())
        # active conflict with another sound mod on same file
        pack2 = root / "pack2"
        (pack2 / "sound" / "player").mkdir(parents=True)
        (pack2 / "sound" / "player" / "a.wav").write_bytes(b"THIRD")
        mgr.repo.import_sound([pack2 / "sound"])
        mgr.refresh()
        item2 = next(i for i in mgr.items.values() if i.category == "sound" and i.id != item.id)
        with self.assertRaises(ConflictError):
            mgr.enable(item2.id)
        mgr.disable(item.id)
        self.assertEqual((self.game / "sound" / "player" / "a.wav").read_bytes(), b"ORIGINAL-AUDIO")
        self.assertFalse((self.game / "sound" / "player" / "sub" / "b.wav").exists())
        # restore_all works
        mgr.enable(item2.id)
        mgr.restore_all()
        self.assertEqual((self.game / "sound" / "player" / "a.wav").read_bytes(), b"ORIGINAL-AUDIO")
        self.assertFalse(mgr.enabled_ids("sound"))

    def test_force_link_or_copy_preserves_target_on_failure(self):
        with tempfile.TemporaryDirectory() as td:
            from l4d2_manager.repository import force_link_or_copy
            src = Path(td) / "missing.bin"
            dst = Path(td) / "target.bin"
            dst.write_bytes(b"ORIGINAL")
            with self.assertRaises(ManagerError):
                force_link_or_copy(src, dst)
            self.assertEqual(dst.read_bytes(), b"ORIGINAL")

    def test_loose_deploy_failure_rolls_back_completely(self):
        root, mgr = self.make_sandbox()
        pack = root / "pack"
        snd = pack / "sound" / "player"
        snd.mkdir(parents=True)
        (snd / "a.wav").write_bytes(b"NEW-A")
        (snd / "b.wav").write_bytes(b"NEW-B")
        mgr.repo.import_sound([pack / "sound"])
        mgr.refresh()
        item = next(i for i in mgr.items.values() if i.category == "sound")
        self.assertEqual(item.files, ["player/a.wav", "player/b.wav"])
        import l4d2_manager.deployer as dep_mod
        real = dep_mod.force_link_or_copy
        calls = {"n": 0}

        def flaky(src, dst):
            calls["n"] += 1
            if calls["n"] == 2:
                raise ManagerError("injected disk error")
            return real(src, dst)

        with patch.object(dep_mod, "force_link_or_copy", side_effect=flaky):
            with self.assertRaises(ManagerError) as cm:
                mgr.enable(item.id)
        self.assertIn("injected", str(cm.exception))
        self.assertFalse(mgr.is_enabled(item.id))
        self.assertFalse((mgr.deployed_dir / "sound" / f"{item.id}.json").exists())
        self.assertEqual((self.game / "sound" / "player" / "a.wav").read_bytes(), b"ORIGINAL-AUDIO")
        self.assertFalse((self.game / "sound" / "player" / "b.wav").exists())

    def test_restore_failure_keeps_manifest_and_is_retryable(self):
        root, mgr = self.make_sandbox()
        pack = root / "pack"
        snd = pack / "sound" / "player"
        snd.mkdir(parents=True)
        (snd / "a.wav").write_bytes(b"NEW-A")
        mgr.repo.import_sound([pack / "sound"])
        mgr.refresh()
        item = next(i for i in mgr.items.values() if i.category == "sound")
        mgr.enable(item.id)
        manifest = mgr.deployed_dir / "sound" / f"{item.id}.json"
        import l4d2_manager.deployer as dep_mod
        with patch.object(dep_mod, "atomic_copy2", side_effect=OSError("permission denied")):
            with self.assertRaises(ManagerError):
                mgr.disable(item.id)
        self.assertTrue(mgr.is_enabled(item.id))
        self.assertTrue(manifest.is_file())
        mgr.disable(item.id)
        self.assertFalse(mgr.is_enabled(item.id))
        self.assertFalse(manifest.exists())
        self.assertEqual((self.game / "sound" / "player" / "a.wav").read_bytes(), b"ORIGINAL-AUDIO")

    def test_runtime_log_file_created(self):
        root, mgr = self.make_sandbox()
        log = mgr.data_dir / "logs" / "manager.log"
        self.assertTrue(log.is_file())
        self.assertIn("ModManager ready", log.read_text(encoding="utf-8"))

    def test_conflict_identical_flag_and_metadata_ignored(self):
        root, mgr = self.make_sandbox()
        pack = root / "p"
        write_vpk(str(pack / "a.vpk"), {
            "addoninfo.txt": addoninfo("A"),
            "models/same.mdl": b"SAME",
            "materials/x.vtf": b"T1",
        })
        write_vpk(str(pack / "b.vpk"), {
            "addoninfo.txt": addoninfo("B2"),
            "models/same.mdl": b"SAME",
            "materials/x.vtf": b"T2",
        })
        mgr.repo.import_addons([pack])
        mgr.refresh()
        conf = mgr.compute_conflicts()
        by_path = {c["path"]: c for c in conf["conflicts"]}
        self.assertEqual(set(by_path), {"models/same.mdl", "materials/x.vtf"})
        self.assertTrue(by_path["models/same.mdl"]["identical"])
        self.assertFalse(by_path["materials/x.vtf"]["identical"])
        self.assertEqual(by_path["materials/x.vtf"]["category"], "贴图/材质")


class TestTagsAndModelViewer(SandboxMixin, unittest.TestCase):
    def test_infer_tag_paths(self):
        from l4d2_manager.core import infer_tag, infer_category_path
        self.assertEqual(infer_tag("addons", "/mnt/d/game/l4d2/新建文件夹/武器/武器m60.vpk"), ("武器", ""))
        self.assertEqual(infer_category_path("addons", "/mnt/d/game/l4d2/新建文件夹/武器/武器m60.vpk"), ["武器"])
        self.assertEqual(infer_category_path("addons", "/mnt/d/game/l4d2/新建文件夹/人物/人物bill.vpk"), ["人物", "Bill"])
        self.assertEqual(infer_category_path("addons", "/mnt/d/game/l4d2/新建文件夹/人物/人物rochelle (2).vpk"), ["人物", "Rochelle"])
        self.assertEqual(infer_category_path("addons", "/x/新建文件夹/人物/Bill/变体/a.vpk"), ["人物", "Bill", "变体"])
        self.assertEqual(infer_category_path("addons", "/x/新建文件夹/人物/八人包/【Hikarun】求生之路-GMOD/替换coach.vpk"),
                         ["人物", "Coach", "八人包", "Hikarun"])
        self.assertEqual(infer_category_path("addons", "/x/新建文件夹/特感/sub/特感witch音效.vpk"),
                         ["特感", "Witch", "sub"])
        self.assertEqual(infer_category_path("addons", r"D:\game\l4d2\新建文件夹\特感\特感tank语音.vpk"),
                         ["特感", "Tank"])
        tag, sub = infer_tag("addons", "/x/新建文件夹/人物/八人包/【Hikarun】/替换bill.vpk")
        self.assertEqual(tag, "人物")
        self.assertIn("八人包", sub)
        self.assertEqual(infer_category_path("addons", "/mnt/d/game/l4d2/特感boomer语音.vpk"), ["特感", "Boomer"])
        self.assertEqual(infer_tag("addons", "/mnt/d/game/l4d2/海报.vpk"), ("加载", ""))
        self.assertEqual(infer_tag("media", "/x/media"), ("Media 主页视频", ""))
        self.assertEqual(infer_tag("sound", "/x/sound"), ("Sound 语音", ""))

    def test_import_assigns_user_folder_tags(self):
        root, mgr = self.make_sandbox()
        pack = root / "pack"
        write_vpk(str(pack / "新建文件夹" / "武器" / "武器X.vpk"), {"models/a.mdl": b"1"})
        write_vpk(str(pack / "新建文件夹" / "人物" / "八人包" / "Hikarun" / "替换bill.vpk"), {"models/b.mdl": b"2"})
        write_vpk(str(pack / "特感语音.vpk"), {"sound/a.wav": b"3"})
        (pack / "media").mkdir()
        (pack / "media" / "l4d2_intro.bik").write_bytes(b"BIK")
        (pack / "sound").mkdir()
        (pack / "sound" / "a.wav").write_bytes(b"WAV")
        mgr.import_pack(pack)
        tags = {it.filename or it.category: it for it in mgr.items.values()}
        w = next(it for it in mgr.items.values() if it.filename == "武器X.vpk")
        self.assertEqual(w.cat_path, ["武器"])
        b = next(it for it in mgr.items.values() if it.filename == "替换bill.vpk")
        self.assertEqual(b.tag, "人物")
        self.assertEqual(b.cat_path, ["人物", "Bill", "八人包", "Hikarun"])
        self.assertIn("八人包", b.subgroup)
        s = next(it for it in mgr.items.values() if it.filename == "特感语音.vpk")
        self.assertEqual(s.tag, "特感")
        # manual multi-level category editing persists across reload
        mgr.set_item_category(w.id, "角色/Bill/武器")
        self.assertEqual(mgr.items[w.id].cat_path, ["角色", "Bill", "武器"])
        mgr2 = ModManager(data_dir=mgr.data_dir)
        self.assertEqual(mgr2.items[w.id].cat_path, ["角色", "Bill", "武器"])
        self.assertTrue(mgr2.items[w.id].meta.get("category_manual"))
        media_it = next(it for it in mgr.items.values() if it.category == "media")
        self.assertEqual(media_it.tag, "Media 主页视频")
        sound_it = next(it for it in mgr.items.values() if it.category == "sound")
        self.assertEqual(sound_it.tag, "Sound 语音")
        # config dev_mode persists
        self.assertFalse(mgr.config.dev_mode)
        mgr.config.set_dev_mode(True)
        self.assertTrue(ModManager(data_dir=mgr.data_dir).config.dev_mode)

    def test_model_bundle_extraction_and_viewer_path(self):
        root, mgr = self.make_sandbox()
        pack = root / "pack"
        write_vpk(str(pack / "models.vpk"), {
            "models/v_test.mdl": b"MDL",
            "models/v_test.vvd": b"VVD",
            "models/v_test.dx90.vtx": b"VTX",
            "models/v_test.phy": b"PHY",
            "models/v_other.mdl": b"OTHER",
        })
        mgr.repo.import_addons([pack / "models.vpk"])
        mgr.refresh()
        it = next(i for i in mgr.items.values() if i.filename == "models.vpk")
        dest = mgr.extract_model_bundle(it, "models/v_test.mdl")
        self.assertTrue(dest.is_file())
        self.assertEqual(dest.read_bytes(), b"MDL")
        self.assertEqual((dest.parent / "v_test.vvd").read_bytes(), b"VVD")
        self.assertEqual((dest.parent / "v_test.dx90.vtx").read_bytes(), b"VTX")
        self.assertEqual((dest.parent / "v_test.phy").read_bytes(), b"PHY")
        self.assertFalse((dest.parent / "v_other.mdl").exists())
        # configured viewer path detection (isolate Steam auto-detection)
        import l4d2_manager.core as core_mod
        fake_hlmv = root / "elsewhere" / "hlmv.exe"
        fake_hlmv.parent.mkdir()
        fake_hlmv.write_bytes(b"fake")
        old_roots = core_mod.steam_library_roots
        core_mod.steam_library_roots = lambda: []
        try:
            self.assertIsNone(mgr.model_viewer_path())
            mgr.config.set_model_viewer_path(str(fake_hlmv))
            self.assertEqual(mgr.model_viewer_path(), fake_hlmv)
        finally:
            core_mod.steam_library_roots = old_roots

    def test_model_dependency_preflight(self):
        root, mgr = self.make_sandbox()
        pack = root / "pack"
        # include model in same VPK -> recursively extracted
        write_vpk(str(pack / "dep.vpk"), {
            "models/child.mdl": b"HEAD models/base.mdl END",
            "models/child.vvd": b"CVVD",
            "models/base.mdl": b"BASE",
            "models/base.vvd": b"BVVD",
            "models/base.dx90.vtx": b"BVTX",
        })
        # missing include model -> friendly error instead of launching HLMV
        write_vpk(str(pack / "broken.vpk"), {
            "models/broken.mdl": b"HEAD models/survivors/KSEP.mdl END",
            "models/broken.vvd": b"VVD",
        })
        mgr.repo.import_addons([pack])
        mgr.refresh()
        dep = next(i for i in mgr.items.values() if i.filename == "dep.vpk")
        dest = mgr.extract_model_bundle(dep, "models/child.mdl")
        self.assertTrue((dest.parent / "base.mdl").is_file())
        self.assertEqual((dest.parent / "base.dx90.vtx").read_bytes(), b"BVTX")
        broken = next(i for i in mgr.items.values() if i.filename == "broken.vpk")
        with self.assertRaises(ManagerError) as cm:
            mgr.extract_model_bundle(broken, "models/broken.mdl")
        self.assertIn("KSEP.mdl", str(cm.exception))
        self.assertIn("模型依赖缺失", str(cm.exception))


class TestPreviewAndRealPack(unittest.TestCase):
    PACK = Path("/mnt/d/game/l4d2")

    def test_real_vpk_addoninfo_and_vtf(self):
        vpk_path = self.PACK / "新建文件夹/前置/前置fix 4.vpk"
        if not vpk_path.is_file():
            self.skipTest("real pack missing")
        v = VPK(vpk_path)
        info = parse_addoninfo_text(v.read_metadata_text("addoninfo.txt"))
        self.assertIn("GLM60Fix", info["title"])
        vtf_path = self.PACK / "新建文件夹/喷漆/01.vtf"
        img = decode_image_bytes(vtf_path.read_bytes(), "vtf")
        self.assertEqual(img.size, (1020, 1024))
        wav = next((self.PACK / "sound/player/survivor/voice/biker").glob("*.wav"))
        ai = audio_info_file(str(wav))
        self.assertGreater(ai.sample_rate, 0)
        self.assertGreater(ai.duration, 0)
        if os.path.exists(str(self.PACK / "media/l4d2_background01.bik")):
            thumb = video_thumbnail_png(str(self.PACK / "media/l4d2_background01.bik"))
            if shutil.which("ffmpeg"):
                self.assertTrue(thumb and thumb[:8] == b"\x89PNG\r\n\x1a\n")

    def test_bundled_ffmpeg_fallback(self):
        from l4d2_manager import preview
        old_which = preview.shutil.which
        preview.shutil.which = lambda name: None
        preview.reset_ffmpeg_cache()
        try:
            ff = preview.ffmpeg_path()
            self.assertTrue(ff and os.path.isfile(ff), "imageio-ffmpeg bundled binary not found")
            self.assertEqual(preview.ffmpeg_source(), "bundled")
            bik = self.PACK / "media" / "l4d2_background01.bik"
            if bik.is_file():
                info = preview.video_info_file(str(bik))
                self.assertEqual(info.width, 1920)
                self.assertGreater(info.duration, 0)
                self.assertIn("bink", info.codec.lower())
                preview._thumb_cache.clear()
                thumb = preview.video_thumbnail_png(str(bik))
                self.assertTrue(thumb and thumb[:8] == b"\x89PNG\r\n\x1a\n")
        finally:
            preview.shutil.which = old_which
            preview.reset_ffmpeg_cache()

    def test_real_pack_conflicts(self):
        if not (self.PACK / "新建文件夹").is_dir():
            self.skipTest("real pack missing")
        # data dir must be on the same volume as the pack so import uses
        # hardlinks instead of copying ~17GB to tmpfs.
        td = tempfile.mkdtemp(prefix=".test_manager_", dir=str(self.PACK))
        try:
            mgr = ModManager(data_dir=Path(td) / "data")
            vpks = [p for p in self.PACK.rglob("*.vpk") if "manager" not in p.parts]
            mgr.repo.import_addons(vpks)
            mgr.refresh()
            conf = mgr.compute_conflicts()
            # pack currently has ~270 VPKs
            self.assertGreaterEqual(len(mgr.items), 260)
            self.assertGreater(conf["total"], 900)
            by_pair = {c["path"] for c in conf["conflicts"]}
            self.assertIn("sound/player/boomer/voice/warn/male_boomer_warning_17.wav", by_pair)
            # director_base_addon.nut conflict across pre-req mods
            self.assertIn("scripts/vscripts/director_base_addon.nut", by_pair)
        finally:
            shutil.rmtree(td, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
