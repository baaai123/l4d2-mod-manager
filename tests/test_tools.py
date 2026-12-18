import io
import json
import os
import shutil
import tempfile
import unittest
import wave
import zlib
from pathlib import Path

from PIL import Image

from l4d2_manager import coverage, studio
from l4d2_manager.core import ModManager
from l4d2_manager.vanilla import VanillaIndex
from l4d2_manager.vpk import VPK, write_vpk


def make_wav(seconds=0.5, rate=44100, channels=1):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = int(rate * seconds)
        w.writeframes(b"\x00\x00" * frames * channels)
    return buf.getvalue()


class TestStudio(unittest.TestCase):
    def test_image_processing_and_vtf_encoding_rules(self):
        img = Image.new("RGBA", (300, 100), (200, 50, 20, 255))
        self.assertEqual(studio.next_power_of_two(300), 512)
        # opaque -> DXT1; version 7.4; flags NO_MIP/CLAMP
        data, info = studio.encode_vtf(
            img, version="7.4", fmt="auto", target_path="materials/old/x.vtf",
            no_mip=True, clamp_s=True, clamp_t=True,
        )
        self.assertEqual(info["format"], "DXT1")
        self.assertEqual(info["version"], "7.4")
        self.assertEqual((info["width"], info["height"]), (512, 128))
        from srctools import vtf as svtf
        t = svtf.VTF.read(io.BytesIO(data))
        self.assertEqual(t.version, (7, 4))
        self.assertEqual(t.format, svtf.ImageFormats.DXT1)
        self.assertIn(svtf.VTFFlags.NO_MIP, t.flags)
        self.assertIn(svtf.VTFFlags.CLAMP_S, t.flags)
        self.assertIn(svtf.VTFFlags.CLAMP_T, t.flags)
        # alpha -> DXT5
        alpha = Image.new("RGBA", (64, 64), (10, 20, 30, 255))
        alpha.putpixel((0, 0), (0, 0, 0, 0))
        _, info2 = studio.encode_vtf(alpha, target_path="materials/models/x.vtf")
        self.assertEqual(info2["format"], "DXT5")
        # UI/vgui -> BGRA8888 lossless
        _, info3 = studio.encode_vtf(img, target_path="materials/vgui/foo.vtf", version="7.2")
        self.assertEqual(info3["format"], "BGRA8888")
        self.assertEqual(info3["version"], "7.2")
        # explicit override + stretch size
        _, info4 = studio.encode_vtf(
            img, fmt="DXT5", target_path="materials/vgui/foo.vtf",
            fit_mode=studio.FIT_MODES[2], target_w=64, target_h=64,
        )
        self.assertEqual(info4["format"], "DXT5")
        self.assertEqual((info4["width"], info4["height"]), (64, 64))
        # flashlight black border
        bordered = studio.add_black_border(Image.new("RGBA", (64, 64), (255, 255, 255, 255)), 8)
        self.assertEqual(bordered.getpixel((0, 0))[:3], (0, 0, 0))
        self.assertEqual(bordered.getpixel((32, 32))[:3], (255, 255, 255))

    def test_audio_conversion_and_warning(self):
        src = make_wav(0.5, 22050, 2)
        ref = make_wav(1.0, 44100, 1)
        wav, res = studio.convert_audio_to_wav(src, "test.wav", reference_wav=ref)
        self.assertTrue(wav.startswith(b"RIFF"))
        info = res["info"]
        self.assertEqual(info["sample_rate"], 44100)
        self.assertEqual(info["channels"], 1)  # aligned to reference
        self.assertEqual(info["bits"], 16)
        self.assertAlmostEqual(info["duration"], 0.5, delta=0.05)
        self.assertIn("时长与原版相差", res["warning"])
        self.assertIn("snd_rebuildaudiocache", res["warning"])

    def test_vmt_tweaks(self):
        src = '"LightmappedGeneric"\n{\n\t"$basetexture" "vgui/bg"\n\t"$envmap" "env_cubemap"\n}\n'
        out = studio.tweak_vmt(src, selfillum=True, color2="1 0.8 0.8", no_phong=True, remove_envmap=True)
        self.assertIn('"$selfillum" "1"', out)
        self.assertIn('"$color2" "1 0.8 0.8"', out)
        self.assertIn('"$phong" "0"', out)
        self.assertNotIn("$envmap", out)
        self.assertIn('"$basetexture" "vgui/bg"', out)

    def test_package_addon_vpk(self):
        with tempfile.TemporaryDirectory() as td:
            img = Image.new("RGB", (128, 64), (50, 100, 150))
            vtf, _ = studio.encode_vtf(img, target_path="materials/effects/flashlight001.vtf")
            out = studio.make_texture_addon(
                Path(td) / "mod.vpk", title="My Tex", author="me",
                description="desc", category="制作/贴图",
                target_path="materials/effects/flashlight001.vtf",
                vtf_bytes=vtf, cover_img=img,
            )
            v = VPK(out)
            self.assertIn("materials/effects/flashlight001.vtf", v.list_paths())
            self.assertIn("addoninfo.txt", v.list_paths())
            self.assertIn("addonimage.jpg", v.list_paths())
            txt = v.read_metadata_text("addoninfo.txt")
            self.assertIn("My Tex", txt)
            self.assertEqual(v.read("materials/effects/flashlight001.vtf"), vtf)


class TestVanillaCoverage(unittest.TestCase):
    def make_game(self):
        td = tempfile.TemporaryDirectory()
        root = Path(td.name)
        game = root / "left4dead2"
        (game / "media").mkdir(parents=True)
        (game / "sound" / "player").mkdir(parents=True)
        (game / "gameinfo.txt").write_text("game", encoding="utf-8")
        # base vs update priority
        write_vpk(str(game / "pak01_dir.vpk"), {
            "models/survivors/survivor_namvet.mdl": b"BASE",
            "materials/effects/flashlight001.vtf": b"BASEVTF",
            "sound/player/survivor/voice/namvet/a.wav": b"VPKSOUND",
        })
        write_vpk(str(root / "update" / "pak01_dir.vpk"), {
            "models/survivors/survivor_namvet.mdl": b"UPDATE",
        })
        (root / "update").mkdir(exist_ok=True)
        # loose overrides VPK sound and media exists loose
        (game / "sound" / "player" / "survivor" / "voice" / "namvet").mkdir(parents=True)
        (game / "sound" / "player" / "survivor" / "voice" / "namvet" / "a.wav").write_bytes(b"RIFFLOOSE")
        (game / "media" / "l4d2_intro.bik").write_bytes(b"BIK")
        return td, root, game

    def test_vanilla_priority_cache_and_extract(self):
        td, root, game = self.make_game()
        try:
            cache = root / "vanilla.json"
            vi = VanillaIndex.load_or_build(game, cache, force=True)
            self.assertEqual(vi.read("models/survivors/survivor_namvet.mdl"), b"UPDATE")
            self.assertEqual(vi.info("models/survivors/survivor_namvet.mdl")["source"], "update")
            self.assertEqual(vi.read("materials/effects/flashlight001.vtf"), b"BASEVTF")
            self.assertEqual(vi.read("sound/player/survivor/voice/namvet/a.wav"), b"RIFFLOOSE")
            self.assertEqual(vi.info("sound/player/survivor/voice/namvet/a.wav")["source"], "sound/")
            self.assertEqual(vi.read("media/l4d2_intro.bik"), b"BIK")
            self.assertIn("media/l4d2_intro.bik", vi.keys())
            # cache reload
            vi2 = VanillaIndex.load_or_build(game, cache)
            self.assertEqual(len(vi2), len(vi))
            self.assertTrue(vi2._loaded_from_cache)
            self.assertEqual(vi2.read("models/survivors/survivor_namvet.mdl"), b"UPDATE")
        finally:
            td.cleanup()

    def test_coverage_catalog_and_file_stats(self):
        td, root, game = self.make_game()
        try:
            data = root / "data"
            mgr = ModManager(data_dir=data)
            mgr.config.set_game_root(str(game))
            pack = root / "pack"
            write_vpk(str(pack / "mod.vpk"), {
                "addoninfo.txt": b'"AddonInfo" { addonTitle "Cover" }',
                "models/survivors/survivor_namvet.mdl": b"NEWMODEL",
                "sound/player/survivor/voice/namvet/a.wav": b"NEWSOUND",
                "custom/new_asset.txt": b"NEW",
            })
            mgr.repo.import_addons([pack / "mod.vpk"])
            mgr.refresh()
            item = next(iter(mgr.items.values()))
            mgr.enable(item.id)
            vi = VanillaIndex.load_or_build(game, data / "vanilla.json", force=True)
            cat = coverage.load_catalog()
            self.assertGreaterEqual(len(cat["items"]), 70)
            self.assertIn("生还者", cat["groups"])
            self.assertTrue(cat["templates"])
            ana = coverage.CoverageAnalyzer(mgr, vi, catalog=cat)
            res = ana.analyze()
            bill = next(it for it in res["items"] if it["id"] == "survivor_bill")
            self.assertTrue(bill["slots"]["模型"]["covered"])
            self.assertIn("Cover", bill["slots"]["模型"]["winner"])
            self.assertTrue(bill["slots"]["语音"]["covered"])
            self.assertFalse(bill["slots"]["头像/HUD"]["covered"])
            self.assertFalse(bill["slots"]["第一人称手臂"]["covered"])
            f = res["files"]
            self.assertEqual(f["exact_cover"], 2)
            self.assertGreaterEqual(f["mod_new"], 1)
            self.assertIn("custom/new_asset.txt", f["mod_new_paths"])
            hits = ana.find_repo_mods_for_pattern("models/survivors/survivor_namvet.mdl")
            self.assertEqual(len(hits), 1)
            # second mod covering same slot -> conflict orange
            write_vpk(str(pack / "mod2.vpk"), {
                "models/survivors/survivor_namvet.mdl": b"OTHER",
            })
            mgr.repo.import_addons([pack / "mod2.vpk"])
            mgr.refresh()
            item2 = next(i for i in mgr.items.values() if i.id != item.id)
            mgr.enable(item2.id)
            res2 = ana.analyze()
            bill2 = next(it for it in res2["items"] if it["id"] == "survivor_bill")
            self.assertTrue(bill2["slots"]["模型"]["conflict"])
        finally:
            td.cleanup()

    def test_real_game_vanilla_if_available(self):
        game = Path("/mnt/d/steam/steamapps/common/Left 4 Dead 2/left4dead2")
        if not game.is_dir():
            self.skipTest("real game not available")
        with tempfile.TemporaryDirectory() as td:
            vi = VanillaIndex.load_or_build(game, Path(td) / "v.json")
            self.assertGreater(len(vi), 40000)
            vtf = vi.read("materials/effects/flashlight001.vtf")
            self.assertTrue(vtf.startswith(b"VTF\x00"))
            wav = vi.read("sound/items/flashlight1.wav")
            self.assertTrue(wav.startswith(b"RIFF"))
            # multi-part VPK entry with preload bytes -> verify CRC
            checked = False
            for sid, src in enumerate(vi.sources):
                if src["kind"] != "vpk":
                    continue
                vpk = vi._get_vpk(sid)
                for e in vpk.entries:
                    if e.preload_bytes > 0 and e.archive_index != 0x7FFF:
                        data = vpk.read_entry(e)
                        self.assertEqual(e.size, len(data))
                        self.assertEqual(zlib.crc32(data) & 0xFFFFFFFF, e.crc)
                        checked = True
                        break
                if checked:
                    break
            self.assertTrue(checked)


if __name__ == "__main__":
    unittest.main(verbosity=2)
