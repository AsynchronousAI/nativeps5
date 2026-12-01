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
# level-file sha256 prefixes verified unchanged in 01.019 (box 3, hashes only)
EU_SRC_OK = ("3819560bb4b3b6a5", "b2d5f51399aa8c0c")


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
        self.assertFalse(os.path.exists(os.path.join(game.REPO, "games", EU, "pipelines.kyplst")))   # 01.007 list: replaced after the 01.019 harvest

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
        self.assertEqual(p.get("levelfix"), [])
        sc = p.get("scenery")
        self.assertTrue(sc)
        for r in sc:
            src = [c for c in r if c.startswith("src=")][0][4:]
            self.assertTrue(src.startswith(EU_SRC_OK), r[:3])
        fb = p.get("framerate_block")
        self.assertEqual(len(fb), 1); self.assertIn("build=01.019", " ".join(fb[0]))

    def test_metal_lists_are_the_01007_lists(self):
        # 01.019 has no validated rows of its own yet (2026-12-01): its Metal key files are byte copies of the 01.007 ones.
        # A row whose guest shader was recompiled in 01.019 never matches there (rows are found by key); a row with unchanged
        # guest code matches as it does in 01.007. A 01.007 list change (a dropped failing row) must reach this profile too.
        names = ("metal-shaders.tsv", "metal-shaders.tsv.verified", "metal-gfx-pairs.tsv", "metal-gfx-pairs.tsv.verified",
                 "metal-guests.tsv", "metal-expected.tsv", "metal-digests.tsv", "fast-math-deny.txt", "keyguard-account.tsv")
        # review 2026-12-01: a Metal key file added to (or removed from) one profile only escaped the fixed name list above
        def keyfiles(gid):
            return {f for f in os.listdir(os.path.join(game.REPO, "games", gid))
                    if f.startswith(("metal-", "keyguard", "fast-math")) and not f.endswith((".bak", "~"))}
        self.assertEqual(keyfiles(EU), keyfiles(JP))
        self.assertLessEqual(set(names), keyfiles(JP))
        for f in sorted(keyfiles(JP)):
            a = open(os.path.join(game.REPO, "games", JP, f), "rb").read()
            b = open(os.path.join(game.REPO, "games", EU, f), "rb").read()
            self.assertEqual(a, b, f)


if __name__ == "__main__":
    unittest.main()
