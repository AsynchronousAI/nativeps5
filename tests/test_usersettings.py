#!/usr/bin/env python3
"""Tests for scripts/nps5lib/usersettings.py and its use by `nps5 run` (game.tsv `usersettings` rows). Synthetic files only."""
import importlib.util, io, os, sys, tempfile, unittest
from contextlib import redirect_stderr
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, "..", *rel))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m


us = _load("nps5_usersettings", ("scripts", "nps5lib", "usersettings.py"))
run = _load("nps5run_us", ("scripts", "nps5lib", "run.py"))
game = _load("game_us", ("games", "game.py"))

KV = [("sg.ShadowQuality", "0"), ("sg.TextureQuality", "0")]
ROW = ["saved/cfg/settings.ini", "Groups", "sg.ShadowQuality=0 sg.TextureQuality=0", "fixture"]
GAME = """title_id\tPPSA00001
name\tFixture
build\t01.001\teboot=0123456789abcdef
package\t01.001
gpu\tkyty
canonical_lineage\tlin1
"""


class Ensure(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.f = os.path.join(self.d, "a", "b", "settings.ini")

    def write(self, text):
        os.makedirs(os.path.dirname(self.f), exist_ok=True); open(self.f, "w", newline="").write(text)

    def read(self):
        return open(self.f, newline="").read()

    def test_absent_file_is_created_with_section_and_keys(self):
        r = us.ensure(self.f, "Groups", KV)
        self.assertEqual(r["state"], "created"); self.assertIsNone(r["backup"])
        self.assertEqual(self.read(), "[Groups]\nsg.ShadowQuality=0\nsg.TextureQuality=0\n")
        self.assertFalse(os.path.exists(self.f + us.BACKUP_SUFFIX))

    def test_other_keys_and_sections_kept_and_backup_made(self):
        orig = ";META=1\n[Other]\nResX=3840\nFoo=bar\n\n[Groups]\nsg.EffectsQuality=2\n\n[Tail]\nZ=1\n"
        self.write(orig)
        r = us.ensure(self.f, "Groups", KV)
        self.assertEqual(r["state"], "edited"); self.assertEqual(r["added"], ["sg.ShadowQuality", "sg.TextureQuality"])
        self.assertEqual(self.read(), ";META=1\n[Other]\nResX=3840\nFoo=bar\n\n[Groups]\nsg.EffectsQuality=2\nsg.ShadowQuality=0\n"
                                      "sg.TextureQuality=0\n\n[Tail]\nZ=1\n")
        self.assertEqual(open(self.f + us.BACKUP_SUFFIX).read(), orig)

    def test_player_values_are_never_changed(self):
        self.write("[groups]\nSG.SHADOWQUALITY=3\nsg.TextureQuality = 2\n")
        r = us.ensure(self.f, "Groups", KV)
        self.assertEqual(r["state"], "unchanged"); self.assertEqual(r["added"], [])
        self.assertEqual(r["kept"], [("sg.ShadowQuality", "3"), ("sg.TextureQuality", "2")])
        self.assertEqual(self.read(), "[groups]\nSG.SHADOWQUALITY=3\nsg.TextureQuality = 2\n")
        self.assertFalse(os.path.exists(self.f + us.BACKUP_SUFFIX))   # nothing written, nothing backed up

    def test_partly_set_adds_only_the_absent_key(self):
        self.write("[Groups]\nsg.ShadowQuality=3\n")
        r = us.ensure(self.f, "Groups", KV)
        self.assertEqual(r["added"], ["sg.TextureQuality"]); self.assertEqual(r["kept"], [("sg.ShadowQuality", "3")])
        self.assertEqual(self.read(), "[Groups]\nsg.ShadowQuality=3\nsg.TextureQuality=0\n")

    def test_missing_section_is_appended(self):
        self.write("[Other]\nA=1")
        us.ensure(self.f, "Groups", KV)
        self.assertEqual(self.read(), "[Other]\nA=1\n\n[Groups]\nsg.ShadowQuality=0\nsg.TextureQuality=0\n")

    def test_key_in_another_section_does_not_count(self):
        self.write("[Other]\nsg.ShadowQuality=3\n")
        self.assertEqual(us.ensure(self.f, "Groups", KV)["added"], ["sg.ShadowQuality", "sg.TextureQuality"])

    def test_crlf_and_first_backup_kept(self):
        self.write("[Groups]\r\nX=1\r\n")
        open(self.f + us.BACKUP_SUFFIX, "w").write("first original")
        us.ensure(self.f, "Groups", KV)
        self.assertEqual(self.read(), "[Groups]\r\nX=1\r\nsg.ShadowQuality=0\r\nsg.TextureQuality=0\r\n")
        self.assertEqual(open(self.f + us.BACKUP_SUFFIX).read(), "first original")

    def test_second_run_changes_nothing(self):
        us.ensure(self.f, "Groups", KV); first = self.read()
        self.assertEqual(us.ensure(self.f, "Groups", KV)["state"], "unchanged"); self.assertEqual(self.read(), first)


class Encodings(unittest.TestCase):
    """revfix 2026-12-03: an engine may keep its settings file as UTF-16 (with a byte-order mark). The file must stay in its own
    encoding when keys are added, and a file whose encoding cannot be told (NUL bytes, no mark) is never touched."""
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.f = os.path.join(self.d, "settings.ini")

    def put(self, data):
        open(self.f, "wb").write(data)

    def get(self):
        return open(self.f, "rb").read()

    def test_utf16le_with_mark_stays_utf16le(self):
        orig = b"\xff\xfe" + "[Other]\r\nName=José\r\n[Groups]\r\nsg.ShadowQuality=3\r\n".encode("utf-16-le")
        self.put(orig)
        r = us.ensure(self.f, "Groups", KV)
        self.assertEqual(r["state"], "edited"); self.assertEqual(r["added"], ["sg.TextureQuality"])
        self.assertEqual(r["kept"], [("sg.ShadowQuality", "3")])
        self.assertEqual(self.get(), b"\xff\xfe" + "[Other]\r\nName=José\r\n[Groups]\r\nsg.ShadowQuality=3\r\nsg.TextureQuality=0\r\n"
                         .encode("utf-16-le"))
        self.assertEqual(open(self.f + us.BACKUP_SUFFIX, "rb").read(), orig)

    def test_utf16be_with_mark_stays_utf16be(self):
        self.put(b"\xfe\xff" + "[Groups]\nX=1\n".encode("utf-16-be"))
        us.ensure(self.f, "Groups", KV)
        self.assertEqual(self.get(), b"\xfe\xff" + "[Groups]\nX=1\nsg.ShadowQuality=0\nsg.TextureQuality=0\n".encode("utf-16-be"))

    def test_utf16_player_values_seen(self):
        self.put(b"\xff\xfe" + "[Groups]\nsg.ShadowQuality=2\nsg.TextureQuality=1\n".encode("utf-16-le"))
        before = self.get()
        self.assertEqual(us.ensure(self.f, "Groups", KV)["state"], "unchanged")
        self.assertEqual(self.get(), before)

    def test_unknown_encoding_is_not_touched(self):
        orig = "[Groups]\nX=1\n".encode("utf-16-le")              # no byte-order mark: NUL bytes, encoding unknown
        self.put(orig)
        lines = us.apply([(self.f, "Groups", KV, "")])
        self.assertTrue(lines[0].startswith("WARNING: usersettings:"), lines)
        self.assertEqual(self.get(), orig)
        self.assertFalse(os.path.exists(self.f + us.BACKUP_SUFFIX))


class Rows(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(us.parse_row(ROW), ("saved/cfg/settings.ini", "Groups", KV, "fixture"))

    def test_bad_rows(self):
        for cols in (["/abs/x.ini", "G", "a=1"], ["a/../x.ini", "G", "a=1"], ["x.ini", "G[", "a=1"], ["x.ini", "G", "a"],
                     ["x.ini", "G", "a=1 A=2"], ["x.ini", "G", "a=b=c"], ["x.ini", "G", ""], ["x.ini", "G"]):
            with self.assertRaises(ValueError, msg=cols):
                us.parse_row(cols)

    def test_plan_needs_download0_and_honours_opt_out(self):
        rows = [us.parse_row(ROW)]
        t, w = us.plan_rows(rows, {"NPS5_USERDATA_DIR": "/ud"}, {})
        self.assertEqual(t[0][0], "/ud/download0/saved/cfg/settings.ini"); self.assertEqual(w, [])
        t, w = us.plan_rows(rows, {}, {})
        self.assertEqual(t, []); self.assertIn("no /download0", w[0])
        for env, environ in (({"NPS5_USERDATA_DIR": "/ud", us.OFF_WORD: "0"}, {}), ({"NPS5_USERDATA_DIR": "/ud"}, {us.OFF_WORD: "0"})):
            t, w = us.plan_rows(rows, env, environ)
            self.assertEqual(t, []); self.assertIn("off", w[0])
        self.assertEqual(us.plan_rows([], {"NPS5_USERDATA_DIR": "/ud"}, {}), ([], []))

    def test_apply_reports_and_never_raises(self):
        d = tempfile.mkdtemp(); blocker = os.path.join(d, "file"); open(blocker, "w").write("x")
        lines = us.apply([(os.path.join(blocker, "sub", "s.ini"), "G", KV, "")])
        self.assertTrue(lines[0].startswith("WARNING: usersettings:"), lines)
        f = os.path.join(d, "ok", "s.ini")
        self.assertIn("created, added sg.ShadowQuality sg.TextureQuality", us.apply([(f, "G", KV, "")])[0])


class Compose(unittest.TestCase):
    """Through run.compose: the row reaches the plan only with a /download0 folder; a title without rows is unchanged."""
    def setUp(self):
        self.d = tempfile.mkdtemp()
        gd = os.path.join(self.d, "games", "PPSA00001"); os.makedirs(gd); os.makedirs(os.path.join(self.d, "titles"))
        self.gd = gd
        self.env = dict(NPS5_GAMES_DIR=os.path.join(self.d, "games"), NPS5_SCRATCH=os.path.join(self.d, "s"), NPS5_PUBLIC_DIR=self.d,
                        NPS5_SELF_MEM_LIMIT_MB="18944", NPS5_KK_ICD="/kk/icd.json", NPS5_ANYPS5_BUILD="/any/build-arm64",
                        NPS5_KYTY_DIR="/kyty", NPS5_BREW_PREFIX="/brew")

    def plan(self, game_tsv, argv, env=None):
        open(os.path.join(self.gd, "game.tsv"), "w").write(game_tsv)
        return run.compose(*run.parse_args(["PPSA00001"] + argv), dict(self.env, **(env or {})))

    def test_row_with_save_targets_the_save_download0(self):
        p = self.plan(GAME + "usersettings\t" + "\t".join(ROW) + "\n", ["--save", "sv"])
        self.assertEqual(p.usersettings[0][0], os.path.join(self.d, "s", "userdata", "PPSA00001", "sv", "download0", "saved", "cfg", "settings.ini"))
        self.assertIn("usersettings:", run.dry_run_text(p))
        self.assertFalse(os.path.exists(p.usersettings[0][0]))        # compose writes nothing; execute does

    def test_row_without_userdata_warns_and_plans_nothing(self):
        p = self.plan(GAME + "usersettings\t" + "\t".join(ROW) + "\n", [])
        self.assertEqual(p.usersettings, []); self.assertTrue([w for w in p.warnings if "no /download0" in w])

    def test_opt_out_word(self):
        p = self.plan(GAME + "usersettings\t" + "\t".join(ROW) + "\n", ["--save", "sv", "--env", "NPS5_USERSETTINGS=0"])
        self.assertEqual(p.usersettings, [])

    def test_title_without_row_is_unchanged(self):
        p = self.plan(GAME, ["--save", "sv"])
        self.assertEqual(p.usersettings, []); self.assertFalse([w for w in p.warnings if "usersettings" in w])
        self.assertNotIn("usersettings", run.dry_run_text(p))


class ShippedProfiles(unittest.TestCase):
    def test_saros_row_and_no_other_title(self):
        for tid in sorted(os.listdir(game.REPO + "/games")):
            if not os.path.isfile(os.path.join(game.REPO, "games", tid, "game.tsv")): continue
            p = game.Profile(os.path.join(game.REPO, "games", tid))
            rows = p.get("usersettings")
            if tid != "PPSA07631":
                self.assertEqual(rows, [], tid); continue
            self.assertEqual(len(rows), 1)
            path, section, kv, _ = us.parse_row(rows[0])
            self.assertEqual((path, section), ("guest/saved/ps5/gameusersettings.ini", "ScalabilityGroups"))
            self.assertEqual(len(kv), 12); self.assertTrue(all(k.startswith("sg.") and v == "0" for k, v in kv))


if __name__ == "__main__":
    unittest.main()
