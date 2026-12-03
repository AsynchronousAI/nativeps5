#!/usr/bin/env python3
"""Synthetic tests for scripts/nps5lib/pkgsource.py (folder or package source of APP0) and its use in `nps5 run`. No game data, no title run."""
import importlib.util, json, os, shutil, stat, sys, tempfile, unittest
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(HERE, "..", "scripts", "nps5lib")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m


ps = _load("nps5_pkgsource_t", os.path.join(LIB, "pkgsource.py"))
run = _load("nps5run_pkg_t", os.path.join(LIB, "run.py"))

GAME = "title_id\tPPSA00001\nname\tFixture\nbuild\t01.001\teboot=0123456789abcdef\npackage\t01.001\ngpu\tkyty\ncanonical_lineage\tlin1\nenv\tA_ALL=1\n"


def stub(app0, rel, size=10):
    d = os.path.join(app0, rel + ps.SEG); os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "manifest.json"), "w") as f:
        json.dump({"format": "nps5pkgref/1", "total_size": size, "pkg_path": rel}, f)


def put(path, data):
    with open(path, "wb" if isinstance(data, bytes) else "w") as f:
        f.write(data)


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.pkg = os.path.join(self.d, "x.pkg"); put(self.pkg, b"\x7fCNT")
        self.helper = os.path.join(self.d, "fsd"); put(self.helper, "#!/bin/sh\n")
        os.chmod(self.helper, os.stat(self.helper).st_mode | stat.S_IXUSR)
        self.dump = os.path.join(self.d, "dump"); os.makedirs(os.path.join(self.dump, "sce_sys"))
        put(os.path.join(self.dump, "eboot.bin"), b"\x7fELF")
        self.stubs = os.path.join(self.d, "stubs"); os.makedirs(self.stubs)
        put(os.path.join(self.stubs, "eboot.bin"), b"\x7fELF")
        stub(self.stubs, "param.sfx"); stub(self.stubs, "sce_sys/keystone"); stub(self.stubs, "data/big.ucas", 1 << 40)
        self.words = {"NPS5_PKG": self.pkg, "NPS5_PKGFSD": self.helper}

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)


class Source(Base):
    def test_folder_without_words_is_unchanged(self):
        s = ps.source_of({}, self.dump)
        self.assertEqual((s["mode"], s["problems"], s["notes"]), ("dir", [], []))

    def test_stub_tree_without_words_is_refused(self):
        s = ps.source_of({"OTHER": "1"}, self.stubs)
        self.assertEqual(s["mode"], "dir"); self.assertEqual(len(s["problems"]), 1); self.assertIn("stub tree", s["problems"][0])

    def test_stub_tree_with_both_words_is_pkg(self):
        s = ps.source_of(self.words, self.stubs)
        self.assertEqual((s["mode"], s["problems"], s["notes"]), ("pkg", [], []))

    def test_one_word_alone_is_refused_either_way(self):
        for k in self.words:
            s = ps.source_of({k: self.words[k]}, self.stubs)
            self.assertEqual(s["mode"], "pkg"); self.assertEqual(len(s["problems"]), 1, s); self.assertIn("needs both", s["problems"][0])

    def test_empty_word_counts_as_absent(self):
        self.assertEqual(ps.source_of({"NPS5_PKG": "", "NPS5_PKGFSD": ""}, self.dump)["mode"], "dir")

    def test_missing_package_and_helper_not_executable(self):
        os.chmod(self.helper, 0o644)
        s = ps.source_of({"NPS5_PKG": self.pkg + ".gone", "NPS5_PKGFSD": self.helper}, self.stubs)
        self.assertEqual(len(s["problems"]), 2, s); self.assertIn("not a file", s["problems"][0]); self.assertIn("executable", s["problems"][1])

    def test_eboot_only_a_stub_is_refused(self):
        os.remove(os.path.join(self.stubs, "eboot.bin")); stub(self.stubs, "eboot.bin")
        s = ps.source_of(self.words, self.stubs)
        self.assertTrue(any("real eboot.bin" in p for p in s["problems"]), s)

    def test_cache_dir_must_be_a_folder_when_it_exists(self):
        f = os.path.join(self.d, "file"); put(f, "x")
        self.assertTrue(ps.source_of(dict(self.words, NPS5_PKG_CACHE_DIR=f), self.stubs)["problems"])
        self.assertFalse(ps.source_of(dict(self.words, NPS5_PKG_CACHE_DIR=os.path.join(self.d, "new")), self.stubs)["problems"])

    def test_words_on_an_extracted_folder_only_note(self):
        s = ps.source_of(self.words, self.dump)
        self.assertEqual((s["mode"], s["problems"]), ("pkg", [])); self.assertEqual(len(s["notes"]), 1)

    def test_stub_scan_is_shallow_and_needs_a_manifest(self):
        deep = os.path.join(self.d, "deep"); os.makedirs(deep); put(os.path.join(deep, "eboot.bin"), "x")
        stub(deep, "data/a/b/c")                                     # below the scanned folders: not seen
        os.makedirs(os.path.join(deep, "empty" + ps.SEG))            # a folder named like a stub without manifest.json: not a stub
        self.assertEqual(ps.stub_count(deep, limit=10), 0)
        stub(deep, "sce_module/libx.prx")
        self.assertEqual(ps.stub_count(deep, limit=10), 1)
        self.assertEqual(ps.stub_count(self.stubs, limit=10), 2)     # param.sfx + sce_sys/keystone (data/ is not scanned)

    def test_titles_words_order_and_skip_empty(self):
        self.assertEqual(ps.titles_words({"PKG_CACHE_DIR": "c", "PKGFSD": "h", "PKG": "p", "APP0": "a"}),
                         [("NPS5_PKG", "p"), ("NPS5_PKGFSD", "h"), ("NPS5_PKG_CACHE_DIR", "c")])
        self.assertEqual(ps.titles_words({"PKG": ""}), [])


class Compose(Base):
    """`nps5 run` planning: the titles keys become the runtime words, ENV wins, a title without them gets nothing new."""
    def setUp(self):
        super().setUp()
        gd = os.path.join(self.d, "games", "PPSA00001"); os.makedirs(gd)
        put(os.path.join(gd, "game.tsv"), GAME)
        os.makedirs(os.path.join(self.d, "titles"))
        self.env = dict(NPS5_GAMES_DIR=os.path.join(self.d, "games"), NPS5_SCRATCH=os.path.join(self.d, "s"), NPS5_PUBLIC_DIR=self.d,
                        NPS5_SELF_MEM_LIMIT_MB="18944", NPS5_KK_ICD="/kk/icd.json", NPS5_ANYPS5_BUILD="/any/build-arm64",
                        NPS5_KYTY_DIR="/kyty", NPS5_BREW_PREFIX="/brew", NPS5_RUN_SHADER_CACHE="0")

    def plan(self, text):
        put(os.path.join(self.d, "titles", "PPSA00001.env"), text)
        tid, opts = run.parse_args(["PPSA00001", "--dry-run"])
        return run.compose(tid, opts, self.env)

    def test_folder_title_has_no_package_words_or_notes(self):
        p = self.plan('APP0="%s"\nBIN=/b/native\n' % self.dump)
        self.assertNotIn("NPS5_PKG", p.env); self.assertEqual(p.source["mode"], "dir")
        self.assertFalse([w for w in p.warnings if "app0 source" in w])

    def test_titles_keys_select_the_package(self):
        p = self.plan('APP0="%s"\nBIN=/b/native\nPKG="%s"\nPKGFSD="%s"\nPKG_CACHE_DIR="%s/idx"\n' % (self.stubs, self.pkg, self.helper, self.d))
        self.assertEqual((p.env["NPS5_PKG"], p.env["NPS5_PKGFSD"], p.env["NPS5_PKG_CACHE_DIR"]), (self.pkg, self.helper, self.d + "/idx"))
        self.assertEqual(p.layers["NPS5_PKG"], "titles"); self.assertEqual(p.source["mode"], "pkg"); self.assertEqual(p.source["problems"], [])
        self.assertTrue(any(w.startswith("app0 source: package") for w in p.warnings), p.warnings)

    def test_env_words_select_the_package_as_before(self):
        p = self.plan('APP0="%s"\nBIN=/b/native\nENV="NPS5_PKG=%s NPS5_PKGFSD=%s"\n' % (self.stubs, self.pkg, self.helper))
        self.assertEqual(p.source["mode"], "pkg"); self.assertEqual(p.source["problems"], [])

    def test_env_word_wins_over_the_titles_key(self):
        p = self.plan('APP0="%s"\nBIN=/b/native\nPKG=/other.pkg\nPKGFSD="%s"\nENV="NPS5_PKG=%s"\n' % (self.stubs, self.helper, self.pkg))
        self.assertEqual(p.env["NPS5_PKG"], self.pkg)

    def test_stub_tree_without_words_is_flagged_in_the_dry_run(self):
        p = self.plan('APP0="%s"\nBIN=/b/native\n' % self.stubs)
        self.assertTrue(p.source["problems"]); self.assertTrue(any("REFUSED at start" in w for w in p.warnings), p.warnings)

    def test_unknown_titles_key_still_refused(self):
        with self.assertRaises(run.Refuse):
            self.plan("PKGX=1\n")


class FakeClient:
    """The helper's protocol over an in-memory package: {path: bytes}."""
    def __init__(self, files):
        self.files = sorted(files.items()); self.reads = []

    def list(self):
        return [(i, len(b), pth) for i, (pth, b) in enumerate(self.files)]

    def read(self, fid, off, n):
        self.reads.append((self.files[fid][0], off, n)); return self.files[fid][1][off:off + n]

    def close(self):
        pass


class Detect(Base):
    """The player names the game, not its form: a folder, a stub tree or the package file itself (by its bytes)."""
    def env(self, **kw):
        return dict(dict(NPS5_ROOT=os.path.join(self.d, "root"), PATH="/nonexistent"), **kw)

    def test_package_recognised_by_bytes_not_name(self):
        odd = os.path.join(self.d, "my game copy"); put(odd, b"\x7fFIH" + bytes(60))
        self.assertTrue(ps.is_package(odd)); self.assertTrue(ps.is_package(self.pkg))
        self.assertFalse(ps.is_package(os.path.join(self.dump, "eboot.bin")))
        fake = os.path.join(self.d, "not.pkg"); put(fake, b"PK\x03\x04"); self.assertFalse(ps.is_package(fake))
        self.assertFalse(ps.is_package(os.path.join(self.d, "missing.pkg")))

    def test_folder_is_used_as_it_is(self):
        g = ps.detect({"GAME": self.dump}, self.env(), os.path.join(self.d, "s"))
        self.assertEqual((g["kind"], g["app0"], g["words"]), ("folder", self.dump, []))
        self.assertEqual(ps.detect({"APP0": self.dump}, self.env(), "/s")["kind"], "folder")       # APP0 = GAME

    def test_package_gets_a_game_folder_and_the_words(self):
        rel = os.path.join(self.d, "root", "nps5-pkgfsd", "target", "release"); os.makedirs(rel)
        h = os.path.join(rel, "nps5-pkgfsd"); shutil.copy(self.helper, h)
        g = ps.detect({"GAME": self.pkg}, self.env(), os.path.join(self.d, "s"))
        self.assertEqual(g["kind"], "package"); self.assertFalse(g["made"])
        self.assertEqual(g["app0"], os.path.join(self.d, "s", "game", "x", "app0"))
        w = dict(g["words"])
        self.assertEqual((w["NPS5_PKG"], w["NPS5_PKGFSD"]), (self.pkg, h))
        self.assertEqual(w["NPS5_PKG_CACHE_DIR"], os.path.join(self.d, "s", "game", "x", "pkgidx"))

    def test_helper_search_order(self):
        self.assertEqual(ps.find_helper(self.env(NPS5_PKGFSD="/given")), "/given")
        self.assertIsNone(ps.find_helper(self.env()))
        b = os.path.join(self.d, "pathdir"); os.makedirs(b); shutil.copy(self.helper, os.path.join(b, "nps5-pkgfsd"))
        self.assertEqual(ps.find_helper(self.env(PATH=b)), os.path.join(b, "nps5-pkgfsd"))
        rb = os.path.join(self.d, "recomp", "bin"); os.makedirs(rb); shutil.copy(self.helper, os.path.join(rb, "nps5-pkgfsd"))
        self.assertEqual(ps.find_helper(self.env(PATH=b, NPS5_RECOMP_DIR=os.path.join(self.d, "recomp"))), os.path.join(rb, "nps5-pkgfsd"))

    def test_game_folder_name_is_safe(self):
        self.assertEqual(ps.game_folder("/v/My Game (EU).PKG", "/s"), "/s/game/My_Game__EU_/app0")

    def test_make_game_folder_copies_executables_as_they_are(self):
        files = {"eboot.bin": b"\x54\x14\xf5\xee" + b"S" * 100, "sce_module/libc.prx": b"\x7fELF" + b"E" * 50,
                 "sce_sys/about/right.sprx": b"\x54\x14\xf5\xee" + b"R" * 8, "data/x.bin": b"DATA" * 4, "movie.mp4": b"M" * 30}
        c = FakeClient(files); calls = []
        app0 = ps.game_folder(self.pkg, os.path.join(self.d, "s"))
        tool = os.path.join(self.d, "pkgref_stubs.py"); put(tool, "")
        made = ps.make_game_folder(self.pkg, self.helper, app0, None, tool, log=lambda m: None, client=c,
                                   run=lambda cmd: calls.append(cmd) or type("R", (), {"returncode": 0})())
        self.assertTrue(made)
        with open(os.path.join(app0, "eboot.bin"), "rb") as f:
            self.assertEqual(f.read(), files["eboot.bin"])                     # not unwrapped
        self.assertTrue(os.path.isfile(os.path.join(app0, "sce_module", "libc.prx")))
        self.assertFalse(os.path.exists(os.path.join(app0, "sce_sys", "about", "right.sprx")))
        self.assertFalse(os.path.exists(os.path.join(app0, "data", "x.bin")))   # not an executable: left to the stubs
        self.assertFalse(any(r[0] == "movie.mp4" for r in c.reads))            # only executable names are opened
        self.assertEqual(calls[0][-3:], [self.helper, self.pkg, app0])
        self.assertTrue(ps.folder_ready(self.pkg, app0))
        self.assertFalse(ps.make_game_folder(self.pkg, self.helper, app0, None, tool, client=c, run=None))   # once
        os.utime(self.pkg, ns=(5, 5)); self.assertFalse(ps.folder_ready(self.pkg, app0))                    # package changed

    def test_failed_stub_step_leaves_no_ready_mark(self):
        app0 = ps.game_folder(self.pkg, os.path.join(self.d, "s"))
        tool = os.path.join(self.d, "pkgref_stubs.py"); put(tool, "")
        with self.assertRaises(OSError):
            ps.make_game_folder(self.pkg, self.helper, app0, None, tool, client=FakeClient({"eboot.bin": b"\x7fELF1234"}),
                                log=lambda m: None, run=lambda cmd: type("R", (), {"returncode": 3})())
        self.assertFalse(ps.folder_ready(self.pkg, app0))
        with self.assertRaises(OSError):
            ps.make_game_folder(self.pkg, self.helper, app0, None, os.path.join(self.d, "none.py"), client=FakeClient({}))

    def test_folder_nps5_made_remembers_its_package(self):
        app0 = ps.game_folder(self.pkg, os.path.join(self.d, "s")); os.makedirs(app0)
        put(os.path.join(app0, "eboot.bin"), b"\x7fELF"); stub(app0, "param.sfx")
        put(os.path.join(os.path.dirname(app0), ps.MARK), json.dumps(ps._pkg_stamp(self.pkg)))
        g = ps.detect({"GAME": app0}, self.env(NPS5_PKGFSD=self.helper), "/s")
        self.assertEqual(g["kind"], "stubs"); self.assertEqual(dict(g["words"])["NPS5_PKG"], self.pkg)


class ComposeDetect(Compose):
    def test_game_is_the_package_file(self):
        self.env["NPS5_PKGFSD"] = self.helper
        p = self.plan('GAME="%s"\nBIN=/b/native\n' % self.pkg)
        self.assertEqual(p.env["NPS5_PKG"], self.pkg); self.assertEqual(p.env["NPS5_PKGFSD"], self.helper)
        self.assertEqual(p.layers["NPS5_PKG"], "titles (detected)")
        self.assertEqual(p.env["NPS5_APP0_DIR"], ps.game_folder(self.pkg, self.env["NPS5_SCRATCH"]))
        self.assertEqual(p.source["mode"], "pkg"); self.assertEqual(p.source["problems"], [])
        self.assertTrue(any("made from your package at the first start" in w for w in p.warnings), p.warnings)
        self.assertIn("a package", run.game_line(p))

    def test_explicit_words_still_win_over_detection(self):
        self.env["NPS5_PKGFSD"] = self.helper
        other = os.path.join(self.d, "other.pkg"); put(other, b"\x7fFIH")
        p = self.plan('GAME="%s"\nBIN=/b/native\nENV="NPS5_PKG=%s NPS5_PKG_CACHE_DIR=/idx"\n' % (self.pkg, other))
        self.assertEqual((p.env["NPS5_PKG"], p.env["NPS5_PKG_CACHE_DIR"]), (other, "/idx"))

    def test_package_without_any_helper_is_refused_with_the_search_named(self):
        p = self.plan('GAME="%s"\nBIN=/b/native\n' % self.pkg)
        self.assertTrue(any("no nps5-pkgfsd helper was found" in w for w in p.source["problems"]), p.source)

    def test_folder_dump_plan_is_unchanged(self):
        p = self.plan('GAME="%s"\nBIN=/b/native\n' % self.dump)
        self.assertEqual(p.env["NPS5_APP0_DIR"], self.dump); self.assertNotIn("NPS5_PKG", p.env)
        self.assertEqual(p.source["mode"], "dir")


if __name__ == "__main__":
    unittest.main()
