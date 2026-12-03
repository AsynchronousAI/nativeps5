#!/usr/bin/env python3
"""Release gate for shipped pipeline lists that were converted with kyrebind (USER 2026-12-01: v1.4.6 ships the larger PPSA21567 list).

  shiplist.py check [<repo root>]     FAIL (exit 1) unless every title in FLOORS ships its converted list:
    * games/<id>/pipelines.kyplst.ship exists (the ship record written when the list went through kyrebind's ship guard),
    * its list_sha256 is the sha256 of games/<id>/pipelines.kyplst (the record belongs to these bytes),
    * the list has at least the floor of shaders / permutations / pipelines (a smaller list must not replace it silently),
      and exactly the counts the record names,
    * its deny_set_sha256 is the sha256 of the fast-math deny hashes of games/<id>/fast-math-deny.txt: the deny list is part of the
      codegen fingerprint the list was rebound for, so a deny change means the list must be rebound again (kyrebind rebind --codegen),
    * it names the codegen (codegen_sha256, kyty, kyty_fp), the USER decision and the upstream source (credit).
Exit 0 pass, 1 FAIL, 2 usage."""
import hashlib, os, re, sys

sys.dont_write_bytecode = True
# title -> (min shaders, min permutations, min pipelines) of the shipped list (kyty_pipeline_list info counts)
FLOORS = {"PPSA21567": (1700, 2000, 3500), "PPSA01325": (370, 420, 460)}
REQUIRED = ("decision", "source", "list_sha256", "codegen_sha256", "kyty", "kyty_fp", "deny_set_sha256", "counts")
HEX64 = re.compile(r"^[0-9a-f]{64}$")


def read_record(path):
    """-> {key: [values]} of a ship record (comment lines skipped)."""
    rec = {}
    with open(path, errors="replace") as f:
        for line in f.read().split("\n"):
            if not line or line.startswith("#"):
                continue
            k, sep, v = line.partition("=")
            if sep:
                rec.setdefault(k.strip(), []).append(v.strip())
    return rec


def deny_set_sha256(path):
    """sha256 of the sorted unique 16-hex guest hashes of a fast-math-deny.txt (a title without the file: the empty set, so a
    title with no deny list can carry a ship record too; adding a deny file later then changes the sum and asks for a rebind)."""
    try:
        with open(path, errors="replace") as f:
            hs = sorted({l.strip() for l in f if re.fullmatch(r"[0-9a-f]{16}", l.strip())})
    except OSError:
        hs = []
    return hashlib.sha256("\n".join(hs).encode()).hexdigest()


def list_counts(path):
    """(shaders, permutations, pipelines) of a KYPLST1 list."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import kyrebind
    _, _, sh, pe, pi = kyrebind.read_list(path)
    return len(sh), len(pe), len(pi)


def check_title(game_dir, floor, counts_fn=list_counts):
    """-> list of FAIL reasons for one games/<id> folder."""
    lst, rp = os.path.join(game_dir, "pipelines.kyplst"), os.path.join(game_dir, "pipelines.kyplst.ship")
    if not os.path.isfile(lst):
        return ["no pipelines.kyplst"]
    if not os.path.isfile(rp):
        return ["no pipelines.kyplst.ship: the shipped list is not the kyrebind-converted one (or its ship record is missing)"]
    rec, bad = read_record(rp), []
    for k in REQUIRED:
        if not rec.get(k):
            bad.append("ship record lacks %s=" % k)
    with open(lst, "rb") as f:
        sha = hashlib.sha256(f.read()).hexdigest()
    if rec.get("list_sha256", [""])[0] != sha:
        bad.append("ship record is for other list bytes (list_sha256 %s, list %s)" % (rec.get("list_sha256", ["-"])[0][:12], sha[:12]))
    for k in ("codegen_sha256", "deny_set_sha256"):
        if rec.get(k) and not HEX64.match(rec[k][0]):
            bad.append("%s is not a sha256" % k)
    have = deny_set_sha256(os.path.join(game_dir, "fast-math-deny.txt"))
    if rec.get("deny_set_sha256") and rec["deny_set_sha256"][0] != have:
        bad.append("fast-math-deny.txt changed since the list was rebound (codegen mismatch): rebind the list for the new codegen")
    if not any("KytyPS5" in s or "upstream" in s.lower() for s in rec.get("source", [])):
        bad.append("ship record does not credit the upstream list source")
    try:
        n = counts_fn(lst)
    except Exception as e:  # noqa: BLE001 (any parse error is a FAIL)
        return bad + ["list unreadable: %s" % e]
    names = ("shaders", "permutations", "pipelines")
    for name, have_n, need in zip(names, n, floor):
        if have_n < need:
            bad.append("list has %d %s, the release floor is %d" % (have_n, name, need))
    want = "shaders %d, permutations %d, pipelines %d" % n
    if rec.get("counts") and rec["counts"][0] != want:
        bad.append("ship record counts '%s' differ from the list (%s)" % (rec["counts"][0], want))
    return bad


def check(root, floors=FLOORS, counts_fn=list_counts):
    """-> {title: [reasons]} (empty lists = pass)."""
    return {tid: check_title(os.path.join(root, "games", tid), fl, counts_fn) for tid, fl in sorted(floors.items())}


def main(argv):
    if not argv or argv[0] != "check" or len(argv) > 2:
        print(__doc__, file=sys.stderr)
        return 2
    root = argv[1] if len(argv) == 2 else os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    res, rc = check(root), 0
    for tid, bad in res.items():
        if bad:
            rc = 1
            for b in bad:
                print("shiplist: %s: FAIL: %s" % (tid, b))
        else:
            n = list_counts(os.path.join(root, "games", tid, "pipelines.kyplst"))
            print("shiplist: %s: PASS (shaders %d, permutations %d, pipelines %d; floor %d/%d/%d)" % ((tid,) + n + FLOORS[tid]))
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
