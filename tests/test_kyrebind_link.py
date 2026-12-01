#!/usr/bin/env python3
"""Tests of kyrebind's `inputs`, `link` and `carry` (scripts/nps5lib/kyrebind.py): the PS parameter alias block of a vertex static key
recomputed from a pixel row and our pixel program's stage inputs, the alias-twin bindings lookup of `rebind`, and rows of an older game
version re-pointed at the new version's code. Synthetic data only (hand-built input infos, compiled-info bytes and list rows)."""
import os, struct, sys, tempfile, unittest
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts", "nps5lib"))
sys.path.insert(0, HERE)
import kyplst as K  # noqa: E402
import kyrebind as R  # noqa: E402
from test_kyrebind import snapshot, pipe, spirv, source_key, record, OURS_VS, OURS_PS, OUR_SIG  # noqa: E402

FLAT = R.PS_FLAT_SHADE


def pixel_info(interp=(), custom=0, mode=0):
    b = bytearray(R.PIX_INFO_SIZE)
    struct.pack_into("<%dI" % len(interp), b, 0, *interp)
    struct.pack_into("<I", b, R.PIX_INPUT_NUM, len(interp))
    struct.pack_into("<I", b, R.PIX_CUSTOM_MASK, custom)
    b[R.PIX_PARAMETER_MODE] = mode
    return bytes(b)


def vertex_info(lds=0, ucp=0, logical=R.STAGE_VERTEX):
    b = bytearray(R.VTX_INFO_SIZE)
    struct.pack_into("<I", b, R.VTX_LOGICAL_STAGE, logical)
    struct.pack_into("<I", b, R.VTX_LDS, lds)
    struct.pack_into("<I", b, R.VTX_UCP, ucp)
    return bytes(b)


def head(stage, h, off=0x1000, size=64, udc=16, code_hashes=(1, 2, 3, 4)):
    return struct.pack(R._HEAD, 0, off, size, *code_hashes, 0, 0, 0, 0, stage, 0, h, udc, 64, 0, 0)


def row(stage, h, static, info, **kw):
    return dict(head=head(stage, h, **kw), stage=stage, static=tuple(static), info=info)


VS_STATIC = (0, 1, 2, 3, 64, 0, 0, 0xffffffff, 0, 0)       # 8 words, clip space off, no mesh


def compiled_info(stage, inputs, buffers=1, images=1, samplers=1):
    """IR::EncodeCompiledShaderInfo layout (ProgramCodec.cpp) with some resources before the inputs."""
    w = struct.pack("<IQIIIIIB", stage, 0x55, 64, 0, 16, 0, 0, 0)
    w += struct.pack("<I", buffers) + (struct.pack("<7I5B3I", *range(7), 1, 0, 0, 1, 0, 0, 0, 0) + struct.pack("<I2I", 2, 9, 9)) * buffers
    w += struct.pack("<I", images) + (struct.pack("<9I7B3I3B2I", *range(9), *([0] * 7), 0, 0, 0, 0, 1, 0, 3, 4) + struct.pack("<I", 0)) * images
    w += struct.pack("<I", samplers) + struct.pack("<3I5BI", 1, 2, 3, 0, 0, 1, 0, 0, 7) * samplers
    w += struct.pack("<I", 1) + struct.pack("<3I", 0, 0, 5)                       # sampled pairs
    w += struct.pack("<I", 1) + struct.pack("<2I", 8, 9)                          # address bases
    w += struct.pack("<I", len(inputs))
    for kind, loc, n in inputs:
        name = b"p%d" % loc
        w += struct.pack("<3II", kind, loc, n, len(name)) + name + b"\0"
    return w + struct.pack("<I", 0) + b"tail of ShaderInfo, bindings, write ranges"


def program_cache(items):
    """items: [(source key, [(cursor, spec, compiled info, spirv words)])] -> KYPROGC1 image."""
    name = b"fingerprint"
    out = b"KYPROGC1" + struct.pack("<II", 1, 0) + struct.pack("<Q", len(name)) + name + struct.pack("<Q", 0)
    for n, (key, perms) in enumerate(items):
        digest = bytes([n + 1]) * 16
        out += record(1, digest + struct.pack("<I", len(key)) + key + b"\0" + struct.pack("<I", 0))
        for cursor, spec, info, words in perms:
            body = struct.pack("<I", len(info)) + info + struct.pack("<I%dI" % len(words), len(words), *words) + struct.pack("<I", 0)
            out += record(2, digest + struct.pack("<II", cursor, len(spec)) + spec + body)
    return out


def list_bytes(rows, perms, pipes, title=b"OLD"):
    secs = [dict(id=1, flags=1, raw=title, stored=None, hash=None), dict(id=2, flags=1, raw=struct.pack("<I", 0), stored=None, hash=None),
            dict(id=3, flags=1, raw=R.encode_shader_rows(rows), stored=None, hash=None),
            dict(id=4, flags=1, raw=struct.pack("<I", len(perms)) + b"".join(struct.pack("<III", s, c, len(sp)) + sp for s, c, sp in perms),
                 stored=None, hash=None),
            dict(id=5, flags=1, raw=R.encode_pipes(pipes), stored=None, hash=None)]
    return K.write_sections(2, secs, changed={1, 2, 3, 4, 5})


def pkey(r, cursor=0, spec=b""):
    t = struct.unpack(R._HEAD, r["head"])
    return (r["stage"], t[13], t[14], t[2], t[15], t[16], t[17], tuple(r["static"]), cursor, spec)


class CompiledInfo(unittest.TestCase):
    def test_inputs_after_the_resource_vectors(self):
        ins = [(R.INPUT_PARAMETER, 0, 4), (7, 0, 4), (R.INPUT_FIELD, 31, 0x123)]
        for counts in ((0, 0, 0), (1, 1, 1), (3, 2, 4)):
            stage, got = R.compiled_inputs(compiled_info(2, ins, *counts))
            self.assertEqual((stage, got), (2, ins))

    def test_garbage_is_an_error(self):
        with self.assertRaises(R.FormatError):
            R.compiled_inputs(b"\x02\0\0\0" + b"\xff" * 40)

    def test_program_cache_pixel_inputs(self):
        ins = ((R.INPUT_PARAMETER, 1, 4),)
        cache = program_cache([(source_key(2, 0xbb, static=(5,)), [(0, b"\x01", compiled_info(2, ins), spirv([(58, "ssbo", 1)]))]),
                               (source_key(1, 0xaa), [(0, b"", compiled_info(1, ()), spirv([(0, "ssbo", 4)]))])])
        got, st = R.program_cache_pixel_inputs(cache)
        self.assertEqual(st["unreadable"], 0)
        self.assertEqual(list(got.values()), [ins])
        key = next(iter(got))
        self.assertEqual((key[0], key[1], key[7], key[8], key[9]), (2, 0xbb, (5,), 0, b"\x01"))
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "in.tsv")
            R.write_inputs(got, p, "fp1")
            self.assertEqual(R.read_inputs(p), got)
            self.assertEqual(R.table_fingerprint(p), "fp1")


class LinkAliases(unittest.TestCase):
    def test_no_aliases_without_a_flat_and_smooth_location(self):
        self.assertEqual(R.link_aliases(pixel_info((0, 1, 2 | FLAT)), [(R.INPUT_PARAMETER, i, 4) for i in range(3)]), {})

    def test_flat_and_smooth_read_of_one_location_relocates_the_flat_one(self):
        # inputs 0 (smooth) and 1 (flat) both map to location 0; location 1 is used by input 2 -> the flat group goes to 2
        info = pixel_info((0, 0 | FLAT, 1))
        ins = [(R.INPUT_PARAMETER, i, 4) for i in range(3)]
        self.assertEqual(R.link_aliases(info, ins), {2: 0})
        self.assertEqual(R.link_aliases(info, ins[:2]), {1: 0})        # only 0 and 1 active: first free is 1

    def test_custom_interpolation_is_not_flat(self):
        self.assertEqual(R.link_aliases(pixel_info((0, 0 | FLAT), custom=2), [(R.INPUT_PARAMETER, i, 4) for i in range(2)]), {})

    def test_native_per_vertex_keeps_locations(self):
        info = pixel_info((0, 0 | FLAT))
        ins = [(R.INPUT_PARAMETER, i, 4) for i in range(2)]
        self.assertEqual(R.link_aliases(info, ins, mode="raw"), {})
        self.assertEqual(R.link_aliases(pixel_info((0, 0 | FLAT), mode=R.PARAMETER_MODE_RECTANGLE), ins, mode="raw"), {1: 0})

    def test_field_slot_names_the_vertex_export(self):
        packed = 2 | (R.INPUT_FIELD << 5) | (3 << 11)                  # pixel input 2, two field codes
        got = R.link_aliases(pixel_info((0, 1, 5)), [(R.INPUT_PARAMETER, 0, 4), (R.INPUT_FIELD, 31, packed)])
        self.assertEqual(got, {31: (packed & ~31) | 5})                 # input 2 maps to export 5

    def test_wrong_info_size(self):
        with self.assertRaises(R.FormatError):
            R.link_aliases(b"\0" * 100, [])


class StaticKey(unittest.TestCase):
    def test_insert_replace_remove(self):
        k = R.with_aliases(VS_STATIC, 8, {2: 0, 5: 1})
        self.assertEqual(k, VS_STATIC[:8] + (R.ALIAS_TAG, 0b100100, 0, 1) + VS_STATIC[8:])
        self.assertEqual(R.with_aliases(k, 8, {1: 0}), VS_STATIC[:8] + (R.ALIAS_TAG, 0b10, 0) + VS_STATIC[8:])
        self.assertEqual(R.with_aliases(k, 8, {}), VS_STATIC)
        self.assertEqual(R.strip_aliases(k), (VS_STATIC, True))
        self.assertEqual(R.strip_aliases(VS_STATIC), (VS_STATIC, False))

    def test_block_position_follows_lds_and_clip_planes(self):
        self.assertEqual(R.vertex_alias_at(vertex_info()), 8)
        self.assertEqual(R.vertex_alias_at(vertex_info(lds=4)), 9)
        self.assertEqual(R.vertex_alias_at(vertex_info(lds=4, ucp=3)), 10)
        with self.assertRaises(R.FormatError):
            R.vertex_alias_at(b"\0" * 10)


class LinkList(unittest.TestCase):
    def setUp(self):
        self.vs = row(1, 0xaa, VS_STATIC, vertex_info())
        self.ps_alias = row(2, 0xbb, (7,), pixel_info((0, 0 | FLAT)))
        self.ps_plain = row(2, 0xcc, (8,), pixel_info((0, 1)))
        self.rows = [self.vs, self.ps_alias, self.ps_plain]
        self.perms = [(0, 0, b""), (1, 0, b""), (2, 0, b"")]
        two = [(R.INPUT_PARAMETER, 0, 4), (R.INPUT_PARAMETER, 1, 4)]
        self.inputs = {pkey(self.ps_alias): tuple(two), pkey(self.ps_plain): tuple(two)}

    def pipes(self):
        return [pipe(snapshot(), OUR_SIG, [(0, 0, 11), (1, 0, 22)], key=1),
                pipe(snapshot(stride=68), OUR_SIG, [(0, 0, 11), (1, 0, 22)], key=2),
                pipe(snapshot(), OUR_SIG, [(0, 0, 11), (2, 0, 33)], key=3)]

    def test_upstream_vertex_row_gets_the_block(self):
        rows, perms, out, st = R.link_list(self.rows, self.perms, self.pipes(), self.inputs)
        self.assertEqual((st["linked"], st["unchanged"], st["out"]), (2, 1, 3))
        self.assertEqual(len(rows), 4)                                  # one new vertex row shared by both linked pipelines
        self.assertEqual(rows[3]["static"], VS_STATIC[:8] + (R.ALIAS_TAG, 2, 0) + VS_STATIC[8:])
        self.assertEqual(rows[3]["head"], self.vs["head"])
        self.assertEqual([perms[p["stages"][0][0]][0] for p in out], [3, 3, 0])
        self.assertEqual([p["stages"][1] for p in out], [(1, 0, 22), (1, 0, 22), (2, 0, 33)])

    def test_our_own_records_are_a_fixed_point(self):
        rows, perms, out, _st = R.link_list(self.rows, self.perms, self.pipes(), self.inputs)
        rows2, perms2, out2, st2 = R.link_list(rows, perms, out, self.inputs)
        self.assertEqual((st2["linked"], st2["unchanged"], st2["unchanged_with_aliases"]), (0, 3, 2))
        self.assertEqual((rows2, perms2, [p["stages"] for p in out2]), (rows, perms, [p["stages"] for p in out]))

    def test_unlinked_cases_are_counted_and_kept(self):
        rect = row(2, 0xdd, (9,), pixel_info((0, 0 | FLAT), mode=R.PARAMETER_MODE_RECTANGLE))
        rows = self.rows + [rect, row(4, 0xee, (), b"c" * 96)]
        perms = self.perms + [(3, 0, b""), (4, 0, b"")]
        pipes = [pipe(snapshot(), OUR_SIG, [(0, 0, 11), (3, 0, 44)], key=4), pipe(snapshot(), OUR_SIG, [(4, 0, 55)], key=5),
                 pipe(snapshot(), OUR_SIG, [(0, 0, 11), (1, 0, 22)], key=6)]
        _rows, _perms, out, st = R.link_list(rows, perms, pipes, {})
        self.assertEqual((st["rectangle"], st["other_stages"], st["no_pixel_program"], st["linked"], st["out"]), (1, 1, 1, 0, 3))

    def test_link_file_and_rebind_alias_twin(self):
        with tempfile.TemporaryDirectory() as d:
            lst, ins, out, tab, reb = (os.path.join(d, n) for n in ("up.kyplst", "in.tsv", "linked.kyplst", "t.tsv", "rebound.kyplst"))
            with open(lst, "wb") as f:
                f.write(list_bytes(self.rows, self.perms, self.pipes()))
            R.write_inputs(self.inputs, ins, "fp")
            self.assertEqual(R.main(["link", lst, ins, out]), 0)
            _v, _secs, shaders, perms, pipes = R.read_list(out)
            self.assertEqual(R.perm_key(shaders, perms, pipes[0]["stages"][0][0])[7][8], R.ALIAS_TAG)
            # the table knows only the vertex permutation WITHOUT the block (as after a prepare of the upstream rows)
            table = {pkey(self.vs): (OURS_VS, False), pkey(self.ps_alias): (OURS_PS, False), pkey(self.ps_plain): (OURS_PS, False)}
            R.write_table(table, tab, "fp")
            st = R.rebind_file(out, tab, reb)
            self.assertEqual((st["no_module"], st["alias_twin"], st["out"]), (0, 2, 3))
            self.assertEqual(R.main(["link", lst, ins, os.path.join(d, "games", "X", "l.kyplst")]), 2)    # ship guard


class Carry(unittest.TestCase):
    def test_rows_take_the_new_code_and_keep_static_and_info(self):
        old = [row(1, 0x10, VS_STATIC, vertex_info(), off=100), row(2, 0x20, (7,), pixel_info((0,)), off=200),
               row(2, 0x30, (8,), pixel_info((1,)), off=300), row(2, 0x40, (9,), pixel_info((2,)), off=400)]
        perms = [(0, 0, b""), (1, 0, b"s"), (2, 0, b""), (3, 0, b"")]
        pipes = [pipe(snapshot(), OUR_SIG, [(0, 0, 1), (1, 0, 2)], key=1),     # VS same code, PS recompiled
                 pipe(snapshot(), OUR_SIG, [(0, 0, 1), (2, 0, 3)], key=2),     # PS without partner
                 pipe(snapshot(), OUR_SIG, [(0, 0, 1), (3, 0, 4)], key=3)]     # PS partner is a vertex shader: no
        donors = [row(1, 0x10, (1,), vertex_info(), off=150), row(2, 0x21, (5,), pixel_info(), off=250, udc=12, code_hashes=(5, 6, 7, 8)),
                  row(2, 0x21, (6,), pixel_info(), off=250, udc=12, code_hashes=(5, 6, 7, 8)), row(1, 0x41, (), vertex_info())]
        rows, perms2, out, st = R.carry_list(old, perms, pipes, {0x20: 0x21, 0x40: 0x41}, R.donor_heads(donors))
        self.assertEqual((st["rows_same_code"], st["rows_new_code"], st["rows_no_partner"], st["kept"], st["dropped"]), (1, 1, 2, 1, 2))
        self.assertEqual(len(rows), 2)
        self.assertEqual((R.row_hash(rows[0]), struct.unpack(R._HEAD, rows[0]["head"])[1], rows[0]["static"]), (0x10, 150, VS_STATIC))
        t = struct.unpack(R._HEAD, rows[1]["head"])
        self.assertEqual((t[13], t[1], t[3], t[14], rows[1]["static"], rows[1]["info"]), (0x21, 250, 5, 12, (7,), old[1]["info"]))
        self.assertEqual(perms2, [(0, 0, b""), (1, 0, b"s")])
        self.assertEqual(out[0]["stages"], [(0, 0, 1), (1, 0, 2)])

    def test_carry_file(self):
        with tempfile.TemporaryDirectory() as d:
            old, donor, m, out = (os.path.join(d, n) for n in ("old.kyplst", "new.kyplst", "map.tsv", "out.kyplst"))
            with open(old, "wb") as f:
                f.write(list_bytes([row(2, 0x20, (7,), pixel_info())], [(0, 0, b"")], [pipe(snapshot(), OUR_SIG, [(0, 0, 2)])]))
            with open(donor, "wb") as f:
                f.write(list_bytes([row(2, 0x21, (5,), pixel_info())], [(0, 0, b"")], [], title=b"NEW"))
            with open(m, "w") as f:
                f.write("#old new\n0000000000000020\t0000000000000021\tRECOMP_LAYOUT\n")
            self.assertEqual(R.main(["carry", old, m, donor, out]), 0)
            v, secs, shaders, perms, pipes = R.read_list(out)
            self.assertEqual(([s["raw"] for s in secs if s["id"] == 1], shaders[0][0][1], len(pipes)), ([b"NEW"], 0x21, 1))
            self.assertTrue(os.path.exists(out + ".carry.txt"))


if __name__ == "__main__":
    unittest.main()
