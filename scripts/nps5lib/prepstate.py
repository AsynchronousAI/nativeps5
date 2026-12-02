#!/usr/bin/env python3
"""prepresume (v1.4.6): the resume record of `nps5 cache prepare` (<cache dir>/prepare.state). Standard library only, no I/O beyond the
state file and the collected MSL dir it sanitizes.

A first prepare of a big list takes ~27 min (box 3, 3,489 pipelines: pass 1 548 s, Metal libraries ~560 s, pass 2 474 s, final 18 s).
Before this file existed an interrupted prepare left a dir the next prepare wiped, so a player who quit started over at 0. Now the
prepare writes this record at every stage boundary and the next prepare continues from it, keeping everything the dir holds (Kyty's
programs.bin / driver cache / known file, KosmicKrisp's collected MSL, metallibs and archive, the OS Metal cache of the id). Kyty
itself resumes its own stores (cacheUpgrade.h: stamp `preparing` -> Resume: the data is kept and the whole list is replayed, built
pipelines hit the driver cache / archive).

Stages (the stage that is REACHED; a pass stage means "running or interrupted in it"):
  pass1       pass 1 started on a fresh dir             resume: pass 1 again on the kept dir (no wipe, no reseed)
  pass1-done  pass 1 ended rc 0                         resume: the library build (idempotent: built keys are skipped)
  libs-done   metallibs built, Metal step done          resume: the pass-2 wipe (libcache kept), pass 2
  pass2       pass 2 started on the wiped dir           resume: pass 2 again on the kept dir
  pass2-done  pass 2 ended rc 0 (+ its library build)   resume: the final archive pass(es)
  final-done  final passes ended rc 0                   resume: the warm starts
  done        prepared.tsv rc 0 written                 no resume (a new prepare is a new prepare)

The record is valid only for the same pipeline list (sha256) and the same codegen fingerprint (Kyty / KosmicKrisp / ps5recomp
identity, hardware key, the prepare's own words and mode flags); anything else, or a torn / edited / unknown record, means a clean
restart (the old wipe). The last line is `check=<sha256 of the lines above>`, so a half-written or hand-edited file is rejected.
NPS5_PREPARE_RESUME=0 turns resuming off (every prepare starts clean, as before v1.4.6)."""
import hashlib, json, os

STATE_FILE = "prepare.state"
VERSION = "1"
STAGES = ("pass1", "pass1-done", "libs-done", "pass2", "pass2-done", "final-done", "done")
RESUMABLE = STAGES[:-1]


def enabled(environ):
    return ((environ or {}).get("NPS5_PREPARE_RESUME") or "1") != "0"


def fingerprint(identity, words, flags):
    """16 hex over the codegen identity WITHOUT the list (the list has its own field), the prepare's words and its mode flags.
    identity: dict (kyty, kk, ps5recomp, hw, ...); words: [(k, v)]; flags: dict of str -> str."""
    parts = ["%s=%s" % (k, identity[k]) for k in sorted(identity) if k != "list"]
    parts += ["w:%s=%s" % kv for kv in sorted(set((str(k), str(v)) for k, v in words))]
    parts += ["f:%s=%s" % (k, flags[k]) for k in sorted(flags)]
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()[:16]


def _body(kv):
    out = []
    for k in sorted(kv):
        v = kv[k]
        if not isinstance(v, str):
            v = json.dumps(v, sort_keys=True, separators=(",", ":"))
            k = "json:" + k
        if "\n" in v or "\n" in k or "=" in k:
            raise ValueError("state field %r cannot be stored" % k)
        out.append("%s=%s\n" % (k, v))
    return "".join(out)


def write(d, kv):
    """Write the record (whole or absent: tmp + rename). kv values are str or JSON-able (stored as json:<key>)."""
    kv = dict(kv, version=VERSION)
    if kv.get("stage") not in STAGES:
        raise ValueError("unknown prepare stage %r" % kv.get("stage"))
    body = "# nps5 cache prepare: resume record (prepresume); edited or torn = ignored, the next prepare starts clean\n" + _body(kv)
    text = body + "check=%s\n" % hashlib.sha256(body.encode()).hexdigest()
    p = os.path.join(d, STATE_FILE)
    with open(p + ".tmp", "w") as f:
        f.write(text)
    os.replace(p + ".tmp", p)
    return kv


def read(d):
    """-> the record as a dict (json: fields decoded), or None when it is missing, torn, edited or of another version."""
    try:
        with open(os.path.join(d, STATE_FILE)) as f:
            text = f.read()
    except (OSError, UnicodeDecodeError):
        return None
    body, sep, last = text.rpartition("check=")
    if not sep or not body.endswith("\n") or last.strip() != hashlib.sha256(body.encode()).hexdigest() or not last.endswith("\n"):
        return None
    kv = {}
    for line in body.splitlines():
        if not line or line.startswith("#"):
            continue
        k, eq, v = line.partition("=")
        if not eq:
            return None
        if k.startswith("json:"):
            try:
                kv[k[5:]] = json.loads(v)
            except ValueError:
                return None
        else:
            kv[k] = v
    if kv.get("version") != VERSION or kv.get("stage") not in STAGES:
        return None
    return kv


MAX_FAILS = 3          # the interrupted attempt + 2 failed resumes at the same stage: the next prepare starts clean
STOP_RCS = (130, 143, -2, -15)   # a stop (Ctrl+C, SIGTERM) is not a failure: stopping and continuing stays free


def note_failure(state, rc):
    """A prepare attempt ended with rc at state["stage"]. -> the state to write (fail_stage / fail_n count the failures at one stage;
    a new stage restarts the count), or None when nothing changes (rc 0, a stop, no resumable state)."""
    if not state or rc == 0 or rc in STOP_RCS or state.get("stage") not in RESUMABLE:
        return None
    n = int(state.get("fail_n", "0") or 0) + 1 if state.get("fail_stage") == state["stage"] else 1
    return dict(state, fail_stage=state["stage"], fail_n=str(n))


def resume_point(state, list_sha, fp):
    """-> (stage to resume from or None, reason). None = start clean."""
    if state is None:
        return None, "no resume record (or a torn / edited one)"
    if state.get("stage") not in RESUMABLE:
        return None, "the last prepare finished (%s)" % state.get("stage")
    if state.get("list") != list_sha:
        return None, "the pipeline list changed since the interrupted prepare"
    if state.get("fp") != fp:
        return None, "the codegen stack or the prepare settings changed since the interrupted prepare (fingerprint %s -> %s)" % (state.get("fp"), fp)
    if state.get("fail_stage") == state["stage"] and int(state.get("fail_n", "0") or 0) >= MAX_FAILS:
        return None, "%s attempts failed at stage %s (the first and %d resumes); a repeatable failure is not resumed again" % (
            state["fail_n"], state["stage"], MAX_FAILS - 1)
    return state["stage"], "stage %s" % state["stage"]


def opts_complete(path):
    """KosmicKrisp writes <key>.metal atomically and THEN <key>.opts (msl / math / fp / stamp, not atomic): a prepare killed between
    the two leaves a text without its options or with a cut-off file. Complete = every line ends, all four fields are there."""
    try:
        with open(path) as f:
            text = f.read()
    except (OSError, UnicodeDecodeError):
        return False
    if not text.endswith("\n"):
        return False
    keys = {ln.partition("=")[0] for ln in text.splitlines() if "=" in ln}
    return {"msl", "math", "fp", "stamp"} <= keys


def sanitize_msl(msl_dir):
    """Before a resumed pass: drop each collected text whose .opts is missing or cut off (and that .opts), so KosmicKrisp collects it
    again (it skips a key whose .metal exists) and the library builder never builds a metallib with guessed options. -> keys dropped."""
    dropped = []
    try:
        names = os.listdir(msl_dir)
    except OSError:
        return dropped
    for fn in sorted(names):
        if not fn.endswith(".metal"):
            continue
        key = fn[:-6]
        if not opts_complete(os.path.join(msl_dir, key + ".opts")):
            for ext in (".metal", ".opts"):
                try:
                    os.remove(os.path.join(msl_dir, key + ext))
                except OSError:
                    pass
            dropped.append(key)
    return dropped


def card_note(done, total):
    """The line the loading card shows under its count on a resumed pass (Kyty KYTY_PREPARE_CARD_NOTE); '' without numbers."""
    try:
        done, total = int(done), int(total)
    except (TypeError, ValueError):
        return ""
    if total <= 0 or done <= 0:
        return ""
    return "resuming (%d of %d already prepared)" % (min(done, total), total)
