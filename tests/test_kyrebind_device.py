#!/usr/bin/env python3
"""Tests of kyrebind's device rows (scripts/nps5lib/kyrebind.py): mesh static keys of the older layout upgraded to ours with this
device's subgroup/split/passes words, compute LDS placed as PlanComputeLds places it, and graphics permutations nobody uses and the
table cannot build dropped by `rebind`. Synthetic data only (hand-built static keys, input infos and list rows)."""
import os, struct, sys, tempfile, unittest
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts", "nps5lib"))
sys.path.insert(0, HERE)
import kyrebind as R  # noqa: E402
from test_kyrebind import snapshot, pipe, MESH, PS  # noqa: E402
from test_kyrebind_link import row, list_bytes  # noqa: E402

PREFIX = (0, 0, 0, 0, 0x40, 0, 0, 0xffffffff, 0)           # 8 fixed words + clip space off
# threads 64x1x1, wave 64, subgroup 64 (the recorder's), lds, scratch, input primitive, per group 16/16, max 64/32, provoking, split 0,
# fast launch 0
OLD_MESH = PREFIX + (0x40, 1, 1, 0x40, 0x40, 0xf80, 0, 1, 0x10, 0x10, 0x40, 0x20, 0, 0, 0)
OUR_MESH = PREFIX + (0x40, 1, 1, 0x40, 0x20, 0xf80, 0, 1, 0x10, 0x10, 0x40, 0x20, 0, 1, 0, 1, 0)


def compute_info(lds_dwords, storage, stray=0):
    b = bytearray(96)
    struct.pack_into("<I", b, 12, lds_dwords)
    b[60], b[61] = storage, stray
    return bytes(b)


def compute_static(lds_dwords, bit):
    return (0x10, 0xc040, 0x20, 1, lds_dwords | (bit << 31), 0, 0, 0x40, 1, 1, 0, 1, 0, 0)


class Mesh(unittest.TestCase):
    def test_old_layout_becomes_ours(self):
        self.assertEqual(len(OLD_MESH), 24)
        self.assertEqual(R.upgrade_mesh_static(OLD_MESH), (OUR_MESH, "upgraded"))

    def test_our_layout_is_a_fixed_point(self):
        self.assertEqual(R.upgrade_mesh_static(OUR_MESH), (OUR_MESH, "ours"))

    def test_other_device_words_in_our_layout(self):
        theirs = OUR_MESH[:13] + (0x40,) + OUR_MESH[14:]
        self.assertEqual(R.upgrade_mesh_static(theirs), (OUR_MESH, "device"))

    def test_block_found_after_tagged_words(self):
        tagged = PREFIX[:8] + (0x1d500010, 0x7A11A5, 0b101, 3, 4) + PREFIX[8:] + OLD_MESH[9:]
        new, how = R.upgrade_mesh_static(tagged)
        self.assertEqual(how, "upgraded")
        self.assertEqual(new[-2:], (1, 0))
        self.assertEqual(new[13 + 5], 0x20)

    def test_passes_follow_the_invocation_limit(self):
        self.assertEqual(R.mesh_passes((256, 1, 1), 64, 32, 1024), 1)
        self.assertEqual(R.mesh_passes((256, 1, 1), 64, 32, 64), 2)
        self.assertEqual(R.mesh_passes((256, 1, 1), 64, 64, 32), 0)
        self.assertEqual(R.mesh_passes((0, 1, 1), 64, 32, 64), 1)

    def test_not_a_mesh_key_is_left_alone(self):
        for static in (PREFIX + (0, 0), PREFIX[:8] + (1,) + (0,) * 12, OLD_MESH + (7,), ()):
            self.assertEqual(R.upgrade_mesh_static(static), (tuple(static), "unknown"))


class Compute(unittest.TestCase):
    def test_upstream_48k_row_goes_to_the_device_buffer(self):
        r = row(4, 0xc0, compute_static(12288, 0), compute_info(12288, 0, stray=1))
        new, changed = R.place_compute_lds(r)
        self.assertTrue(changed)
        self.assertEqual(new["static"], compute_static(12288, 1))
        self.assertEqual((new["info"][60], new["info"][61]), (1, 1))

    def test_our_rows_are_fixed_points(self):
        for lds, bit in ((12288, 1), (4096, 0), (0, 0)):
            r = row(4, 0xc0, compute_static(lds, bit), compute_info(lds, bit))
            self.assertEqual(R.place_compute_lds(r), (r, False))

    def test_small_lds_wrongly_in_the_buffer_comes_back(self):
        r = row(4, 0xc0, compute_static(4096, 1), compute_info(4096, 1))
        new, changed = R.place_compute_lds(r)
        self.assertTrue(changed)
        self.assertEqual((new["static"][4], new["info"][60]), (4096, 0))

    def test_unknown_info_layout_and_other_stages_untouched(self):
        r = row(4, 0xc0, compute_static(12288, 0), bytes(80))
        self.assertEqual(R.place_compute_lds(r), (r, False))
        r = row(2, 0xc1, (1, 2), bytes(96))
        self.assertEqual(R.place_compute_lds(r), (r, False))

    def test_device_rows_counts(self):
        rows = [row(5, 1, OLD_MESH, b""), row(5, 2, OUR_MESH, b""), row(5, 3, PREFIX + (0, 0), b""),
                row(4, 4, compute_static(12288, 0), compute_info(12288, 0)), row(2, 5, (1,), b"")]
        out, st = R.device_rows(rows)
        self.assertEqual(st, dict(mesh_upgraded=1, mesh_device=0, mesh_unknown=1, compute_lds_placed=1))
        self.assertEqual(out[0]["static"], OUR_MESH)
        self.assertEqual(out[4], rows[4])


class Prune(unittest.TestCase):
    def test_unused_unbuildable_graphics_permutation_goes(self):
        rows = [row(5, 1, (), b""), row(2, 2, (), b""), row(2, 3, (), b""), row(4, 4, (), b"")]
        perms = [(0, 7, b""), (1, 0, b""), (2, 0, b"\x03"), (2, 0, b"\x04"), (3, 0, b"")]
        pipes = [pipe(snapshot(stages=(MESH, PS)), (0, 1, 0, 0), [(0, 0, 9), (3, 0, 9)], key=5)]
        # perm 2: unused, unbuildable -> dropped; perm 1: unused, buildable -> kept; perm 4 compute: kept; perm 3 used: kept
        new_rows, new_perms, new_pipes, dropped = R.prune_unbuildable(rows, perms, pipes, lambda i: i == 1)
        self.assertEqual(dropped, 1)
        self.assertEqual(len(new_rows), 4)                 # row 2 still has perm 3
        self.assertEqual([p[1:] for p in new_perms], [(7, b""), (0, b""), (0, b"\x04"), (0, b"")])
        self.assertEqual(new_pipes[0]["stages"], [(0, 0, 9), (2, 0, 9)])
        self.assertEqual(new_rows[new_perms[2][0]]["head"], rows[2]["head"])

    def test_row_without_permutations_left_goes_too(self):
        rows = [row(1, 1, (), b""), row(2, 2, (), b"")]
        perms = [(0, 0, b""), (1, 0, b"")]
        pipes = [pipe(snapshot(stages=(1,)), (0, 1, 0, 0), [(0, 0, 9)])]
        new_rows, new_perms, new_pipes, dropped = R.prune_unbuildable(rows, perms, pipes, lambda i: False)
        self.assertEqual((dropped, len(new_rows), new_perms), (1, 1, [(0, 0, b"")]))

    def test_nothing_to_drop_is_identity(self):
        rows = [row(1, 1, (), b"")]
        perms = [(0, 0, b"")]
        self.assertEqual(R.prune_unbuildable(rows, perms, [], lambda i: True), (rows, perms, [], 0))


class RebindFile(unittest.TestCase):
    def test_old_mesh_pipeline_survives_and_orphan_goes(self):
        mesh = row(5, 0xb6, OLD_MESH, b"")
        pix = row(2, 0x5a, (1, 2), b"")
        dead = row(2, 0x8a, (3,), b"")
        perms = [(0, 7, b"\x01"), (1, 0, b""), (2, 0, b"\x03")]
        sig = (0, 1, 144, 128, 9, 7, 1, PS)
        pipes = [pipe(snapshot(stages=(MESH, PS), apple=False), sig, [(0, 0, 1), (1, 0, 1)], key=3)]
        ours_key = (5, 0xb6, 16, 64, 64, 0, 0, OUR_MESH, 7, b"\x01")
        pix_key = (2, 0x5a, 16, 64, 64, 0, 0, (1, 2), 0, b"")
        table = {ours_key: (((5, 7, 1),), False), pix_key: (((58, 7, 1),), False)}
        with tempfile.TemporaryDirectory() as d:
            src, tab, out = (os.path.join(d, n) for n in ("in.kyplst", "t.tsv", "out.kyplst"))
            with open(src, "wb") as f:
                f.write(list_bytes([mesh, pix, dead], perms, pipes))
            R.write_table(table, tab, "fp")
            st = R.rebind_file(src, tab, out)
            self.assertEqual((st["out"], st["no_module"], st["mesh_upgraded"], st["orphans_dropped"]), (1, 0, 1, 1))
            _v, _s, shaders, new_perms, new_pipes = R.read_list(out)
            self.assertEqual(len(shaders), 2)
            self.assertEqual(R.perm_key(shaders, new_perms, new_pipes[0]["stages"][0][0]), ours_key)
            with open(out + ".rebind.txt") as f:
                self.assertIn("orphans_dropped 1", f.read())


if __name__ == "__main__":
    unittest.main()
