#!/usr/bin/env python3
"""Every shipped games/*/pipelines.kyplst must be free of dirty compute input-info bytes (kyplst.py check), the 2026-11-30 ASTRO
regression (junk indirect/async bytes -> the prepare built keys the game never dispatches -> live compiles).

KNOWN_DIRTY is the explicit, temporary exemption: SAROS (PPSA07631) is being fixed on another line. The test for it FAILS once the list
is clean, so the exemption cannot outlive its reason: remove the id from KNOWN_DIRTY when that happens (TODO(saros-kyplst-fix))."""
import glob, os, sys, unittest
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, os.path.join(ROOT, "scripts", "nps5lib"))
import kyplst as K  # noqa: E402

KNOWN_DIRTY = {"PPSA07631"}          # TODO(saros-kyplst-fix): drop once games/PPSA07631/pipelines.kyplst passes `kyplst.py check`

HAVE_ZSTD = True
try:
    K._unzstd(K._zstd(b"probe" * 10))
except (OSError, K.FormatError):
    HAVE_ZSTD = False


@unittest.skipUnless(HAVE_ZSTD, "needs Python 3.14 or the zstd tool")
class Shipped(unittest.TestCase):
    def test_lists_are_clean(self):
        lists = sorted(glob.glob(os.path.join(ROOT, "games", "*", "pipelines.kyplst")))
        self.assertTrue(lists)
        for path in lists:
            gid = os.path.basename(os.path.dirname(path))
            st = K.check(path)
            if gid in KNOWN_DIRTY:
                self.assertTrue(st["repaired"], "%s is clean now: remove it from KNOWN_DIRTY (the SAROS fix landed)" % gid)
                continue
            self.assertEqual(st["repaired"], 0, "%s: %d compute entries with dirty padding; run: python3 -I scripts/nps5lib/kyplst.py fix LIST OUT" % (gid, st["repaired"]))
            self.assertEqual(st["unknown_layout"], 0, "%s: compute input info of an unknown layout" % gid)


if __name__ == "__main__":
    unittest.main()
