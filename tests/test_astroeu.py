#!/usr/bin/env python3
"""ASTRO BOT EU (PPSA21567, 01.019 from the USER's package) profile, started from PPSA21564 (01.007) on 2026-12-01.
Checks the real profile files: title-generic rows carried over unchanged, nothing tied to the 01.007 binary or to level
files that changed in 01.019 is active. Profiles only (no game data is read)."""
import importlib.util, os, sys, unittest
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("game", os.path.join(HERE, "..", "games", "game.py"))
game = importlib.util.module_from_spec(spec); spec.loader.exec_module(game)
EU, JP = "PPSA21567", "PPSA21564"
# level-file sha256 prefixes of 01.019 (box 3, hashes only): two Sky Garden files unchanged since 01.007, and the two files that
# changed (the Apes level, the third Sky Garden file) whose rows were re-derived on 01.019
EU_SRC_OK = ("3819560bb4b3b6a5", "b2d5f51399aa8c0c", "b9e4fc7ba22ff4de", "f844e2822fb48760")
JP_ONLY_SRC = ("717419584dc68f62", "6ef47d87f9abca7e")      # 01.007 files that changed in 01.019: never in this profile


def prof(tid):
    return game.Profile(os.path.join(game.REPO, "games", tid))


def env(tid, gpu="kyty"):
    return {k: v for k, v, _ in game.compose_env(prof(tid), gpu=gpu)}


class AstroEUProfile(unittest.TestCase):
    def test_validates(self):
        errs, warns = game.check_profile(prof(EU), game.load_schema())[:2]
        self.assertEqual(errs, []); self.assertEqual(warns, [])

    def test_identity_and_build(self):
        p = prof(EU)
        self.assertEqual(p.one("title_id"), EU)
        self.assertEqual([r[0] for r in p.get("build")], ["01.019"])
        self.assertEqual([r[0] for r in p.get("lineage")], ["eu_base"])
        self.assertEqual(p.one("canonical_lineage"), "eu_base")
        self.assertIsNone(p.one("patches_default"))
        self.assertFalse(os.path.exists(os.path.join(p.dir if hasattr(p, "dir") else os.path.join(game.REPO, "games", EU), "patches.py")))
        self.assertEqual(p.one("stage"), "S3")

    def test_shader_list_is_the_0119_harvest(self):
        # the shipped list is the 01.019 one (title + version stamped in the zstd list header's info), with its .verified
        d = os.path.join(game.REPO, "games", EU)
        lst, ver = os.path.join(d, "pipelines.kyplst"), os.path.join(d, "pipelines.kyplst.verified")
        self.assertTrue(os.path.isfile(lst) and os.path.isfile(ver))
        jp = os.path.join(game.REPO, "games", JP, "pipelines.kyplst")
        if os.path.isfile(jp):
            self.assertNotEqual(open(lst, "rb").read(), open(jp, "rb").read())   # never the 01.007 list

    def test_env_is_this_title(self):
        for gpu in ("kyty", "anyps5"):
            e = env(EU, gpu)
            self.assertEqual(e["NPS5_TITLE_ID"], EU)
            for k, v in e.items():
                self.assertNotIn(JP, v, (gpu, k))
        e = env(EU)
        self.assertEqual(e["NPS5_FRAMERATE_BLOCK"], "0x93f0040")   # 01.019 block; the 01.007 address must not leak
        self.assertEqual(e["KK_METAL_CACHE_ID"], "com.nativeps5.kyty." + EU)
        self.assertEqual(e["ASTROHYBRID_CACHE_TITLE_ID"], EU)

    def test_generic_env_rows_carried_over(self):
        def rows(tid):
            return {(r[0], r[1] if len(r) > 1 else "-") for r in prof(tid).get("env") if JP not in r[0] and EU not in r[0]}
        self.assertEqual(rows(JP), rows(EU))
        self.assertEqual(prof(JP).get("env_forbidden"), prof(EU).get("env_forbidden"))

    def test_no_rows_of_changed_level_files(self):
        p = prof(EU)
        rows = p.get("scenery") + p.get("levelfix")
        self.assertTrue(p.get("scenery"))
        for r in rows:
            src = [c for c in r if c.startswith("src=")][0][4:]
            self.assertTrue(src.startswith(EU_SRC_OK), r[:3]); self.assertFalse(src.startswith(JP_ONLY_SRC), r[:3])
        fb = p.get("framerate_block")
        self.assertEqual(len(fb), 1); self.assertIn("build=01.019", " ".join(fb[0]))

    def test_scenery_rows_cover_the_same_levels_files_and_keys_as_0107(self):
        # re-derived rows keep every (level, category, file, keys) of 01.007; only src= is the 01.019 file
        key = lambda r: tuple(c for c in r if not c.startswith("src="))
        self.assertEqual(sorted(map(key, prof(JP).get("scenery"))), sorted(map(key, prof(EU).get("scenery"))))
        self.assertEqual(len(prof(JP).get("scenery")), len(prof(EU).get("scenery")))

    def test_level_fix_row_is_the_0119_file(self):
        lf = prof(EU).get("levelfix")
        self.assertEqual(len(lf), 1)
        self.assertIn("src=b9e4fc7ba22ff4deb5afdf2d20bb65d6bb1a9439a9969ebf31f0bbc266190ce7", lf[0])
        self.assertEqual([c for c in lf[0] if not c.startswith("src=")], [c for c in prof(JP).get("levelfix")[0] if not c.startswith("src=")])


if __name__ == "__main__":
    unittest.main()
