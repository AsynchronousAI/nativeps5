#!/usr/bin/env python3
"""Tests of scripts/nps5lib/kyrebind.py: a list pipeline recorded by another Kyty build / device becomes the record this build makes.
Synthetic data only (hand-built snapshot words, SPIR-V and program cache records)."""
import os, struct, sys, tempfile, unittest
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, os.path.join(ROOT, "scripts", "nps5lib"))
import kyplst as K  # noqa: E402
import kyrebind as R  # noqa: E402

HAVE_ZSTD = True
try:
    K._unzstd(K._zstd(b"probe" * 10))
except (OSError, K.FormatError):
    HAVE_ZSTD = False

MAIN = 0x6e69616d                                          # "main"
VS, PS, MESH = 1, 16, 128
BASE_DYNAMIC = [1000267003, 1000267004, 2, 1000267006, 1000267007, 1000267008, 1000377002, 3, 1000267010, 1000267011, 6, 8, 7, 4]


def snapshot(stages=(VS, PS), apple=True, colors=1, stride=24, tess=False, tail=(0xffffffff, 0x00444e45)):
    """Snapshot words as GraphicsPipelineSnapshot::Serialize writes them, in the Apple or the non-Apple device form."""
    w = [R.SNAP_MAGIC_TESS if tess else R.SNAP_MAGIC, 1 if MESH in stages else 0, 0, 126, 0, colors] + [58] * colors
    w.append(len(stages))
    for flag in stages:
        w += [flag, 0, 0, 4, MAIN, 0]
    if tess:
        w.append(3)
    w += [1, 0, stride, 0]                                 # one vertex binding
    w += [2, 0, 0, 109, 0, 1, 0, 103, 16]                  # two attributes
    w += [4, 0, 0, 0, 1, 0]                                # topology .. negative one to one
    w += [0 if apple else 1, 0, 0, 0, 0, 0, 0, 0, 0, 0x3f800000, 1, 0]    # depth clamp .. provoking vertex
    w += [0, 0] if apple else [1, 1]                       # depth-clip struct
    w += [0, 1, 0, 0x3f800000, 0, 0]                       # multisample
    w += [1, 0, 0, 0, 0]                                   # depth-stencil head
    w += [0 if apple else 1, 0] + [0] * 14 + [0, 0x3f800000]             # bounds test, stencil test, front, back, bounds
    w += [0, 0, 3, 0, 0, 0, 0]                             # blend head
    w.append(colors)
    for _ in range(colors):
        w += [0, 1, 0, 0, 1, 0, 0, 15]
    dynamic = list(BASE_DYNAMIC)
    if apple:
        w += [0, 0]
    else:
        w += [1, colors] + [1] * colors
        if colors:
            dynamic.append(1000381000)
    dynamic += [1000267000, 1000267001]
    if not apple:
        dynamic += [1000267009, 5]
    return tuple(w + [len(dynamic)] + dynamic + list(tail))


def pipe(snap, sig, stages, key=1, levels=(0,)):
    return dict(key=key, levels=tuple(levels), stages=list(stages), snapshot_words=len(snap), words=tuple(snap) + (len(sig),) + tuple(sig))


def spirv(variables, set1=False):
    """variables: [(binding, kind, count)] kind in 'ssbo', 'ubo', 'sampler', 'image', 'storage_image'. A minimal module with one
    decorated variable each (declaration order kept)."""
    ids = iter(range(1, 10000))
    deco, types, var = [], [], []

    def ins(op, *a):
        return [((len(a) + 1) << 16) | op] + list(a)

    u32 = next(ids)
    types += ins(21, u32, 32, 0)
    f32 = next(ids)
    types += ins(22, f32, 32)
    for binding, kind, count in variables:
        t = next(ids)
        storage = 0
        if kind in ("ssbo", "ubo"):
            types += ins(30, t, u32)
            storage = 12 if kind == "ssbo" else 2
        elif kind == "sampler":
            types += ins(26, t)
        else:
            types += ins(25, t, f32, 1, 0, 0, 0, 2 if kind == "storage_image" else 1, 0)
        if count != 1:
            c, a = next(ids), next(ids)
            types += ins(43, u32, c, count) + ins(28, a, t, c)
            t = a
        p, v = next(ids), next(ids)
        types += ins(32, p, storage, t)
        deco += ins(71, v, 34, 0) + ins(71, v, 33, binding)
        var += ins(59, p, v, storage)
    if set1:
        t, p, v = next(ids), next(ids), next(ids)
        types += ins(26, t) + ins(32, p, 0, t)
        deco += ins(71, v, 34, 1) + ins(71, v, 33, 0)
        var += ins(59, p, v, 0)
    return [0x07230203, 0x00010600, 0, 10000, 0] + deco + types + var


def source_key(stage, h, static=(1, 2), code=(7, 8, 9), udc=16, wave=64, udb=0, plain=0):
    k = struct.pack("<IIQII", 1, stage, h, udc, len(code)) + struct.pack("<I%dI" % len(static), len(static), *static)
    k += struct.pack("<IIB", wave, udb, plain) + struct.pack("<I%dI" % len(code), len(code), *code) + struct.pack("<I", 0)
    return k


def record(kind, payload):
    return struct.pack("<IIQQ", R.KPRC, kind, len(payload), K.xxh3_64(payload)) + payload


def program_cache(items):
    """items: [(source key bytes, [(cursor, spec, spirv words)])] -> a KYPROGC1 image with plain (unpacked) records."""
    name = b"fingerprint"
    out = b"KYPROGC1" + struct.pack("<II", 1, 0) + struct.pack("<Q", len(name)) + name + struct.pack("<Q", 0)
    for n, (key, perms) in enumerate(items):
        digest = bytes([n + 1]) * 16
        out += record(1, digest + struct.pack("<I", len(key)) + key + b"\0" + struct.pack("<I", 0))
        for cursor, spec, words in perms:
            body = struct.pack("<I", 3) + b"inf" + struct.pack("<I%dI" % len(words), len(words), *words) + struct.pack("<I", 0)
            out += record(2, digest + struct.pack("<II", cursor, len(spec)) + spec + body)
    return out


def shaders_section(rows):
    out = struct.pack("<I", len(rows))
    for stage, kind, h, static, code_size in rows:
        out += struct.pack("<IQIQQQQIQQQ", 0, 0, code_size, 0, 0, 0, 0, 0, 0, 0, 0)
        out += struct.pack("<IBQIIIB", stage, kind, h, 16, 64, 0, 0)
        out += struct.pack("<I%dI" % len(static), len(static), *static) + struct.pack("<I", 4) + b"info"
    return out


def perms_section(rows):
    return struct.pack("<I", len(rows)) + b"".join(struct.pack("<III", s, c, len(sp)) + sp for s, c, sp in rows)


def list_file(shaders, perms, pipes):
    secs = [dict(id=i, flags=1, raw=r, stored=None, hash=None)
            for i, r in ((2, struct.pack("<I", 0)), (3, shaders_section(shaders)), (4, perms_section(perms)), (5, R.encode_pipes(pipes)))]
    return K.write_sections(2, secs, changed={2, 3, 4, 5})


OURS_VS = ((0, 7, 4),)                                     # our build: every buffer in the storage-buffer array
OURS_PS = ((58, 7, 1), (61, 2, 1), (107, 0, 1))
UP_SIG = (1, 1, 17, 128, 0, 7, 2, VS, 57, 6, 2, VS, 57, 7, 1, PS, 60, 2, 1, PS, 106, 0, 1, PS)   # other kind count, uniform buffers
OUR_SIG = (1, 1, 17, 128, 0, 7, 4, VS, 58, 7, 1, PS, 61, 2, 1, PS, 107, 0, 1, PS)


class Snapshot(unittest.TestCase):
    def test_non_apple_record_becomes_the_apple_record(self):
        for colors in (0, 1, 3):
            self.assertEqual(R.apple_form(snapshot(apple=False, colors=colors)), snapshot(apple=True, colors=colors))

    def test_apple_record_is_a_fixed_point(self):
        for stages in ((VS, PS), (MESH, PS), (VS,)):
            s = snapshot(stages=stages)
            self.assertEqual(R.apple_form(s), s)

    def test_draw_state_and_tail_are_kept(self):
        a = R.apple_form(snapshot(apple=False, stride=100, tail=(0xffffffff, 0x584d5350, 1, 0, 0, 0, 0, 0x00444e45)))
        self.assertEqual(a, snapshot(stride=100, tail=(0xffffffff, 0x584d5350, 1, 0, 0, 0, 0, 0x00444e45)))
        self.assertNotEqual(a, snapshot(stride=68, tail=(0xffffffff, 0x584d5350, 1, 0, 0, 0, 0, 0x00444e45)))

    def test_tessellation_snapshot(self):
        s = snapshot(stages=(VS, 2, 4, PS), apple=False, tess=True)
        self.assertEqual(R.apple_form(s), snapshot(stages=(VS, 2, 4, PS), tess=True))
        self.assertEqual([s[i] for i in R.snapshot_fields(s)["stages"]], [VS, 2, 4, PS])

    def test_not_a_snapshot_is_an_error(self):
        for bad in ((1, 2, 3), snapshot()[:40], (R.SNAP_MAGIC, 0, 0, 0, 0, 99)):
            with self.assertRaises(R.FormatError):
                R.apple_form(bad)


class Bindings(unittest.TestCase):
    def test_types_counts_and_order(self):
        rows, bindless = R.spirv_bindings(spirv([(58, "ssbo", 3), (115, "ubo", 2), (61, "image", 1), (90, "storage_image", 4), (107, "sampler", 1)]))
        self.assertEqual(rows, [(58, 7, 3), (115, 6, 2), (61, 2, 1), (90, 3, 4), (107, 0, 1)])
        self.assertFalse(bindless)

    def test_second_view_of_a_binding_counts_once(self):
        self.assertEqual(R.spirv_bindings(spirv([(0, "ssbo", 6), (0, "ssbo", 6), (3, "image", 1)]))[0], [(0, 7, 6), (3, 2, 1)])

    def test_set_one_marks_bindless_and_is_no_binding(self):
        rows, bindless = R.spirv_bindings(spirv([(0, "ssbo", 1)], set1=True))
        self.assertEqual((rows, bindless), ([(0, 7, 1)], True))

    def test_damaged_spirv(self):
        good = spirv([(0, "ssbo", 1)])
        for bad in ([1, 2, 3, 4, 5], good[:-2], good[:5] + [0] + good[5:]):
            with self.assertRaises(R.FormatError):
                R.spirv_bindings(bad)

    def test_hash_is_kytys(self):
        rows = [(0, 7, 4), (3, 2, 1)]
        self.assertEqual(R.bindings_hash(rows), K.xxh3_64(struct.pack("<6I", 0, 7, 4, 3, 2, 1)) | 1)
        self.assertNotEqual(R.bindings_hash(rows), R.bindings_hash(rows[::-1]))           # program order is part of it
        self.assertEqual(R.bindings_hash([]) & 1, 1)


class ProgramCache(unittest.TestCase):
    def test_table_and_tsv_round_trip(self):
        image = program_cache([(source_key(1, 0xaa), [(0, b"\x01", spirv([(0, "ssbo", 4)])), (2, b"\x02\x03", spirv([(0, "ssbo", 1)], set1=True))]),
                               (source_key(2, 0xbb, static=()), [(0, b"", spirv([(58, "ssbo", 1), (107, "sampler", 2)]))])])
        table, st = R.program_cache_table(image)
        self.assertEqual((st["sources"], st["permutations"], st["unreadable"]), (2, 3, 0))
        self.assertEqual(table[(1, 0xaa, 16, 3, 64, 0, 0, (1, 2), 2, b"\x02\x03")], (((0, 7, 1),), True))
        self.assertEqual(table[(2, 0xbb, 16, 3, 64, 0, 0, (), 0, b"")], (((58, 7, 1), (107, 0, 2)), False))
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(st["fingerprint"], "fingerprint")
            R.write_table(table, os.path.join(d, "t.tsv"), st["fingerprint"])
            self.assertEqual(R.read_table(os.path.join(d, "t.tsv")), table)
            self.assertEqual(R.table_fingerprint(os.path.join(d, "t.tsv")), "fingerprint")

    def test_damaged_records_are_counted_not_fatal(self):
        image = program_cache([(source_key(1, 0xaa), [(0, b"", [1, 2, 3, 4, 5, 6])]), (source_key(1, 0xcc), [(0, b"", spirv([(0, "ssbo", 1)]))])])
        table, st = R.program_cache_table(image + b"tail that is no record")
        self.assertEqual((len(table), st["unreadable"]), (1, 1))
        with self.assertRaises(R.FormatError):
            R.program_cache_table(b"not a cache" * 8)

    def test_bad_table_line(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "t.tsv")
            with open(p, "w") as f:
                f.write("1\tzz\n")
            with self.assertRaises(R.FormatError):
                R.read_table(p)


class Rebind(unittest.TestCase):
    def upstream(self, **kw):
        return pipe(snapshot(apple=False), UP_SIG, [(0, 0, 0x1111), (1, 0, 0x2221)], **kw)

    def test_upstream_record_becomes_ours(self):
        new = R.rebind_pipeline(self.upstream(), [(OURS_VS, False), (OURS_PS, False)])
        ours = pipe(snapshot(), OUR_SIG, [(0, 0, R.bindings_hash(OURS_VS)), (1, 0, R.bindings_hash(OURS_PS))])
        self.assertEqual((new["stages"], new["words"], new["snapshot_words"]), (ours["stages"], ours["words"], ours["snapshot_words"]))

    def test_our_own_record_is_unchanged(self):
        ours = pipe(snapshot(), OUR_SIG, [(0, 0, R.bindings_hash(OURS_VS)), (1, 1, R.bindings_hash(OURS_PS))])
        new = R.rebind_pipeline(ours, [(OURS_VS, False), (OURS_PS, False)])
        self.assertEqual((new["stages"], new["words"]), (ours["stages"], ours["words"]))

    def test_keep_device_leaves_state_words(self):
        new = R.rebind_pipeline(self.upstream(), [(OURS_VS, False), (OURS_PS, False)], device="keep")
        self.assertEqual(new["words"][:new["snapshot_words"]], snapshot(apple=False))
        self.assertEqual(new["words"][new["snapshot_words"] + 1:], OUR_SIG)

    def test_push_descriptor_word_follows_the_count(self):
        big = ((0, 7, 30),)
        new = R.rebind_pipeline(self.upstream(), [(big, False), (OURS_PS, False)])
        self.assertEqual(new["words"][new["snapshot_words"] + 2], 0)                    # 33 descriptors > 32
        new = R.rebind_pipeline(self.upstream(), [(big, False), (OURS_PS, False)], max_push=64)
        self.assertEqual(new["words"][new["snapshot_words"] + 2], 1)

    def test_bindless_marker(self):
        new = R.rebind_pipeline(self.upstream(), [(OURS_VS, False), (OURS_PS, True)])
        self.assertEqual(new["words"][-1], R.BINDLESS_MARK)
        self.assertEqual(new["words"][new["snapshot_words"]], len(OUR_SIG) + 1)
        marked = pipe(snapshot(apple=False), UP_SIG + (R.BINDLESS_MARK,), [(0, 0, 1), (1, 0, 1)])
        self.assertEqual(R.rebind_pipeline(marked, [(OURS_VS, False), (OURS_PS, False)])["words"][-len(OUR_SIG):], OUR_SIG)

    def test_mesh_stage_flag_and_not_interned_order(self):
        sig = (0, 1, 144, 128, 9, 7, 1, PS)
        p = pipe(snapshot(stages=(MESH, PS), apple=False), sig, [(0, 0, 1), (1, 0, 1)])
        new = R.rebind_pipeline(p, [(((5, 7, 1), (0, 7, 2)), False), (((58, 7, 1),), False)])
        self.assertEqual(new["words"][new["snapshot_words"] + 1:], (0, 1, 144, 128, 5, 7, 1, MESH, 0, 7, 2, MESH, 58, 7, 1, PS))

    def test_stage_count_mismatch_is_an_error(self):
        with self.assertRaises(R.FormatError):
            R.rebind_pipeline(self.upstream(), [(OURS_VS, False)])
        p = pipe(snapshot(stages=(VS,), apple=False), UP_SIG, [(0, 0, 1), (1, 0, 1)])
        with self.assertRaises(R.FormatError):
            R.rebind_pipeline(p, [(OURS_VS, False), (OURS_PS, False)])

    def fixture(self):
        shaders = [((1, 0xaa, 16, 3, 64, 0, 0, (1, 2)), 0), ((2, 0xbb, 16, 3, 64, 0, 0, ()), 1), ((2, 0xdd, 16, 3, 64, 0, 0, ()), 1)]
        perms = [(0, 0, b"\x01"), (1, 0, b""), (2, 0, b"")]
        table = {R.perm_key(shaders, perms, 0): (OURS_VS, False), R.perm_key(shaders, perms, 1): (OURS_PS, False)}
        return shaders, perms, table

    def test_list_merges_variants_and_drops_unknown_modules(self):
        shaders, perms, table = self.fixture()
        older = pipe(snapshot(apple=False), (1, 1, 17, 128, 0, 7, 4, VS, 57, 7, 1, PS, 60, 2, 1, PS, 106, 0, 1, PS), [(0, 0, 0x3331), (1, 0, 0x4441)], key=2, levels=(1,))
        unknown = pipe(snapshot(apple=False), UP_SIG, [(0, 0, 1), (2, 0, 1)], key=3)
        other_state = pipe(snapshot(apple=False, stride=100), UP_SIG, [(0, 0, 0x1111), (1, 0, 0x2221)], key=4)
        out, st = R.rebind_list(shaders, perms, [self.upstream(), older, unknown, other_state], table)
        self.assertEqual((st["converted"], st["merged"], st["no_module"], st["out"]), (3, 1, 1, 2))
        self.assertEqual(out[0]["levels"], (0, 1))
        self.assertEqual(out[0]["key"], 1)

    def test_damaged_pipeline_is_counted(self):
        shaders, perms, table = self.fixture()
        bad = pipe((1, 2, 3), UP_SIG, [(0, 0, 1), (1, 0, 1)])
        out, st = R.rebind_list(shaders, perms, [bad, self.upstream()], table)
        self.assertEqual((st["bad"], st["out"]), (1, 1))

    def test_section_round_trip(self):
        pipes = [self.upstream(levels=(0, 3)), pipe(snapshot(stages=(VS,)), (1, 1, 17, 128), [(0, 1, 5)], key=9, levels=())]
        self.assertEqual(R.decode_pipes(R.encode_pipes(pipes)), pipes)
        with self.assertRaises(R.FormatError):
            R.decode_pipes(R.encode_pipes(pipes)[:-2])


@unittest.skipUnless(HAVE_ZSTD, "needs Python 3.14 or the zstd tool")
class Files(unittest.TestCase):
    def setUp(self):
        self.shaders = [(1, 0, 0xaa, (1, 2), 3), (2, 1, 0xbb, (), 3)]
        self.perms = [(0, 0, b"\x01"), (1, 0, b"")]
        self.cache = program_cache([(source_key(1, 0xaa), [(0, b"\x01", spirv([(0, "ssbo", 4)]))]),
                                    (source_key(2, 0xbb, static=()), [(0, b"", spirv([(58, "ssbo", 1), (61, "image", 1), (107, "sampler", 1)]))])])
        self.up = [pipe(snapshot(apple=False), UP_SIG, [(0, 0, 0x1111), (1, 0, 0x2221)], key=1),
                   pipe(snapshot(apple=False, stride=100), UP_SIG, [(0, 0, 0x1111), (1, 0, 0x2221)], key=2)]
        self.ours = [pipe(snapshot(), OUR_SIG, [(0, 0, R.bindings_hash(OURS_VS)), (1, 0, R.bindings_hash(OURS_PS))], key=77),
                     pipe(snapshot(stride=68), OUR_SIG, [(0, 0, R.bindings_hash(OURS_VS)), (1, 0, R.bindings_hash(OURS_PS))], key=78)]

    def write(self, d):
        paths = {n: os.path.join(d, n) for n in ("up.kyplst", "ours.kyplst", "programs.bin", "table.tsv", "out.kyplst")}
        for name, pipes in (("up.kyplst", self.up), ("ours.kyplst", self.ours)):
            with open(paths[name], "wb") as f:
                f.write(list_file(self.shaders, self.perms, pipes))
        with open(paths["programs.bin"], "wb") as f:
            f.write(self.cache)
        return paths

    def test_table_rebind_compare(self):
        with tempfile.TemporaryDirectory() as d:
            p = self.write(d)
            self.assertEqual(R.main(["table", p["programs.bin"], p["table.tsv"]]), 0)
            self.assertEqual(R.main(["compare", p["up.kyplst"], p["ours.kyplst"]]), 1)          # as recorded: nothing equal
            self.assertEqual(R.main(["rebind", p["up.kyplst"], p["table.tsv"], p["out.kyplst"]]), 0)
            st = R.compare(p["out.kyplst"], p["ours.kyplst"])
            self.assertEqual((st["reference_on_shared_stages"], st["reproduced"], st["converted"]), (2, 1, 2))
            with open(p["up.kyplst"], "rb") as f:
                _v, a = K.read_sections(f.read())
            with open(p["out.kyplst"], "rb") as f:
                _v, b = K.read_sections(f.read())
            self.assertEqual([s["stored"] for s in a[:3]], [s["stored"] for s in b[:3]])        # only the pipelines section changes
            with open(p["out.kyplst"] + ".rebind.txt") as f:
                text = f.read()
            self.assertIn("LOCAL USE", text)
            self.assertIn("codegen fingerprint\n", text)
            self.assertEqual(R.main(["rebind", p["out.kyplst"], p["table.tsv"], os.path.join(d, "again.kyplst")]), 0)
            self.assertEqual(R.read_list(os.path.join(d, "again.kyplst"))[4], R.read_list(p["out.kyplst"])[4])   # idempotent

    def test_games_tree_needs_the_ship_switch(self):
        with tempfile.TemporaryDirectory() as d:
            p = self.write(d)
            R.main(["table", p["programs.bin"], p["table.tsv"]])
            os.makedirs(os.path.join(d, "games", "PPSA00000"))
            target = os.path.join(d, "games", "PPSA00000", "pipelines.kyplst")
            old = os.environ.pop("NPS5_LIST_REBIND_SHIP", None)
            try:
                self.assertEqual(R.main(["rebind", p["up.kyplst"], p["table.tsv"], target]), 2)
                self.assertFalse(os.path.exists(target))
                os.environ["NPS5_LIST_REBIND_SHIP"] = "1"
                self.assertEqual(R.main(["rebind", p["up.kyplst"], p["table.tsv"], target]), 2)          # ship needs the rig's codegen
                self.assertFalse(os.path.exists(target))
                self.assertEqual(R.main(["rebind", p["up.kyplst"], p["table.tsv"], target, "--codegen", "other"]), 2)
                self.assertFalse(os.path.exists(target))
                fp = R.table_fingerprint(p["table.tsv"])
                self.assertEqual(R.main(["rebind", p["up.kyplst"], p["table.tsv"], target, "--codegen", fp]), 0)
            finally:
                os.environ.pop("NPS5_LIST_REBIND_SHIP", None)
                if old is not None:
                    os.environ["NPS5_LIST_REBIND_SHIP"] = old

    # review 2026-12-01: the ship guard looked at abspath only, so a symlinked directory into games/ passed it
    def test_games_tree_through_a_symlink_needs_the_ship_switch(self):
        with tempfile.TemporaryDirectory() as d:
            p = self.write(d)
            R.main(["table", p["programs.bin"], p["table.tsv"]])
            os.makedirs(os.path.join(d, "games", "PPSA00000"))
            link = os.path.join(d, "elsewhere")
            os.symlink(os.path.join(d, "games", "PPSA00000"), link)
            old = os.environ.pop("NPS5_LIST_REBIND_SHIP", None)
            try:
                self.assertEqual(R.main(["rebind", p["up.kyplst"], p["table.tsv"], os.path.join(link, "pipelines.kyplst")]), 2)
                self.assertEqual(os.listdir(os.path.join(d, "games", "PPSA00000")), [])
            finally:
                if old is not None:
                    os.environ["NPS5_LIST_REBIND_SHIP"] = old

    # review 2026-12-01: the table names its codegen fingerprint but nothing compared it with the rig
    def test_codegen_guard_refuses_a_table_of_another_rig(self):
        with tempfile.TemporaryDirectory() as d:
            p = self.write(d)
            R.main(["table", p["programs.bin"], p["table.tsv"]])
            fp = R.table_fingerprint(p["table.tsv"])
            self.assertTrue(fp)
            self.assertEqual(R.main(["rebind", p["up.kyplst"], p["table.tsv"], p["out.kyplst"], "--codegen", fp + "x"]), 2)
            self.assertFalse(os.path.exists(p["out.kyplst"]))
            self.assertEqual(R.main(["rebind", p["up.kyplst"], p["table.tsv"], p["out.kyplst"], "--codegen", fp]), 0)
            bare = os.path.join(d, "bare.tsv")
            with open(p["table.tsv"]) as f, open(bare, "w") as g:
                g.write("".join(l for l in f if not l.startswith("#codegen")))
            self.assertIsNotNone(R.codegen_guard(bare, fp))                                     # no fingerprint: cannot match
            self.assertIsNone(R.codegen_guard(bare, None))                                      # not asked: local use as before

    def test_usage_and_unreadable(self):
        with tempfile.TemporaryDirectory() as d:
            p = self.write(d)
            self.assertEqual(R.main([]), 2)
            self.assertEqual(R.main(["rebind", p["up.kyplst"], os.path.join(d, "missing.tsv"), p["out.kyplst"]]), 2)
            self.assertEqual(R.main(["rebind", p["programs.bin"], p["programs.bin"], p["out.kyplst"]]), 2)
            self.assertEqual(R.main(["table", p["up.kyplst"], p["table.tsv"]]), 2)


if __name__ == "__main__":
    unittest.main()
