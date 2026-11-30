#!/usr/bin/env python3
"""shadergate: the shader-cache regression gates (v1.4.5, 2026-11-30). Reads Kyty run logs (run.out and run.err together); standard library only.

  shadergate.py prepare RUN_LOG... [--title ID] [--allow FILE]   judge a cache PREPARE run
  shadergate.py game    RUN_LOG... [--title ID] [--allow FILE]   judge the NEXT run of that title (zero live compiles)
RUN_LOG may be several files (run.out run.err): they are read in the order given. Exit 0 pass, 1 fail, 2 usage / bad allowlist.

prepare FAILS unless
  * every "Shader precompile: done, X/Y" line has 0 failed and 0 skipped (X == Y; compiled + reloaded + present == Y),
  * graphics pipelines: 0 failed, "not published" (skipped) <= GFX_SKIP_MAX (20; the 17 ASTRO outdated-binding-hash pipelines fit),
  * "Compute prewarm: N requested, N built and published, ... 0 failed",
  * the last "[kk-archive] stats" line has pending 0 (or that many written by the segment / close flush lines after it) and libraries 0 (libraries compiled from source),
  * "Prepare shaders: done" was reached, no "failed to compile" count > 0, and the last prepare-progress line is complete.
  (A progress counter that counts failures as done cannot hide them: the failed/skipped counters are read, not the X/X.)
game FAILS on ANY shader, pipeline or compute compile before the launch line or during the run: precompile "compiled" > 0, the last
  kk-archive stats "libraries" > 0 or pipelines "compiled" > 0, a "[kk-metallib]" miss, or a failed compute prewarm. ("Compute prewarm: N requested, N built" at launch is the list replay loading
  from the archive; a compute pipeline that really compiles is counted in the kk-archive "compiled" number.)
  The only exceptions are lines of the per-title allowlist scripts/gates/allow/<ID>.tsv (kind<TAB>max<TAB>reason; reason required);
  the gate prints the allowlist entry count and allowed total on every run so it cannot grow silently."""
import os, re, sys

GFX_SKIP_MAX = 20
HERE = os.path.dirname(os.path.abspath(__file__))
ALLOW_DIR = os.path.join(HERE, "..", "gates", "allow")
KINDS = {"prepare_shaders_skipped", "prepare_graphics_skipped", "game_shaders_compiled", "game_pipelines_compiled",
         "game_libraries_compiled", "game_compute_built", "game_metallib_miss"}

SHADER_DONE = re.compile(r"Shader precompile: done, (\d+)/(\d+): (\d+) compiled, (\d+) reloaded, (\d+) present, (\d+) skipped, (\d+) failed")
JOURNAL_DONE = re.compile(r"Pipeline journal: replay done after [\d.]+ s: (\d+) built .*?, (\d+) skipped as known, (\d+) with modules not published, (\d+) failed")
JOURNAL_RUN = re.compile(r"Pipeline journal: \d+ recorded this run; replay built (\d+) \(.*?\), skipped (\d+) known to the driver cache, (\d+) with modules not published, (\d+) failed")
REPLAY_PROG = re.compile(r"Pipeline replay: (\d+)/(\d+) \(\d+%\): (\d+) built, (\d+) known, (\d+) not published, (\d+) failed")
COMPUTE = re.compile(r"Compute prewarm: (\d+) requested, (\d+) built and published \([^)]*\), (\d+) dropped[^,]*, (\d+) failed")
ARCHIVE = re.compile(r"\[kk-archive\] stats \(([a-z]+)\): libraries (\d+) \(\d+ slow, \d+ ms\), pipelines archive-hit \d+ \(\d+ ms\) compiled (\d+) \(\d+ slow, \d+ ms\), pending (\d+)")
PROGRESS = re.compile(r"KYTY_EVENT: prepare-progress .*?shaders=(\d+)/(\d+) pipelines=(\d+)/(\d+) compute=(\d+)/(\d+)")
FAILED_TO_COMPILE = re.compile(r"(\d+) failed to compile")
METALLIB = re.compile(r"\[kk-metallib\] .*hits (\d+) misses (\d+)\)")
SEGMENT = re.compile(r"\[kk-archive\] segment written \([a-z]+\): (\d+) pipelines")
CLOSE_FLUSH = re.compile(r"Close: KosmicKrisp archive flush wrote (\d+) pipelines")
LAUNCH = re.compile(r"^Launch phase:|KYTY_EVENT: first-flip", re.M)


def read_allow(path):
    """-> {kind: (max, reason)}; ValueError on a bad row (a missing reason is refused)."""
    out = {}
    if not path or not os.path.exists(path):
        return out
    for n, line in enumerate(open(path, errors="replace"), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        f = line.rstrip("\n").split("\t")
        if len(f) < 3 or f[0] not in KINDS or not f[1].isdigit() or not f[2].strip():
            raise ValueError("%s:%d: need kind<TAB>max<TAB>reason with kind in %s" % (path, n, sorted(KINDS)))
        out[f[0]] = (int(f[1]), f[2].strip())
    return out


def flushed_after(a, text):
    """Pipelines KK wrote to its archive after the stats line a: the `segment written` lines that follow it (same log) plus Kyty's close
    flush. The periodic stats line is printed BEFORE the flush that empties `pending` (v1.4.5 prepare: pending 5, then a 5-pipeline
    segment; playtest: pending 42, then the close flush wrote 42), so its pending alone is not proof of an unsaved archive."""
    return sum(int(n) for n in SEGMENT.findall(text, a.end())) + sum(int(n) for n in CLOSE_FLUSH.findall(text))


def last(rx, text):
    m = None
    for m in rx.finditer(text):
        pass
    return m


def judge_prepare(text, allow=None):
    """-> (ok, lines). Pure."""
    allow = allow or {}
    bad, info = [], []
    cap = lambda k, d=0: allow.get(k, (d, ""))[0]
    done = SHADER_DONE.findall(text)
    if not done:
        bad.append("no 'Shader precompile: done, X/Y' line (the shader prepare never finished)")
    for x, y, comp, rel, pres, skip, fail in done:
        x, y, comp, rel, pres, skip, fail = map(int, (x, y, comp, rel, pres, skip, fail))
        if fail:
            bad.append("shaders: %d failed of %d" % (fail, y))
        if skip > cap("prepare_shaders_skipped"):
            bad.append("shaders: %d skipped of %d (allowed %d): requested != built" % (skip, y, cap("prepare_shaders_skipped")))
        if comp + rel + pres + skip + fail != y:
            bad.append("shaders: counters do not add up to the requested %d" % y)
        info.append("shaders %d requested: %d compiled, %d reloaded, %d present, %d skipped, %d failed" % (y, comp, rel, pres, skip, fail))
    m = last(JOURNAL_DONE, text) or last(JOURNAL_RUN, text)
    if m:
        built, _known, notpub, fail = map(int, m.groups())
    else:
        p = last(REPLAY_PROG, text)
        if not p:
            bad.append("no graphics pipeline result line (Pipeline journal: replay done / Pipeline replay: N/T)")
            built = notpub = fail = 0
        else:
            _, _, built, _known, notpub, fail = map(int, p.groups())
    if fail:
        bad.append("graphics pipelines: %d failed" % fail)
    gcap = cap("prepare_graphics_skipped", GFX_SKIP_MAX)
    if notpub > gcap:
        bad.append("graphics pipelines: %d skipped (modules not published), allowed %d" % (notpub, gcap))
    info.append("graphics: %d built, %d not published (allowed %d), %d failed" % (built, notpub, gcap, fail))
    c = last(COMPUTE, text)
    if not c:
        bad.append("no 'Compute prewarm: N requested, N built and published' line")
    else:
        req, blt, drop, fail = map(int, c.groups())
        if blt != req or fail:
            bad.append("compute prewarm: %d requested, %d built and published, %d failed" % (req, blt, fail))
        info.append("compute: %d requested, %d built, %d dropped, %d failed" % (req, blt, drop, fail))
    a = last(ARCHIVE, text)
    if not a:
        bad.append("no '[kk-archive] stats' line")
    else:
        _, libs, comp, pend = a.groups()
        later = flushed_after(a, text)
        if int(pend) > later:
            bad.append("kk-archive: last stats line has pending %s and only %d written after it (archive not flushed)" % (pend, later))
        if int(libs):
            bad.append("kk-archive: %s libraries compiled from source (build the metallibs first, then prepare)" % libs)
        info.append("kk-archive (last): pending %s (%d written after that line), libraries from source %s, pipelines compiled %s" % (pend, later, libs, comp))
    if "Prepare shaders: done" not in text:
        bad.append("'Prepare shaders: done' never printed (prepare did not finish)")
    for n in FAILED_TO_COMPILE.findall(text):
        if int(n):
            bad.append("%s failed to compile (Metal shaders/graphics)" % n)
    pr = last(PROGRESS, text)
    if pr:
        v = list(map(int, pr.groups()))
        if v[0] != v[1] or v[2] != v[3] or v[4] != v[5]:
            bad.append("last prepare-progress incomplete: shaders %d/%d pipelines %d/%d compute %d/%d" % tuple(v))
    return not bad, ["PASS" if not bad else "FAIL"] + ["  " + i for i in info] + ["  FAIL: " + b for b in bad]


def judge_game(text, allow=None):
    """-> (ok, lines). Pure. Any compile before the launch line or during the run fails unless the allowlist covers it."""
    allow = allow or {}
    bad, info = [], []
    cap = lambda k: allow.get(k, (0, ""))[0]
    if not LAUNCH.search(text):
        bad.append("no launch line ('Launch phase:' / first-flip): the run never started the game")
    sh = sum(int(m[2]) for m in SHADER_DONE.findall(text))
    shf = sum(int(m[6]) for m in SHADER_DONE.findall(text))
    if sh > cap("game_shaders_compiled") or shf:
        bad.append("shader compiles: %d compiled, %d failed before launch/in run (allowed %d)" % (sh, shf, cap("game_shaders_compiled")))
    a = last(ARCHIVE, text)
    libs = comp = 0
    if a:
        libs, comp = int(a.group(2)), int(a.group(3))
    else:
        bad.append("no '[kk-archive] stats' line: cannot prove 0 live compiles")
    if libs > cap("game_libraries_compiled"):
        bad.append("%d Metal libraries compiled from source (allowed %d)" % (libs, cap("game_libraries_compiled")))
    if comp > cap("game_pipelines_compiled"):
        bad.append("%d pipelines compiled live (allowed %d)" % (comp, cap("game_pipelines_compiled")))
    ml = last(METALLIB, text)
    miss = int(ml.group(2)) if ml else 0
    if miss > cap("game_metallib_miss"):
        bad.append("%d metallib misses (compiled from MSL source, allowed %d)" % (miss, cap("game_metallib_miss")))
    # "Compute prewarm: N requested, N built and published" at launch is the replay of the list's compute programs: on a prepared cache
    # every one is a KosmicKrisp archive hit (KK counts compute pipelines in the same `[kk-archive] stats` line, compiled vs archive-hit).
    # So the prewarm line is NOT a compile (v1.4.5 playtest: 170 requested/built at launch, KK compiled 0 then); a compute pipeline that
    # really compiled shows up in the stats "compiled" count above. Only a prewarm FAILURE is a finding here.
    reqs = COMPUTE.findall(text)
    live_c = sum(int(m[0]) for m in reqs)
    failed_c = sum(int(m[3]) for m in reqs)
    if failed_c:
        bad.append("compute prewarm: %d failed" % failed_c)
    info.append("live compiles: shaders %d, libraries %d, pipelines %d (compute included), metallib misses %d; compute prewarm requests %d (archive loads, not compiles)" % (sh, libs, comp, miss, live_c))
    total = sum(v[0] for v in allow.values())
    info.append("ALLOWLIST: %d entries, %d allowed compiles in total%s" % (len(allow), total, "".join("\n    %s max %d: %s" % (k, v[0], v[1]) for k, v in sorted(allow.items()))))
    return not bad, ["PASS" if not bad else "FAIL"] + ["  " + i for i in info] + ["  FAIL: " + b for b in bad]


def main(argv):
    if len(argv) < 2 or argv[0] not in ("prepare", "game"):
        print(__doc__); return 2
    mode, files, title, allow_path, i = argv[0], [], None, None, 1
    while i < len(argv):
        if argv[i] == "--title" and i + 1 < len(argv):
            title = argv[i + 1]; i += 2
        elif argv[i] == "--allow" and i + 1 < len(argv):
            allow_path = argv[i + 1]; i += 2
        else:
            files.append(argv[i]); i += 1
    if not files:
        print("usage: shadergate.py prepare|game RUN_LOG... [--title ID] [--allow FILE]"); return 2
    if allow_path is None and title:
        allow_path = os.path.join(ALLOW_DIR, title + ".tsv")
    try:
        allow = read_allow(allow_path)
        text = "".join(open(f, errors="replace").read() + "\n" for f in files)
    except (OSError, ValueError) as e:
        print("shadergate: %s" % e); return 2
    ok, lines = (judge_prepare if mode == "prepare" else judge_game)(text, allow)
    print("shadergate %s: " % mode + "\n".join(lines))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
