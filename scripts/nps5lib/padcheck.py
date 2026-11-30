#!/usr/bin/env python3
"""padcheck: route-aware "the rehearsal pad really drove the title" check (replaces the ASTRO-only motion grep, 2026-11-30).

The old check (check-motion-live.sh) greps "ASTROHYBRID_PAD_VIRTUAL: virtual ... attached" and "motion status: live=yes", lines only the
ASTRO route (SDL virtual pad + motion log) prints. A Kyty-route title (Sparta, GTA ...) was reported "no virtual pad attached" and a
"reached gameplay" claim rested on it. This module detects the route from the log and applies that route's evidence:
  kyty   "[pad] kyty-host: scripted pad on port N (E events)" with E > 0, and, when NPS5_PAD_LOG=1 was set, at least one
         "kyty-host script" line (the events were consumed), or the claim is "unproven" (exit 1)
  astro  the ASTROHYBRID_PAD_VIRTUAL attach line + a motion status line live=yes, the last one with unrouted=0 and sdl_queued < 64
  neither: FAIL (no pad evidence at all)
Usage: padcheck.py RUN_ERR [RUN_OUT]   exit 0 PASS, 1 FAIL."""
import re, sys

KYTY = re.compile(r"\[pad\] kyty-host: scripted pad on port (\d+) \((\d+) events\)")
KYTY_EV = re.compile(r"kyty-host script")
PAD_LOG_ON = re.compile(r"NPS5_PAD_LOG=1")
ASTRO_ATT = re.compile(r"ASTROHYBRID_PAD_VIRTUAL: virtual .* attached")


def judge(text):
    """-> (ok, route, message)."""
    k = KYTY.search(text)
    if k:
        events = int(k.group(2))
        if events <= 0:
            return False, "kyty", "scripted pad attached with 0 events"
        used = len(KYTY_EV.findall(text))
        if PAD_LOG_ON.search(text) and not used:
            return False, "kyty", "NPS5_PAD_LOG=1 but no 'kyty-host script' line: the %d scripted events were never consumed" % events
        return True, "kyty", "scripted pad on port %s, %d events, %d consumed-event line(s)%s" % (
            k.group(1), events, used, "" if used else " (NPS5_PAD_LOG not set: consumption not proven)")
    if ASTRO_ATT.search(text):
        st = [l for l in text.splitlines() if "motion status:" in l]
        live = [l for l in st if "live=yes" in l]
        if not live:
            return False, "astro", "no motion status line says live=yes"
        q = re.search(r"sdl_queued=(\d+)", st[-1])
        if q and int(q.group(1)) >= 64:
            return False, "astro", "sensor event backlog %s" % q.group(1)
        if "unrouted=0" not in st[-1]:
            return False, "astro", "unrouted sensor events: " + st[-1].strip()[:120]
        return True, "astro", "%d status lines live=yes" % len(live)
    return False, "unknown", "no pad evidence for either route (no kyty-host scripted pad line, no ASTROHYBRID virtual pad attach)"


def main(argv):
    if not argv:
        print(__doc__); return 2
    try:
        text = "".join(open(f, errors="replace").read() + "\n" for f in argv)
    except OSError as e:
        print("padcheck: %s" % e); return 2
    ok, route, msg = judge(text)
    print("%s (%s route): %s" % ("PASS" if ok else "FAIL", route, msg))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
