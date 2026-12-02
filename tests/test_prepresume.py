#!/usr/bin/env python3
"""prepresume (v1.4.6): `nps5 cache prepare` continues an interrupted prepare instead of wiping it (scripts/nps5lib/prepstate.py,
cache.cmd_prepare). Synthetic data only: a simulated Kyty + KosmicKrisp (Sim) plays every prepare run and the library builder on files
in the cache dir, and counts each unit of work (program translation, library compiled from source, pipeline compiled, metallib built).
The prepare is killed before every single unit in turn; the resumed prepare must then do exactly the work an uninterrupted prepare
does (nothing twice). A list / fingerprint change or a torn / edited record restarts clean. No title, no GPU."""
import json, collections, io, os, shutil, subprocess, sys, tempfile, threading, time, unittest, warnings
warnings.simplefilter("ignore", ResourceWarning)
from contextlib import redirect_stdout, redirect_stderr
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "scripts", "nps5lib"))
import cache  # noqa: E402
import prepstate  # noqa: E402
from test_cache import make  # noqa: E402

TID = "PPSA00001"
N = 6                                    # list pipelines p0..p5, shader k0..k5 each


class Killed(BaseException):
    """The prepare process ends here (the player quit / a SIGTERM): nothing after it runs."""


class Sim:
    """Kyty + KosmicKrisp on files. Every run replays the whole list (Kyty: a `preparing` stamp = Resume = replay all as cache hits):
    a program not in programs.bin is translated, a library without a metallib is compiled from source unless the OS Metal cache
    (oscache, in the dir: the prepare's wipe removes it) has it and its text is collected (.metal, then .opts), a pipeline not in the
    archive under its library origin (src / lib) is compiled. From the second pass on (metallibs present) one extra shader kx is met
    (the generated kernel of a real prepare): compiled from source there, the final archive pass rebuilds it from its metallib.
    Everything is on disk at once (Kyty / KK flush on SIGTERM). kill_at = the unit number before which the process dies."""
    def __init__(self, cdir, rd, kill_at=None, torn_opts=False):
        self.cdir, self.rd, self.kill_at, self.torn_opts = cdir, rd, kill_at, torn_opts
        self.work, self.n = collections.Counter(), 0
        self.cmds = []

    def unit(self, what):
        if self.kill_at is not None and self.n >= self.kill_at:
            raise Killed(what)
        self.n += 1
        self.work[what] += 1

    def _set(self, name):
        p = os.path.join(self.cdir, name)
        return set(open(p).read().split()) if os.path.isfile(p) else set()

    def _add(self, name, item):
        p = os.path.join(self.cdir, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "a") as f:
            f.write(item + "\n")

    def replay(self, cmd):
        lcd = os.path.join(self.cdir, "kk-libcache")
        os.makedirs(self.rd, exist_ok=True)
        out, err = open(os.path.join(self.rd, "run.out"), "w"), open(os.path.join(self.rd, "run.err"), "w")
        try:
            libs_present = os.path.isdir(lcd + "/lib") and any(f.endswith(".metallib") for f in os.listdir(lcd + "/lib"))
            items = [("p%d" % i, "k%d" % i) for i in range(N)] + ([("px", "kx")] if libs_present else [])
            src_libs, hits, compiled = 0, 0, 0
            for i, (p, k) in enumerate(items):
                if k not in self._set(TID + ".programs.bin"):
                    self.unit("translate " + k); self._add(TID + ".programs.bin", k)
                origin = "lib" if os.path.isfile("%s/lib/%s.metallib" % (lcd, k)) else "src"
                if origin == "src":
                    src_libs += 1
                    if k not in self._set("oscache"):
                        self.unit("srclib " + k); self._add("oscache", k)
                    m = "%s/msl/%s.metal" % (lcd, k)
                    if not os.path.exists(m):
                        os.makedirs(lcd + "/msl", exist_ok=True)
                        open(m, "w").write("msl " + k)
                        opts = "msl=20000\nmath=0\nfp=1\nstamp=s1\n"
                        open("%s/msl/%s.opts" % (lcd, k), "w").write(opts[:9] if self.torn_opts and k == "k0" else opts)
                if "%s:%s" % (p, origin) in self._set("kk-archive/entries"):
                    hits += 1
                else:
                    self.unit("pipeline %s:%s" % (p, origin)); self._add("kk-archive/entries", "%s:%s" % (p, origin)); compiled += 1
                out.write("Pipeline replay: %d/%d (%d%%): %d built\n" % (i + 1, len(items), 100 * (i + 1) // len(items), i + 1)); out.flush()
            err.write("[kk-archive] stats: libraries %d (0 slow, 0 ms), pipelines archive-hit %d (0 ms) compiled %d (0 slow, 0 ms)\n" % (src_libs, hits, compiled))
        finally:
            out.close(); err.close()
        return 0

    def build(self, lcd, env):
        store = env.get("NPS5_METALLIB_STORE") or ""
        os.makedirs(lcd + "/lib", exist_ok=True)
        for fn in sorted(os.listdir(lcd + "/msl")) if os.path.isdir(lcd + "/msl") else []:
            if not fn.endswith(".metal"):
                continue
            k = fn[:-6]
            if os.path.isfile("%s/lib/%s.metallib" % (lcd, k)):
                continue
            if not prepstate.opts_complete("%s/msl/%s.opts" % (lcd, k)):
                continue                                               # the real builder skips a cut-off options file too
            if store and os.path.isfile("%s/%s.metallib" % (store, k)):
                shutil.copyfile("%s/%s.metallib" % (store, k), "%s/lib/%s.metallib" % (lcd, k)); continue
            self.unit("metallib " + k)
            open("%s/lib/%s.metallib" % (lcd, k), "w").write("lib " + k)
            if store:
                os.makedirs(store, exist_ok=True); shutil.copyfile("%s/lib/%s.metallib" % (lcd, k), "%s/%s.metallib" % (store, k))
        return 0

    def __call__(self, cmd, env=None, capture=False):
        if capture:
            return 0, "  shaders %d\n  permutations %d, pipelines %d\n" % (N, N, N)
        self.cmds.append(cmd)
        if cmd[0] == "bash":
            return self.build(cmd[2], env or {})
        return self.replay(cmd)


class T(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(); self.env = make(self.tmp)
        self.env["NPS5_KK_LIBCACHE_BUILD"] = os.path.join(HERE, "test_cache.py")     # any file: Sim plays the builder
        self.env["NPS5_CACHE_COMPRESS"] = "0"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def ctx(self):
        return cache.context(TID, dict(self.env))

    def rd(self):
        return os.path.join(self.env["NPS5_SCRATCH"], "runs", TID, "cache-prepare")

    def prepare(self, sim, *extra):
        out, err = io.StringIO(), io.StringIO()
        killed = None
        with redirect_stdout(out), redirect_stderr(err):
            try:
                rc = cache.main(["prepare", TID] + list(extra), dict(self.env), sim)
            except Killed as e:
                rc, killed = None, str(e)
        return rc, out.getvalue(), killed

    def baseline(self, *extra):
        """The work of one uninterrupted prepare on an empty cache (and the number of its units)."""
        sim = Sim(self.ctx().dir, self.rd())
        rc, out, _ = self.prepare(sim, *extra)
        self.assertEqual(rc, 0, out)
        shutil.rmtree(os.path.join(self.env["NPS5_SCRATCH"], "cache"), ignore_errors=True)
        return sim.work, sim.n

    # ---- the core property: a kill before ANY unit of work, then a resume, does the same work as one uninterrupted prepare
    def test_kill_at_every_unit_then_resume_repeats_no_work(self):
        base, total = self.baseline("--no-warm")
        self.assertEqual(base["translate k0"], 2)          # pass 2 starts from a wiped dir (programs.bin too): as before v1.4.6
        self.assertEqual(base["pipeline px:src"] + base["pipeline px:lib"] + base["metallib kx"], 3)   # pass 2 met kx, the final pass rebuilt it
        stages = set()
        for kill in range(total):
            shutil.rmtree(os.path.join(self.env["NPS5_SCRATCH"], "cache"), ignore_errors=True)
            c = self.ctx()
            s1 = Sim(c.dir, self.rd(), kill_at=kill)
            rc, out, killed = self.prepare(s1, "--no-warm")
            self.assertIsNotNone(killed, "kill %d" % kill)
            stages.add(prepstate.read(c.dir)["stage"])
            s2 = Sim(c.dir, self.rd())
            rc, out2, _ = self.prepare(s2, "--no-warm")
            self.assertEqual(rc, 0, out2)
            self.assertEqual(s1.work + s2.work, base, "kill before unit %d (%s): repeated or missing work" % (kill, killed))
            self.assertIn("is continued", out2)
            self.assertEqual(cache.status(self.ctx())[0], "prepared")
            kv = cache.read_kv(os.path.join(c.dir, "prepared.tsv"))
            self.assertEqual((kv["rc"], kv["resumed"]), ("0", "1"))
            self.assertEqual(prepstate.read(c.dir)["stage"], "done")
        self.assertEqual(stages, {"pass1", "pass1-done", "pass2", "pass2-done"})   # every stage was interrupted at least once

    def test_kill_twice_in_pass_1_keeps_the_best_progress_and_still_repeats_nothing(self):
        base, total = self.baseline("--no-warm")
        c = self.ctx()
        s1 = Sim(c.dir, self.rd(), kill_at=4); self.prepare(s1, "--no-warm")
        self.assertEqual(prepstate.read(c.dir)["stage"], "pass1")
        s2 = Sim(c.dir, self.rd(), kill_at=2); rc, out, killed = self.prepare(s2, "--no-warm")
        self.assertIsNotNone(killed)
        s3 = Sim(c.dir, self.rd()); rc, out, _ = self.prepare(s3, "--no-warm")
        self.assertEqual(rc, 0, out)
        self.assertEqual(s1.work + s2.work + s3.work, base)
        self.assertEqual(cache.read_kv(os.path.join(c.dir, "prepared.tsv"))["resumed"], "2")

    def test_a_pass_that_ends_with_an_error_code_is_resumed_too(self):
        # the window closed / SIGTERM: Kyty exits non-zero, nps5 itself goes on, writes prepared.tsv rc=1 and says how to continue
        c = self.ctx()
        sim = Sim(c.dir, self.rd())
        real = sim.replay
        def stopped(cmd):
            real(cmd)
            return 143
        sim.replay = stopped
        rc, out, _ = self.prepare(sim, "--no-warm")
        self.assertEqual(rc, 1)
        self.assertIn("continues from here (stage pass1)", out)
        self.assertEqual(cache.read_kv(os.path.join(c.dir, "prepared.tsv"))["rc"], "143")
        st, lines = cache.status(self.ctx())
        self.assertEqual(st, "partial")
        self.assertIn("stopped at stage pass1 (%d of %d already prepared)" % (N, N), "\n".join(lines))
        s2 = Sim(c.dir, self.rd()); rc, out, _ = self.prepare(s2, "--no-warm")
        self.assertEqual(rc, 0, out)
        self.assertEqual(sum(v for k, v in s2.work.items() if k.startswith(("translate", "srclib")) and "kx" not in k), N)   # pass 2's own translations only

    def test_a_repeatable_failure_is_resumed_twice_then_started_clean(self):
        """review (v1.4.6): a pass that fails the same way every time must not be resumed forever. The first attempt and two resumes
        fail at stage pass1 -> the next prepare starts clean; stops (143) never count."""
        c = self.ctx()
        def failing(sim):
            real = sim.replay
            def f(cmd):
                real(cmd); return 134          # a crash, every time
            sim.replay = f; return sim
        outs = []
        for _ in range(3):
            rc, out, _ = self.prepare(failing(Sim(c.dir, self.rd())), "--no-warm"); outs.append(out)
            self.assertEqual(rc, 1, out)
        self.assertNotIn("is continued", outs[0]); self.assertIn("is continued", outs[1]); self.assertIn("is continued", outs[2])
        rc, out, _ = self.prepare(Sim(c.dir, self.rd()), "--no-warm")
        self.assertEqual(rc, 0, out)
        self.assertIn("not resuming the earlier prepare: 3 attempts failed at stage pass1", out)
        self.assertNotIn("is continued", out)

    def test_stops_are_not_failures(self):
        c = self.ctx()
        for _ in range(4):
            sim = Sim(c.dir, self.rd()); real = sim.replay
            sim.replay = lambda cmd, real=real: (real(cmd), 143)[1]
            self.prepare(sim, "--no-warm")
        st = prepstate.read(c.dir)
        self.assertNotIn("fail_n", st)
        rc, out, _ = self.prepare(Sim(c.dir, self.rd()), "--no-warm")
        self.assertEqual(rc, 0, out); self.assertIn("is continued", out)

    def test_ctrl_c_is_a_stop_never_a_failure(self):
        """review round 2: Ctrl+C reaches the prepare as KeyboardInterrupt (no prepared.tsv, rc 1 before the fix); three of them at one
        stage must not count as failures, so the fourth prepare still continues."""
        c = self.ctx()
        for _ in range(3):
            sim = Sim(c.dir, self.rd()); real = sim.replay
            def interrupted(cmd, real=real):
                real(cmd); raise KeyboardInterrupt
            sim.replay = interrupted
            with self.assertRaises(KeyboardInterrupt):
                with redirect_stdout(io.StringIO()):
                    cache.main(["prepare", TID, "--no-warm"], dict(self.env), sim)
        self.assertNotIn("fail_n", prepstate.read(c.dir) or {})
        rc, out, _ = self.prepare(Sim(c.dir, self.rd()), "--no-warm")
        self.assertEqual(rc, 0, out); self.assertIn("is continued", out)

    def test_a_pass_whose_run_json_says_interrupted_is_a_stop(self):
        """nps5 run returns 1 when the runner itself was stopped; its run.json verdict INTERRUPTED marks the stop."""
        c = self.ctx()
        for _ in range(3):
            sim = Sim(c.dir, self.rd()); real = sim.replay
            def stopped(cmd, real=real, rd=self.rd()):
                real(cmd); os.makedirs(rd, exist_ok=True)
                with open(os.path.join(rd, "run.json"), "w") as f: json.dump({"verdict": "INTERRUPTED", "rc": None}, f)
                return 1
            sim.replay = stopped
            self.prepare(sim, "--no-warm")
        self.assertNotIn("fail_n", prepstate.read(c.dir) or {})
        # the same rc 1 with a CRASH verdict is a failure
        sim = Sim(c.dir, self.rd()); real = sim.replay
        def crashed(cmd, real=real, rd=self.rd()):
            real(cmd)
            with open(os.path.join(rd, "run.json"), "w") as f: json.dump({"verdict": "CRASH", "rc": -11}, f)
            return 1
        sim.replay = crashed; self.prepare(sim, "--no-warm")
        self.assertEqual(prepstate.read(c.dir).get("fail_n"), "1")

    def _one_pass_run_json(self, verdict, rc, ret):
        sim = Sim(self.ctx().dir, self.rd()); real = sim.replay
        def f(cmd, real=real, rd=self.rd()):
            real(cmd); os.makedirs(rd, exist_ok=True)
            with open(os.path.join(rd, "run.json"), "w") as fh: json.dump({"verdict": verdict, "rc": rc}, fh)
            return ret
        sim.replay = f; self.prepare(sim, "--no-warm")

    def test_watcher_verdicts_are_failures_whatever_the_rc(self):
        """review round 3: the watcher ends a hung title with SIGTERM (rc -15): EARLY_STALL and TIMEOUT count as failures."""
        c = self.ctx()
        self._one_pass_run_json("EARLY_STALL", -15, 1)
        self.assertEqual(prepstate.read(c.dir).get("fail_n"), "1")
        self._one_pass_run_json("TIMEOUT", -15, 143)
        self.assertEqual(prepstate.read(c.dir).get("fail_n"), "2")

    def test_an_old_interrupted_run_json_does_not_mask_a_refused_pass(self):
        """A pass refused before it ran (rc 2, e.g. no ICD manifest) writes no run.json: an earlier INTERRUPTED one must not count."""
        c = self.ctx()
        self._one_pass_run_json("INTERRUPTED", None, 1)
        self.assertNotIn("fail_n", prepstate.read(c.dir) or {})
        old = os.path.join(self.rd(), "run.json"); os.utime(old, (time.time() - 3600, time.time() - 3600))
        sim = Sim(c.dir, self.rd())
        sim.replay = lambda cmd: 2
        self.prepare(sim, "--no-warm")
        self.assertEqual(prepstate.read(c.dir).get("fail_n"), "1")

    def test_pass_stopped_table(self):
        """review round 4: an external SIGTERM/SIGINT (CRASH with a stop rc, no watcher verdict) and a window close (DONE_FIXED rc 0)
        are stops; a real crash, the time cap and every watcher verdict are failures."""
        stop = [("INTERRUPTED", None), ("INTERRUPTED", 1), ("CRASH", -15), ("CRASH", 143), ("CRASH", -2), ("CRASH", 130),
                ("DONE_FIXED", 0), ("DONE_UNTIL", 0)]
        fail = [("CRASH", 139), ("CRASH", -11), ("CRASH", -6), ("DONE_FIXED", 124), ("FAIL_RC1", 1), ("EARLY_STALL", -15),
                ("EARLY_BLACK", -15), ("TIMEOUT", -15), ("TIMEOUT", 124), ("ENDED_EARLY", 0), ("LOADED_MISMATCH", 0), ("DUMP_MODIFIED", 0),
                ("ERROR", 1), (None, None)]
        for v, rc in stop:
            self.assertTrue(cache.pass_stopped(v, rc), (v, rc))
        for v, rc in fail:
            self.assertFalse(cache.pass_stopped(v, rc), (v, rc))

    def test_external_sigterm_stops_never_reset_the_prepare(self):
        c = self.ctx()
        for _ in range(3):
            self._one_pass_run_json("CRASH", -15, 143)
        self.assertNotIn("fail_n", prepstate.read(c.dir) or {})
        self._one_pass_run_json("CRASH", -11, 139)
        self.assertEqual(prepstate.read(c.dir).get("fail_n"), "1")

    def test_a_window_close_is_not_a_failure(self):
        """The USER's window close ended cleanly in the 2026-12-01 playtests (\"the library asked to exit (code 0)\", DONE_FIXED, rc 0).
        A prepare pass that ends that way and still leaves the prepare unfinished is a stop."""
        c = self.ctx()
        sim = Sim(c.dir, self.rd())
        real = sim.replay
        def closed(cmd, real=real, rd=self.rd()):
            os.makedirs(rd, exist_ok=True)       # closed before the replay did anything: Kyty exits 0, nothing was built
            with open(os.path.join(rd, "run.json"), "w") as fh: json.dump({"verdict": "DONE_FIXED", "rc": 0}, fh)
            return 0
        sim.replay = closed
        rc, out, _ = self.prepare(sim, "--no-warm")
        # either the prepare goes on (rc 0: the pass "succeeded") or it ends unfinished: never a counted failure
        self.assertNotIn("fail_n", prepstate.read(c.dir) or {}, out)
        if rc:
            self.assertNotIn("fail_n", prepstate.read(c.dir) or {}, out)
        rc, out, _ = self.prepare(Sim(c.dir, self.rd()), "--no-warm")
        self.assertEqual(rc, 0, out)

    def test_note_failure_counts_per_stage(self):
        st = {"stage": "pass1"}
        a = prepstate.note_failure(st, 1); self.assertEqual((a["fail_stage"], a["fail_n"]), ("pass1", "1"))
        b = prepstate.note_failure(a, 1); self.assertEqual(b["fail_n"], "2")
        c = prepstate.note_failure(dict(b, stage="pass2"), 1); self.assertEqual((c["fail_stage"], c["fail_n"]), ("pass2", "1"))
        self.assertIsNone(prepstate.note_failure(b, 0)); self.assertIsNone(prepstate.note_failure(b, 143))
        self.assertIsNone(prepstate.note_failure({"stage": "done"}, 1))
        self.assertEqual(prepstate.resume_point(dict(b, fail_n="3", list="l", fp="f"), "l", "f")[0], None)
        self.assertEqual(prepstate.resume_point(dict(b, list="l", fp="f"), "l", "f")[0], "pass1")

    # ---- the card: a resumed pass names how far the stopped one got; the force word rebuilds what the archive flush may have lost
    def test_resumed_pass_carries_the_card_note_and_the_force_word(self):
        c = self.ctx()
        self.prepare(Sim(c.dir, self.rd(), kill_at=7), "--no-warm")          # pass 1: 6 translations + ... -> in pass 1, p0..p1 done
        st = prepstate.read(c.dir)
        self.assertEqual(st["stage"], "pass1")
        s2 = Sim(c.dir, self.rd()); rc, out, _ = self.prepare(s2, "--no-warm")
        first = s2.cmds[0]
        note = [w for w in first if w.startswith("KYTY_PREPARE_CARD_NOTE=")]
        self.assertEqual(note, ["KYTY_PREPARE_CARD_NOTE=resuming (%s of %s already prepared)" % (st["p1_done"], N)])
        self.assertIn("KYTY_PIPELINE_JOURNAL_FORCE=1", first)
        self.assertIn("prepare: resuming pass 1 (%s of %d already prepared)" % (st["p1_done"], N), out)
        later = [w for cmd in s2.cmds[1:] for w in cmd if w.startswith("KYTY_PREPARE_CARD_NOTE=")]
        self.assertEqual(later, [])                                           # only the resumed pass shows it
        self.assertFalse(any("KYTY_PREPARE_CARD_NOTE" in w for cmd in Sim(c.dir, self.rd()).cmds for w in cmd))

    def test_a_clean_prepare_passes_no_resume_words(self):
        c = self.ctx(); sim = Sim(c.dir, self.rd())
        self.prepare(sim, "--no-warm")
        for cmd in sim.cmds[:2]:
            self.assertFalse(any(w.startswith(("KYTY_PREPARE_CARD_NOTE", "KYTY_PIPELINE_JOURNAL_FORCE")) for w in cmd), cmd)

    # ---- clean restarts
    def _interrupt_stable(self, kill=10):
        self.env["NPS5_CACHE_STABLE_DIR"] = "1"                                # the dir survives a list / stack change (ASTRO's profile)
        c = self.ctx()
        self.prepare(Sim(c.dir, self.rd(), kill_at=kill), "--no-warm")
        self.assertIn(prepstate.read(c.dir)["stage"], prepstate.RESUMABLE)
        return c

    def _assert_clean(self, c, out, sim):
        self.assertNotIn("is continued", out)
        self.assertEqual(sim.work["translate k0"], 2, out)                    # started over: everything once more
        self.assertEqual(sim.work["pipeline p0:src"], 1)
        self.assertEqual(prepstate.read(c.dir)["stage"], "done")

    def test_list_change_restarts_clean(self):
        c = self._interrupt_stable()
        open(c.list_path, "ab").write(b"one more\n")
        c2 = self.ctx(); self.assertEqual(c2.dir, c.dir)
        sim = Sim(c.dir, self.rd()); rc, out, _ = self.prepare(sim, "--no-warm")
        self.assertIn("not resuming the earlier prepare: the pipeline list changed", out)
        self._assert_clean(c2, out, sim)

    def test_codegen_fingerprint_change_restarts_clean(self):
        c = self._interrupt_stable()
        self.env["NPS5_STACK_KYTY"] = "dddd444"                                # a new Kyty build
        sim = Sim(c.dir, self.rd()); rc, out, _ = self.prepare(sim, "--no-warm")
        self.assertIn("codegen stack or the prepare settings changed", out)
        self._assert_clean(c, out, sim)

    def test_prepare_setting_change_restarts_clean(self):
        c = self._interrupt_stable()
        self.env["NPS5_PREPARE_FINAL_PASS"] = "0"
        sim = Sim(c.dir, self.rd()); rc, out, _ = self.prepare(sim, "--no-warm")
        self._assert_clean(c, out, sim)

    def test_corrupt_or_partial_record_restarts_clean(self):
        for how in ("truncate", "edit", "garbage", "empty", "unknown-stage"):
            shutil.rmtree(os.path.join(self.env["NPS5_SCRATCH"], "cache"), ignore_errors=True)
            c = self._interrupt_stable()
            p = os.path.join(c.dir, prepstate.STATE_FILE)
            text = open(p).read()
            if how == "truncate":
                text = text[: len(text) // 2]
            elif how == "edit":
                text = text.replace("stage=", "stage=x", 1).replace("stage=x", "stage=", 1).replace("resumes=0", "resumes=7")
            elif how == "garbage":
                text = "\x00\x01 not a record\n"
            elif how == "empty":
                text = ""
            else:                                                             # a well-formed record of a stage this code does not know
                body = text.rpartition("check=")[0].replace("stage=pass", "stage=future")
                import hashlib
                text = body + "check=%s\n" % hashlib.sha256(body.encode()).hexdigest()
            open(p, "w").write(text)
            self.assertIsNone(prepstate.read(c.dir), how)
            sim = Sim(c.dir, self.rd()); rc, out, _ = self.prepare(sim, "--no-warm")
            self.assertEqual(rc, 0, out)
            self.assertIn("not resuming the earlier prepare", out, how)
            self._assert_clean(c, out, sim)

    def test_resume_off_wipes_as_before(self):
        c = self._interrupt_stable()
        self.env["NPS5_PREPARE_RESUME"] = "0"
        sim = Sim(c.dir, self.rd()); rc, out, _ = self.prepare(sim, "--no-warm")
        self.assertEqual(rc, 0, out)
        self.assertEqual(sim.work["translate k0"], 2)
        self.assertFalse(os.path.exists(os.path.join(c.dir, prepstate.STATE_FILE)))   # wiped, and nothing new written

    def test_a_finished_prepare_is_not_resumed(self):
        self.env["NPS5_METALLIB_STORE"] = ""                                   # (with the store pass 1 would load everything: pass 2 skipped)
        c = self.ctx(); self.prepare(Sim(c.dir, self.rd()), "--no-warm")
        sim = Sim(c.dir, self.rd()); rc, out, _ = self.prepare(sim, "--no-warm")
        self.assertNotIn("is continued", out); self.assertNotIn("not resuming", out)
        self.assertEqual(sim.work["translate k0"], 2)

    # ---- a text KosmicKrisp left without complete options is collected again, never built with guessed options
    def test_cut_off_options_are_dropped_and_collected_again(self):
        c = self.ctx()
        self.prepare(Sim(c.dir, self.rd(), kill_at=4, torn_opts=True), "--no-warm")
        msl = os.path.join(c.dir, "kk-libcache", "msl")
        self.assertTrue(os.path.isfile(msl + "/k0.metal")); self.assertFalse(prepstate.opts_complete(msl + "/k0.opts"))
        rc, out, _ = self.prepare(Sim(c.dir, self.rd()), "--no-warm")
        self.assertEqual(rc, 0, out)
        self.assertIn("1 collected shader texts were cut off", out)
        self.assertTrue(prepstate.opts_complete(msl + "/k0.opts"))
        self.assertTrue(os.path.isfile(os.path.join(c.dir, "kk-libcache", "lib", "k0.metallib")))

    def test_warm_starts_after_a_resume(self):
        c = self.ctx()
        self.prepare(Sim(c.dir, self.rd(), kill_at=3))
        sim = Sim(c.dir, self.rd()); rc, out, _ = self.prepare(sim)
        self.assertEqual(rc, 0, out)
        self.assertEqual(cache.read_kv(os.path.join(c.dir, "prepared.tsv"))["warm"], "2")
        tags = [cmd[cmd.index("--tag") + 1] for cmd in sim.cmds if cmd[0] != "bash"]
        self.assertEqual(tags[-2:], ["cache-warm-1", "cache-warm-2"])

    def test_metal_step_reads_the_seen_lines_of_every_pass_1_attempt(self):
        p = os.path.join(self.tmp, "kk.log")
        cache.keep_kk_lines("x\n[kk-mslinject] seen 0123456789abcdef len=10 vertex\nPipeline replay: 1/2\n", p)
        cache.keep_kk_lines("[kk-mslinject] seen fedcba9876543210 len=20 vertex\n", p)
        self.assertEqual(open(p).read().count("[kk-mslinject] seen"), 2)
        self.assertEqual(cache.metalmod.seen_vertex_lens(open(p).read()), {"0123456789abcdef": 10, "fedcba9876543210": 20})


class State(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_roundtrip_and_json_fields(self):
        prepstate.write(self.d, dict(stage="libs-done", list="L", fp="F", mst={"written": 3, "reasons": {"a": 1}}, nlib="5"))
        kv = prepstate.read(self.d)
        self.assertEqual((kv["stage"], kv["mst"], kv["nlib"], kv["version"]), ("libs-done", {"written": 3, "reasons": {"a": 1}}, "5", "1"))
        self.assertEqual(prepstate.resume_point(kv, "L", "F"), ("libs-done", "stage libs-done"))
        self.assertIsNone(prepstate.resume_point(kv, "L2", "F")[0])
        self.assertIsNone(prepstate.resume_point(kv, "L", "F2")[0])
        prepstate.write(self.d, dict(kv, stage="done"))
        self.assertIsNone(prepstate.resume_point(prepstate.read(self.d), "L", "F")[0])
        self.assertIsNone(prepstate.resume_point(None, "L", "F")[0])
        with self.assertRaises(ValueError):
            prepstate.write(self.d, dict(stage="nope"))

    def test_every_byte_cut_is_rejected(self):
        prepstate.write(self.d, dict(stage="pass2", list="L", fp="F", p2_done="9", p2_total="12"))
        p = os.path.join(self.d, prepstate.STATE_FILE)
        full = open(p).read()
        for n in range(len(full)):
            open(p, "w").write(full[:n])
            self.assertIsNone(prepstate.read(self.d), n)
        open(p, "w").write(full)
        self.assertEqual(prepstate.read(self.d)["stage"], "pass2")

    def test_fingerprint_follows_identity_words_and_flags_not_the_list(self):
        ident = dict(list="a", kyty="k", kk="kk", ps5recomp="r", hw="h")
        f = prepstate.fingerprint(ident, [("A", "1")], {"single": 0})
        self.assertEqual(f, prepstate.fingerprint(dict(ident, list="b"), [("A", "1")], {"single": 0}))
        self.assertEqual(f, prepstate.fingerprint(ident, [("A", "1"), ("A", "1")], {"single": 0}))
        for other in (prepstate.fingerprint(dict(ident, kyty="k2"), [("A", "1")], {"single": 0}),
                      prepstate.fingerprint(ident, [("A", "2")], {"single": 0}),
                      prepstate.fingerprint(ident, [("A", "1")], {"single": 1})):
            self.assertNotEqual(f, other)

    def test_opts_and_sanitize(self):
        m = os.path.join(self.d, "msl"); os.makedirs(m)
        cases = {"good": "msl=20000\nmath=0\nfp=1\nstamp=s\n", "cut": "msl=20000\nmath=0\nfp=1\nstamp=s", "short": "msl=20000\nmath=0\n", "none": None}
        for k, t in cases.items():
            open(os.path.join(m, k + ".metal"), "w").write("src")
            if t is not None:
                open(os.path.join(m, k + ".opts"), "w").write(t)
        open(os.path.join(m, "x.metal.tmp123"), "w").write("partial")      # KK's own tmp: not a text, left alone
        self.assertEqual(sorted(prepstate.sanitize_msl(m)), ["cut", "none", "short"])
        self.assertEqual(sorted(os.listdir(m)), ["good.metal", "good.opts", "x.metal.tmp123"])
        self.assertEqual(prepstate.sanitize_msl(os.path.join(self.d, "missing")), [])

    def test_card_note(self):
        self.assertEqual(prepstate.card_note("2207", "3952"), "resuming (2207 of 3952 already prepared)")
        self.assertEqual(prepstate.card_note(5000, 3952), "resuming (3952 of 3952 already prepared)")
        for d, t in ((0, 10), (None, 10), ("x", 10), (3, 0)):
            self.assertEqual(prepstate.card_note(d, t), "")
        self.assertEqual(cache.replay_counts("[1] Pipeline replay: 512/1544 (33%): 500 built"), (512, 1544))
        self.assertIsNone(cache.replay_counts("Shader precompile: 3/9"))

    def test_store_feeder_runs_store_only_and_ends_a_running_build(self):
        env = make(self.d); env["NPS5_KK_LIBCACHE_BUILD"] = os.path.abspath(__file__); env["NPS5_PREPARE_FEED_STORE_JOBS"] = "3"
        ctx = cache.context(TID, env)
        seen = []
        class P:
            def __init__(self, cmd, env=None, **kw):
                seen.append((cmd, env)); self.pid, self.ended = -1, threading.Event()
            def poll(self): return None if not self.ended.is_set() else 0
            def wait(self, timeout=None): self.ended.wait(timeout); return 0
            def terminate(self): self.ended.set()
        f = cache.StoreFeeder(ctx, "/lc", "/store", popen=P, every=0.01)
        f.start(); time.sleep(0.2); f.finish()
        self.assertFalse(f.is_alive())
        self.assertEqual(f.runs, 1)                                            # the first build was still running: ended, no second one
        cmd, benv = seen[0]
        self.assertEqual(cmd[2:], ["/lc", "3"])
        self.assertEqual((benv["NPS5_LIBCACHE_STORE_ONLY"], benv["NPS5_METALLIB_STORE"]), ("1", "/store"))
        self.assertFalse(cache.feed_store_enabled({})); self.assertTrue(cache.feed_store_enabled({"NPS5_PREPARE_FEED_STORE": "1"}))


class Builder(unittest.TestCase):
    """scripts/kk-libcache-build.sh with a fake Metal toolchain (xcrun -> scripts that copy the text)."""
    def setUp(self):
        self.d = tempfile.mkdtemp()
        b = os.path.join(self.d, "bin"); os.makedirs(b)
        open(b + "/xcrun", "w").write('#!/bin/bash\ncase "$*" in *" metal") echo %s/fmetal;; *metallib) echo %s/fmetallib;; esac\n' % (b, b))
        open(b + "/fmetal", "w").write('#!/bin/bash\n[ "$1" = --version ] && { echo fake metal; exit 0; }\nwhile [ $# -gt 0 ]; do case $1 in -o) o=$2; shift;; *.metal) i=$1;; esac; shift; done\n'
                                       'echo "$i" >> %s/compiled.log\ngrep -q FAIL "$i" && exit 1\necho "air $* $(cat "$i")" > "$o"\n' % self.d)
        open(b + "/fmetallib", "w").write('#!/bin/bash\ncp "$1" "$3"\n')
        for f in ("xcrun", "fmetal", "fmetallib"):
            os.chmod(os.path.join(b, f), 0o755)
        self.env = dict(os.environ, PATH=b + ":" + os.environ["PATH"])
        self.lc = os.path.join(self.d, "lc"); os.makedirs(self.lc + "/msl")
        self.store = os.path.join(self.d, "store")
        self.script = os.path.join(HERE, "..", "scripts", "kk-libcache-build.sh")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def text(self, k, opts="msl=20000\nmath=0\nfp=1\nstamp=s\n", src="kernel"):
        open("%s/msl/%s.metal" % (self.lc, k), "w").write(src)
        if opts is not None:
            open("%s/msl/%s.opts" % (self.lc, k), "w").write(opts)

    def run_b(self, **env):
        r = subprocess.run(["bash", self.script, self.lc, "2"], env=dict(self.env, **env), capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr

    def compiled(self):
        p = os.path.join(self.d, "compiled.log")
        return open(p).read().split() if os.path.isfile(p) else []

    def test_cut_off_options_are_skipped_not_guessed(self):
        self.text("good"); self.text("cut", opts="msl=20000\nmath=0\nfp=1\nstam"); self.text("none", opts=None)
        rc, out = self.run_b()
        self.assertEqual(rc, 0, out)
        self.assertEqual(sorted(os.listdir(self.lc + "/lib")), ["MANIFEST.txt", "good.metallib"])
        self.assertIn("2 skipped (options file cut off)", out)

    def test_each_metallib_reaches_the_store_and_a_rerun_builds_nothing(self):
        self.text("a"); self.text("b"); self.text("bad", src="FAIL")
        rc, out = self.run_b(NPS5_METALLIB_STORE=self.store)
        self.assertNotEqual(rc, 0)                                             # one text does not compile
        self.assertEqual(sorted(f for f in os.listdir(self.store) if f.endswith(".metallib")), ["a.metallib", "b.metallib"])
        n = len(self.compiled())
        rc, out = self.run_b(NPS5_METALLIB_STORE=self.store)
        self.assertEqual(len(self.compiled()), n + 1)                          # only the failing one is tried again
        shutil.rmtree(self.lc + "/lib")                                        # a dir started clean: the store gives the libraries back
        rc, out = self.run_b(NPS5_METALLIB_STORE=self.store)
        self.assertIn("2 from the store", out)
        self.assertEqual(len(self.compiled()), n + 2)                          # (the failing one again, nothing else)

    def test_store_only_leaves_lib_alone(self):
        self.text("a"); self.text("b")
        rc, out = self.run_b(NPS5_METALLIB_STORE=self.store, NPS5_LIBCACHE_STORE_ONLY="1")
        self.assertEqual(rc, 0, out)
        self.assertFalse(os.path.exists(self.lc + "/lib"))
        self.assertEqual(sorted(f for f in os.listdir(self.store) if f.endswith(".metallib")), ["a.metallib", "b.metallib"])
        n = len(self.compiled())
        rc, out = self.run_b(NPS5_METALLIB_STORE=self.store, NPS5_LIBCACHE_STORE_ONLY="1")
        self.assertEqual(len(self.compiled()), n)                              # already in the store
        rc, out = self.run_b(NPS5_METALLIB_STORE=self.store)                   # the library build after pass 1 clones them
        self.assertIn("2 from the store", out); self.assertEqual(len(self.compiled()), n)
        rc, out = self.run_b(NPS5_LIBCACHE_STORE_ONLY="1")                     # no store: nothing to do
        self.assertEqual(rc, 0); self.assertIn("needs NPS5_METALLIB_STORE", out)


if __name__ == "__main__":
    unittest.main()
