#!/usr/bin/env python3
"""Tests of scripts/nps5lib/shadergate.py (prepare gate + zero-live-compile game gate), padcheck.py and the shipped allowlists.
Log lines are the real formats of the 2026-11-30 ASTRO/GTA runs with synthetic numbers."""
import glob, os, sys, tempfile, unittest
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, os.path.join(ROOT, "scripts", "nps5lib"))
import shadergate as G  # noqa: E402
import padcheck as P  # noqa: E402


def prep(shader="Shader precompile: done, 100/100: 90 compiled, 0 reloaded, 10 present, 0 skipped, 0 failed, 3.0 s",
         gfx="Pipeline journal: replay done after 35.2 s: 50 built (3323.8 ms; 0 with another translator's modules, 50 from the pipeline list), 7 skipped as known, 3 with modules not published, 0 failed, 0 beyond the driver cache limit",
         comp="Compute prewarm: 20 requested, 20 built and published (2251.9 ms), 0 dropped (a dispatch built it first), 0 failed; 0 requested ahead of their dispatch",
         arch="[kk-archive] stats (sigterm): libraries 0 (0 slow, 0 ms), pipelines archive-hit 10 (12 ms) compiled 5 (5 slow, 99 ms), pending 0, segments written 1 (1.0 MiB), loaded 1.0 MiB",
         done="Prepare shaders: done in 349.9 s (shaders 15.6 s)", prog="KYTY_EVENT: prepare-progress frame=0 t=9.0 phase=saving shaders=100/100 pipelines=57/57 compute=20/20",
         extra=""):
    return "\n".join([shader, gfx, comp, arch, done, prog, extra])


def game(shader="Shader precompile: done, 100/100: 0 compiled, 90 reloaded, 10 present, 0 skipped, 0 failed, 1.0 s",
         arch="[kk-archive] stats (sigterm): libraries 0 (0 slow, 0 ms), pipelines archive-hit 29 (12 ms) compiled 0 (0 slow, 0 ms), pending 0, segments written 0 (0.0 MiB), loaded 1.0 MiB",
         launch="Launch phase: the game's first draw waited 1726 ms for it", extra=""):
    return "\n".join([shader, launch, arch, extra])


class Prepare(unittest.TestCase):
    def ok(self, t, allow=None):
        return G.judge_prepare(t, allow)[0]

    def test_clean_prepare_passes(self):
        self.assertTrue(self.ok(prep()))

    def test_shader_skipped_or_failed_fails(self):
        self.assertFalse(self.ok(prep(shader="Shader precompile: done, 100/100: 90 compiled, 0 reloaded, 9 present, 1 skipped, 0 failed, 3.0 s")))
        self.assertFalse(self.ok(prep(shader="Shader precompile: done, 100/100: 90 compiled, 0 reloaded, 9 present, 0 skipped, 1 failed, 3.0 s")))

    def test_shader_x_over_x_cannot_hide_failures(self):          # "1428 requested, 1346 built, 82 failed" counted as done
        self.assertFalse(self.ok(prep(comp="Compute prewarm: 1428 requested, 1346 built and published (1.0 ms), 0 dropped (x), 82 failed; 0 requested ahead")))

    def test_graphics_failed_and_skip_allowlist(self):
        bad = "Pipeline journal: replay done after 3.0 s: 50 built (1 ms; 0 x, 50 y), 0 skipped as known, 3 with modules not published, 1 failed, 0 beyond"
        self.assertFalse(self.ok(prep(gfx=bad)))
        many = bad.replace("3 with", "%d with" % (G.GFX_SKIP_MAX + 1)).replace("1 failed", "0 failed")
        self.assertFalse(self.ok(prep(gfx=many)))
        self.assertTrue(self.ok(prep(gfx=many), {"prepare_graphics_skipped": (G.GFX_SKIP_MAX + 1, "why")}))

    def test_gta_journal_line_form(self):
        gta = "Pipeline journal: 0 recorded this run; replay built 865 (0 from the pipeline list; 29977.3 ms), skipped 0 known to the driver cache, 541 with modules not published, 0 failed, 0 beyond"
        self.assertFalse(self.ok(prep(gfx=gta)))

    def test_compute_missing_or_unbuilt_fails(self):
        self.assertFalse(self.ok(prep(comp="")))
        self.assertFalse(self.ok(prep(comp="Compute prewarm: 20 requested, 19 built and published (1 ms), 1 dropped (x), 0 failed; 0")))

    def test_archive_pending_and_libraries_fail(self):
        self.assertFalse(self.ok(prep(arch=prep().split("\n")[3].replace("pending 0", "pending 2"))))
        self.assertFalse(self.ok(prep(arch=prep().split("\n")[3].replace("libraries 0", "libraries 3"))))
        self.assertFalse(self.ok(prep(arch="")))

    def test_last_stats_line_counts(self):
        a = prep().split("\n")[3]
        self.assertTrue(self.ok(prep(arch=a.replace("pending 0", "pending 9") + "\n" + a)))

    def test_pending_written_by_a_later_flush_passes(self):
        # v1.4.5 prepare: the last periodic stats line said pending 5, the segment written right after it held those 5
        a = prep().split("\n")[3].replace("pending 0", "pending 5")
        seg = "[kk-archive] segment written (periodic): 5 pipelines, 0.16 MiB, serialize 8.9 ms, reopen 0.1 ms: /x/seg-1.mtl4a"
        self.assertTrue(self.ok(prep(arch=a + "\n" + seg)))
        self.assertFalse(self.ok(prep(arch=a + "\n" + seg.replace(": 5 pipelines", ": 4 pipelines"))))
        self.assertFalse(self.ok(prep(arch=seg + "\n" + a)))                      # a segment BEFORE the stats line does not count
        self.assertTrue(self.ok(prep(arch=a, extra="Close: KosmicKrisp archive flush wrote 5 pipelines in 333 ms (global namespace)")))

    def test_unfinished_prepare_and_incomplete_progress_fail(self):
        self.assertFalse(self.ok(prep(done="")))
        self.assertFalse(self.ok(prep(prog="KYTY_EVENT: prepare-progress frame=0 t=9 phase=compute shaders=100/100 pipelines=57/57 compute=12/20")))
        self.assertFalse(self.ok(prep(extra="prepare: Metal shaders: 40 compiled, 2 failed to compile (x)")))


class GameRun(unittest.TestCase):
    def ok(self, t, allow=None):
        return G.judge_game(t, allow)[0]

    def test_zero_compiles_passes(self):
        self.assertTrue(self.ok(game()))

    def test_each_kind_of_live_compile_fails(self):
        a = game().split("\n")[2]
        self.assertFalse(self.ok(game(shader="Shader precompile: done, 100/100: 12 compiled, 78 reloaded, 10 present, 0 skipped, 0 failed, 1.0 s")))
        self.assertFalse(self.ok(game(arch=a.replace("compiled 0", "compiled 17"))))
        self.assertFalse(self.ok(game(arch=a.replace("libraries 0", "libraries 11"))))
        self.assertFalse(self.ok(game(extra="[kk-metallib] miss ab 1.0 ms (2562 B msl, hits 4 misses 1)")))
        self.assertFalse(self.ok(game(extra="Compute prewarm: 3 requested, 2 built and published (1 ms), 0 dropped (x), 1 failed; 0 requested")))

    def test_launch_compute_prewarm_is_an_archive_load_not_a_compile(self):
        # v1.4.5 playtest: the launch replay requested and built 170 compute pipelines while KK compiled 0 (all archive hits)
        line = "Compute prewarm: 170 requested, 170 built and published (237.9 ms), 0 dropped (a dispatch built it first), 0 failed; 0 requested ahead"
        self.assertTrue(self.ok(game(extra=line)))
        a = game().split("\n")[2]                                   # a compute pipeline that really compiled is in KK's compiled count
        self.assertFalse(self.ok(game(extra=line, arch=a.replace("compiled 0", "compiled 1"))))
        self.assertIn("compute prewarm requests 170", "\n".join(G.judge_game(game(extra=line))[1]))

    def test_no_launch_or_no_stats_fails(self):
        self.assertFalse(self.ok(game(launch="")))
        self.assertFalse(self.ok(game(arch="")))

    def test_allowlist_covers_exactly_its_count_and_is_printed(self):
        t = game(arch=game().split("\n")[2].replace("compiled 0", "compiled 17"))
        allow = {"game_pipelines_compiled": (17, "outdated binding hashes")}
        self.assertTrue(self.ok(t, allow))
        self.assertFalse(self.ok(t.replace("compiled 17", "compiled 18"), allow))
        out = "\n".join(G.judge_game(t, allow)[1])
        self.assertIn("ALLOWLIST: 1 entries, 17 allowed", out)
        self.assertIn("outdated binding hashes", out)
        self.assertIn("ALLOWLIST: 0 entries", "\n".join(G.judge_game(game())[1]))

    def test_astro_real_gate_b_numbers_fail_without_allowlist(self):    # v145gate_b: 24 shaders, 11 libraries, 17 pipelines compiled
        t = game(shader="Shader precompile: done, 1644/1644: 24 compiled, 1295 reloaded, 325 present, 0 skipped, 0 failed, 0.8 s",
                 arch="[kk-archive] stats (sigterm): libraries 11 (11 slow, 16353 ms), pipelines archive-hit 2931 (9796 ms) compiled 17 (17 slow, 11760 ms), pending 0, x")
        self.assertFalse(self.ok(t))
        self.assertFalse(self.ok(t, {"game_pipelines_compiled": (17, "r")}))


class Allowlists(unittest.TestCase):
    def test_every_shipped_allowlist_parses_with_reasons(self):
        files = glob.glob(os.path.join(G.ALLOW_DIR, "*.tsv"))
        self.assertTrue(files)
        for f in files:
            # a file without rows is the goal state (zero allowed compiles); what it holds must parse, each row with its reason
            self.assertIsInstance(G.read_allow(f), dict, f)
        self.assertEqual(G.read_allow(os.path.join(G.ALLOW_DIR, "PPSA21564.tsv")), {})   # 2026-11-30: ASTRO needs no exception

    def test_row_without_reason_or_unknown_kind_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            for row in ("game_pipelines_compiled\t3\t\n", "game_pipelines_compiled\t3\n", "bogus\t1\twhy\n", "game_pipelines_compiled\tx\twhy\n"):
                p = os.path.join(d, "a.tsv")
                open(p, "w").write(row)
                with self.assertRaises(ValueError):
                    G.read_allow(p)

    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "run.out")
            open(p, "w").write(game())
            self.assertEqual(G.main(["game", p]), 0)
            open(p, "w").write(game(launch=""))
            self.assertEqual(G.main(["game", p]), 1)
            self.assertEqual(G.main(["game", os.path.join(d, "none")]), 2)
            self.assertEqual(G.main([]), 2)


class Pad(unittest.TestCase):
    def test_kyty_route_passes_on_its_own_lines(self):
        t = "[pad] kyty-host: scripted pad on port 0 (81 events)\nNPS5_PAD_LOG=1\nkyty-host script: press cross\n"
        self.assertEqual(P.judge(t)[:2], (True, "kyty"))

    def test_kyty_route_without_astro_lines_is_not_a_failure(self):
        self.assertTrue(P.judge("[pad] kyty-host: scripted pad on port 0 (81 events)")[0])

    def test_kyty_pad_log_without_consumed_lines_fails(self):
        self.assertFalse(P.judge("[pad] kyty-host: scripted pad on port 0 (81 events)\nNPS5_PAD_LOG=1\n")[0])
        self.assertFalse(P.judge("[pad] kyty-host: scripted pad on port 0 (0 events)")[0])

    def test_astro_route(self):
        att = "ASTROHYBRID_PAD_VIRTUAL: virtual ps5 pad attached\n"
        good = att + "[pad] motion status: live=yes sdl_queued=3 unrouted=0\n"
        self.assertEqual(P.judge(good)[:2], (True, "astro"))
        self.assertFalse(P.judge(att + "[pad] motion status: live=yes sdl_queued=3 unrouted=2\n")[0])
        self.assertFalse(P.judge(att + "[pad] motion status: live=no sdl_queued=3 unrouted=0\n")[0])

    def test_no_evidence_fails(self):
        self.assertEqual(P.judge("nothing")[:2], (False, "unknown"))


if __name__ == "__main__":
    unittest.main()
