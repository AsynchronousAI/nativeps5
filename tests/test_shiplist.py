"""shiplist (v1.4.6 release gate): the shipped kyrebind-converted pipeline list keeps its size, its ship record and its codegen match.
Synthetic data only (fake list bytes + injected counts), plus one check of the real repository tree."""
import hashlib, os, shutil, sys, tempfile, unittest

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts", "nps5lib"))
import shiplist as S  # noqa: E402

DENY = "# comment\n00000000000000aa\n00000000000000bb\n00000000000000aa\n"


class Gate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.g = os.path.join(self.tmp, "games", "PPSA00001"); os.makedirs(self.g)
        self.list = os.path.join(self.g, "pipelines.kyplst")
        open(self.list, "wb").write(b"KYPLST1 fake bytes")
        open(os.path.join(self.g, "fast-math-deny.txt"), "w").write(DENY)
        self.counts = (1800, 2100, 3600)
        self.write_record()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def write_record(self, **over):
        rec = {"decision": "USER test", "source": "KytyPS5 upstream test list",
               "list_sha256": hashlib.sha256(open(self.list, "rb").read()).hexdigest(), "codegen_sha256": "c" * 64,
               "kyty": "f" * 40, "kyty_fp": "fp-00000000", "deny_set_sha256": S.deny_set_sha256(os.path.join(self.g, "fast-math-deny.txt")),
               "counts": "shaders %d, permutations %d, pipelines %d" % self.counts}
        rec.update(over)
        with open(os.path.join(self.g, "pipelines.kyplst.ship"), "w") as f:
            f.write("# ship record\n" + "".join("%s=%s\n" % kv for kv in rec.items() if kv[1] is not None))

    def run_gate(self, floor=(1700, 2000, 3500)):
        return S.check(self.tmp, {"PPSA00001": floor}, counts_fn=lambda p: self.counts)["PPSA00001"]

    def test_pass(self):
        self.assertEqual(self.run_gate(), [])

    def test_small_list_fails(self):
        self.counts = (579, 745, 531)                      # the pre-v1.4.6 list size
        self.write_record()
        bad = self.run_gate()
        self.assertEqual(len([b for b in bad if "release floor" in b]), 3, bad)

    def test_missing_record_fails(self):
        os.remove(os.path.join(self.g, "pipelines.kyplst.ship"))
        self.assertIn("no pipelines.kyplst.ship", self.run_gate()[0])

    def test_other_list_bytes_fail(self):
        open(self.list, "wb").write(b"KYPLST1 other bytes")
        self.assertTrue(any("other list bytes" in b for b in self.run_gate()))

    def test_deny_change_is_a_codegen_mismatch(self):
        open(os.path.join(self.g, "fast-math-deny.txt"), "a").write("00000000000000cc\n")
        self.assertTrue(any("codegen mismatch" in b for b in self.run_gate()))

    def test_title_without_a_deny_file_is_the_empty_set(self):
        # prlvl 2026-12-03: a title with no fast-math-deny.txt ships with the sum of the empty set; adding a file later is a mismatch
        os.remove(os.path.join(self.g, "fast-math-deny.txt"))
        empty = S.deny_set_sha256(os.path.join(self.g, "fast-math-deny.txt"))
        self.assertEqual(empty, hashlib.sha256(b"").hexdigest())
        self.write_record(deny_set_sha256=empty)
        self.assertEqual(self.run_gate(), [])
        open(os.path.join(self.g, "fast-math-deny.txt"), "w").write("00000000000000cc\n")
        self.assertTrue(any("codegen mismatch" in b for b in self.run_gate()))

    def test_deny_comment_change_is_not(self):
        open(os.path.join(self.g, "fast-math-deny.txt"), "a").write("# a new comment\n00000000000000bb\n")
        self.assertEqual(self.run_gate(), [])

    def test_missing_fields_and_credit(self):
        self.write_record(kyty_fp=None, source="our own list")
        bad = self.run_gate()
        self.assertTrue(any("kyty_fp" in b for b in bad), bad)
        self.assertTrue(any("credit" in b for b in bad), bad)

    def test_counts_line_must_match(self):
        self.write_record(counts="shaders 1, permutations 2, pipelines 3")
        self.assertTrue(any("counts" in b for b in self.run_gate()))

    def test_unreadable_list_fails(self):
        def boom(p):
            raise ValueError("bad magic")
        self.assertTrue(any("unreadable" in b for b in S.check(self.tmp, {"PPSA00001": (1, 1, 1)}, counts_fn=boom)["PPSA00001"]))


class RealTree(unittest.TestCase):
    def test_shipped_lists_pass(self):
        self.assertEqual({t: b for t, b in S.check(ROOT).items() if b}, {})

    def test_floor_covers_the_v146_title(self):
        self.assertIn("PPSA21567", S.FLOORS)


if __name__ == "__main__":
    unittest.main()
