"""nps5 usersettings: settings a profile asks for in a game's own settings file (games/<id>/game.tsv `usersettings` rows).

A row names a file below the title's /download0 folder (the player's per-title data, NPS5_USERDATA_DIR/download0), an ini
section and key=value words:

    usersettings<TAB>guest/saved/ps5/gameusersettings.ini<TAB>ScalabilityGroups<TAB>sg.ShadowQuality=0 sg.TextureQuality=0<TAB>why

Policy (`nps5 run`, before the game starts):
- a key the file already has in that section is never changed: the player's own value wins (keys compare without case, as the
  engine's ini reader does); only absent keys are added. Every other line of the file is kept as it is;
- no file: it is created with the section and the keys; no section: the section is appended with the keys;
- the file keeps its encoding (UTF-8, or UTF-8 / UTF-16 LE / BE with a byte-order mark); a file whose encoding cannot be told
  (NUL bytes without a mark) is left as it is, with one warning;
- an existing file is copied to <file>.bak-nps5 before the first edit (an existing .bak-nps5 is kept: it is the first original);
- NPS5_USERSETTINGS=0 (environment or --env) turns it off; no row = nothing happens for the title;
- no /download0 for this run (no NPS5_USERDATA_DIR: titles USERDATA or --save not set) = nothing is written, one warning.
No game content: the rows hold setting names and values only.
"""
import os
import re
import shutil

PATH_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./ -]*")
SECTION_RE = re.compile(r"[A-Za-z0-9_./ -]+")
KEY_RE = re.compile(r"[A-Za-z0-9_.]+")
VALUE_RE = re.compile(r"[^\s\[\]=;]+")
BACKUP_SUFFIX = ".bak-nps5"
OFF_WORD = "NPS5_USERSETTINGS"


def parse_row(cols):
    """cols = the row's columns after the key -> (relpath, section, [(key, value)], why). Raises ValueError."""
    if len(cols) < 3:
        raise ValueError("usersettings needs <file below download0> <section> <key=value words> [why]")
    path, section, words = cols[0], cols[1], cols[2]
    why = "\t".join(cols[3:])
    if not PATH_RE.fullmatch(path) or path.startswith("/") or ".." in path.split("/") or path.endswith("/"):
        raise ValueError("usersettings file %r: a relative path below download0 (no leading /, no ..)" % path)
    if not SECTION_RE.fullmatch(section):
        raise ValueError("usersettings section %r: letters, digits, _ . / - and spaces only" % section)
    kv, seen = [], set()
    for w in words.split():
        k, eq, v = w.partition("=")
        if not eq or not KEY_RE.fullmatch(k) or not VALUE_RE.fullmatch(v):
            raise ValueError("usersettings word %r: key=value expected (no spaces, [ ] ; or = in the value)" % w)
        if k.lower() in seen:
            raise ValueError("usersettings key %r twice" % k)
        seen.add(k.lower()); kv.append((k, v))
    if not kv:
        raise ValueError("usersettings: at least one key=value word")
    return path, section, kv, why


def ensure(path, section, kv, backup=True):
    """Add the absent keys of `kv` to [section] of the ini file at `path`. -> dict(state=created|edited|unchanged, added=[keys],
    kept=[(key, player value)], backup=<path or None>)."""
    out = dict(state="unchanged", added=[], kept=[], backup=None)
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        _write(path, "[%s]\n%s" % (section, "".join("%s=%s\n" % (k, v) for k, v in kv)))
        out.update(state="created", added=[k for k, _ in kv]); return out
    with open(path, "rb") as f:
        raw = f.read()
    mark, codec, text = decode(raw)
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(nl)
    if lines and lines[-1] == "": lines = lines[:-1]
    start = end = None                         # [start, end): the lines of the section (header excluded)
    for i, l in enumerate(lines):
        s = l.strip()
        if s.startswith("[") and s.endswith("]"):
            if start is not None and end is None: end = i
            if s[1:-1].strip().lower() == section.lower() and start is None: start = i + 1
    if start is not None and end is None: end = len(lines)
    have = {}
    if start is not None:
        for l in lines[start:end]:
            s = l.strip()
            if s and not s.startswith((";", "#")) and "=" in s:
                k = s.split("=", 1)[0].strip().lstrip("+-.!")
                have.setdefault(k.lower(), s.split("=", 1)[1].strip())
    missing = [(k, v) for k, v in kv if k.lower() not in have]
    out["kept"] = [(k, have[k.lower()]) for k, _ in kv if k.lower() in have]
    if not missing:
        return out
    add = ["%s=%s" % (k, v) for k, v in missing]
    if start is None:
        if lines and lines[-1].strip(): lines.append("")
        lines += ["[%s]" % section] + add
    else:
        at = end
        while at > start and not lines[at - 1].strip(): at -= 1      # after the section's last line, before its blank tail
        lines[at:at] = add
    if backup:
        b = path + BACKUP_SUFFIX
        if not os.path.exists(b): shutil.copy2(path, b)
        out["backup"] = b
    body = nl.join(lines) + nl
    _write_bytes(path, mark + body.encode(codec, "surrogateescape" if codec == "utf-8" else "strict"))
    out.update(state="edited", added=[k for k, _ in missing]); return out


# byte-order marks the file keeps: (mark, codec of the text after it). An engine may keep its ini files as UTF-16 with a mark.
MARKS = ((b"\xef\xbb\xbf", "utf-8"), (b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be"))


def decode(raw):
    """-> (mark, codec, text) of a settings file, so an edit writes it back in its own encoding. UTF-8 without a mark keeps
    undecodable bytes as they are. Raises UnicodeError for a file whose encoding cannot be told (NUL bytes without a mark,
    e.g. UTF-16 without one): such a file is never touched."""
    for mark, codec in MARKS:
        if raw.startswith(mark):
            return mark, codec, raw[len(mark):].decode(codec)
    if b"\x00" in raw:
        raise UnicodeError("unknown text encoding (NUL bytes without a byte-order mark): file left as it is")
    return b"", "utf-8", raw.decode("utf-8", "surrogateescape")


def _write_bytes(path, data):
    tmp = path + ".nps5-new"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def _write(path, text):
    _write_bytes(path, text.encode("utf-8"))


def plan_rows(rows, env, environ):
    """rows = parsed rows; env = the run's final environment. -> (targets [(abs file, section, kv, why)], warnings)."""
    if not rows:
        return [], []
    if env.get(OFF_WORD, environ.get(OFF_WORD, "1")) == "0":
        return [], ["usersettings: off (%s=0): the game's settings file is not touched" % OFF_WORD]
    ud = env.get("NPS5_USERDATA_DIR", "")
    if not ud:
        return [], ["WARNING: usersettings: this run has no /download0 folder (set USERDATA in titles/<id>.env, or --save): the game "
                    "cannot keep its settings file, so the profile's settings (%s) are not applied"
                    % ", ".join(sorted({r[0] for r in rows}))]
    d = os.path.join(ud, "download0")
    return [(os.path.join(d, r[0]), r[1], r[2], r[3]) for r in rows], []


def apply(targets):
    """-> lines for the run log. OSError on a file that cannot be read or written is reported, never raised."""
    lines = []
    for path, section, kv, _ in targets:
        try:
            r = ensure(path, section, kv)
        except (OSError, UnicodeError) as e:
            lines.append("WARNING: usersettings: %s not applied: %s" % (path, getattr(e, "strerror", None) or e)); continue
        msg = "usersettings: %s [%s]: %s" % (path, section, r["state"])
        if r["added"]: msg += ", added %s" % " ".join(r["added"])
        if r["kept"]: msg += ", kept your %s" % " ".join("%s=%s" % x for x in r["kept"])
        if r["backup"]: msg += " (backup %s)" % os.path.basename(r["backup"])
        lines.append(msg)
    return lines
