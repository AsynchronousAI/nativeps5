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

    def test_metal_lists_follow_the_01007_lists(self):
        # 01.019 carries EVERY 01.007 row of every GPU class (rows are found by key: a row on byte-identical guest code matches as
        # it does in 01.007, a row on recompiled guest code never matches). aeushaders2 (2026-12-01) ADDS rows of its own: texts
        # regenerated from the recompiled 01.019 guest programs and validated on box 3: GPU class g17 rows timed FASTER there, g16 rows
        # (USER 2026-12-01) on the same or the old g16 row's emitter mode, matched but untimed (`m4-matched-untimed`); evidence starts `eu19`. A 01.007 row change (a dropped failing row) must still reach this profile: every 01.007 row
        # line, guest line and deny line is in the 01.019 file, and every 01.019-only row is such an eu19 row.
        names = ("metal-shaders.tsv", "metal-shaders.tsv.verified", "metal-gfx-pairs.tsv", "metal-gfx-pairs.tsv.verified",
                 "metal-guests.tsv", "metal-expected.tsv", "metal-digests.tsv", "fast-math-deny.txt", "keyguard-account.tsv")
        # review 2026-12-01: a Metal key file added to (or removed from) one profile only escaped the fixed name list above
        def keyfiles(gid):
            return {f for f in os.listdir(os.path.join(game.REPO, "games", gid))
                    if f.startswith(("metal-", "keyguard", "fast-math")) and not f.endswith((".bak", "~"))}
        self.assertEqual(keyfiles(EU), keyfiles(JP))
        self.assertLessEqual(set(names), keyfiles(JP))

        def lines(gid, f, pred):
            return [l for l in open(os.path.join(game.REPO, "games", gid, f)).read().split("\n") if pred(l)]
        data = lambda l: l and not l.startswith(("#", "format\t", "title\t", "emitter\t"))
        for f in ("metal-gfx-pairs.tsv", "metal-shaders.tsv"):
            jp, eu = lines(JP, f, data), lines(EU, f, data)
            self.assertLessEqual(set(jp), set(eu), f)
            for l in sorted(set(eu) - set(jp)):
                c = l.split("\t")
                self.assertTrue(c[-6].startswith("eu19"), (f, l[:60]))
                if c[-4] == "g17":       # timed on box 3 (M5): FASTER only
                    self.assertEqual(c[-2], "faster", (f, l[:60]))
                    self.assertNotIn("m4-matched-untimed", c[-6], (f, l[:60]))
                else:                    # USER 2026-12-01: g16 rows ship matched but untimed (M4 check pending), never as a timing claim
                    self.assertEqual(c[-4], "g16", (f, l[:60]))
                    self.assertIn("m4-matched-untimed", c[-6].split(","), (f, l[:60]))
                    self.assertEqual((c[-2], c[-1]), ("shipped", "-"), (f, l[:60]))
        for f in ("metal-guests.tsv", "fast-math-deny.txt"):
            self.assertLessEqual(set(lines(JP, f, data)), set(lines(EU, f, data)), f)
        for f in ("metal-digests.tsv",):
            self.assertEqual(open(os.path.join(game.REPO, "games", JP, f), "rb").read(),
                             open(os.path.join(game.REPO, "games", EU, f), "rb").read(), f)

    def test_01019_rows_have_guests_and_deny(self):
        # every 01.019-only row names guest hashes in metal-guests.tsv; fragment and compute guests are fast-math denied (ovguard invariant)
        def read(gid, f):
            return open(os.path.join(game.REPO, "games", gid, f)).read().split("\n")
        jp = set(read(JP, "metal-gfx-pairs.tsv")) | set(read(JP, "metal-shaders.tsv"))
        guests = {}
        for l in read(EU, "metal-guests.tsv"):
            c = l.split("\t")
            if len(c) == 3 and c[0] in ("cs", "vs", "fs"):
                guests[(c[0], c[1])] = c[2]
        deny = {l.split()[0] for l in read(EU, "fast-math-deny.txt") if l and not l.startswith("#")}
        for l in read(EU, "metal-gfx-pairs.tsv"):
            if l.startswith("gfx\t") and l not in jp:
                c = l.split("\t")
                self.assertIn(("vs", c[5]), guests, l[:60])
                if c[3] != "-":                      # the fragment stage keeps exact math (the vertex stage only under the vertex rule)
                    self.assertIn(("fs", c[6]), guests, l[:60])
                    self.assertIn(guests[("fs", c[6])], deny, l[:60])
        for l in read(EU, "metal-shaders.tsv"):
            c = l.split("\t")
            if len(c) > 6 and len(c[0]) == 32 and l not in jp:
                self.assertIn(("cs", c[2]), guests, l[:60])
                self.assertIn(guests[("cs", c[2])], deny, l[:60])

    def test_01019_compute_deny_is_shipped_only(self):
        # aeucompute2 (USER 2026-12-01): a denied guest also loses fast math for KosmicKrisp's own kernel, so the aeucompute2 deny entries (the
        # section after its marker line) are exactly guests of shipped rows (keying may deny more, the final list may not). g16 compute rows of aeucompute2 are
        # the base text (the mode the 01.007 M4 verdict timed), one text per (key, class).
        def read(gid, f):
            return open(os.path.join(game.REPO, "games", gid, f)).read().split("\n")
        deny = lambda gid: {l.split()[0] for l in read(gid, "fast-math-deny.txt") if l and not l.startswith("#")}
        guests = {}
        for l in read(EU, "metal-guests.tsv"):
            c = l.split("\t")
            if len(c) == 3 and c[0] in ("cs", "vs", "fs"):
                guests.setdefault(c[2], set()).add((c[0], c[1]))
        rowkeys, seen = set(), {}
        for l in read(EU, "metal-shaders.tsv"):
            c = l.split("\t")
            if len(c) > 6 and len(c[0]) == 32:
                rowkeys.add(("cs", c[2]))
                self.assertEqual(seen.setdefault((c[2], c[7]), c[3]), c[3], l[:60])
                if "eu19-aeuc2" in c[5] and c[7] == "g16":
                    self.assertEqual(c[6], "base", l[:60])
        for l in read(EU, "metal-gfx-pairs.tsv"):
            c = l.split("\t")
            if l.startswith("gfx\t") and len(c) > 6:
                rowkeys.update({("vs", c[5]), ("fs", c[6])})
        lines = read(EU, "fast-math-deny.txt")
        mark = next(i for i, l in enumerate(lines) if l.startswith("# aeucompute2"))
        mine = {l.split()[0] for l in lines[mark + 1:] if l and not l.startswith("#")}
        self.assertTrue(mine)
        self.assertFalse(mine & deny(JP))
        for g in sorted(mine):
            self.assertTrue(guests.get(g, set()) & rowkeys, "deny entry %s has no shipped 01.019 row" % g)


if __name__ == "__main__":
    unittest.main()
