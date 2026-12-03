"""Where a title's files come from: an extracted folder (APP0 alone) or a PS5 debug package (APP0 = a stub tree).

Any title can run from its package. The runtime's rule (ps5recomp kernel/vfs/nps5_pkgref.c, the same rule as
scenery.pkg_settings): when NPS5_PKG and NPS5_PKGFSD are both set, a file under APP0 that is only a stub
`<file>.nps5seg/manifest.json` (format nps5pkgref/1, made by ps5recomp tools/pkgref_stubs.py) is read from the package
through the helper nps5-pkgfsd; real files under APP0 are read as they are. Without the two words every file is read
from the folder. So the source is chosen by the presence of the words, nothing else, and a title without them is
unchanged.

titles/<id>.env may name the package with the keys PKG, PKGFSD and PKG_CACHE_DIR (shorthand for the ENV words
NPS5_PKG, NPS5_PKGFSD and NPS5_PKG_CACHE_DIR; an ENV word of the same name wins). `nps5 run` refuses a start whose
source cannot work, because the runtime would not say so: a stub tree without the words reads every package-backed file
as its 1-line manifest, a package without a helper is ignored, and the translated eboot must be a real file.
"""
import os

SEG = ".nps5seg"
TITLES_PKG_KEYS = (("PKG", "NPS5_PKG"), ("PKGFSD", "NPS5_PKGFSD"), ("PKG_CACHE_DIR", "NPS5_PKG_CACHE_DIR"))
SHALLOW_DIRS = ("", "sce_sys", "sce_module")      # a stub tree has stubs here (eboot/param files, keystone, modules); never a full walk


def titles_words(titles):
    """titles keys -> [(env word, value)] in a fixed order; empty values are skipped."""
    return [(w, titles[k]) for k, w in TITLES_PKG_KEYS if titles.get(k)]


def stub_count(app0, limit=1):
    """Stubs (<name>.nps5seg/manifest.json) in the top folders of APP0 (SHALLOW_DIRS), counted up to `limit`."""
    n = 0
    for sub in SHALLOW_DIRS:
        d = os.path.join(app0, sub)
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for name in names:
            if name.endswith(SEG) and os.path.isfile(os.path.join(d, name, "manifest.json")):
                n += 1
                if n >= limit:
                    return n
    return n


def source_of(env, app0):
    """-> dict(mode='dir'|'pkg', problems=[...], notes=[...]) for the final run environment and APP0.
    A problem stops the start (exit 2); a note is printed and recorded."""
    pkg, helper = env.get("NPS5_PKG", ""), env.get("NPS5_PKGFSD", "")
    problems, notes = [], []
    stubs = bool(app0) and os.path.isdir(app0) and stub_count(app0) > 0
    if not pkg and not helper:
        if stubs:
            problems.append("APP0 %s is a package stub tree (%s/manifest.json files) but NPS5_PKG and NPS5_PKGFSD are not set: every "
                            "package-backed file would read as its stub. Set PKG and PKGFSD in titles/<id>.env (or the ENV words), "
                            "or point APP0 at an extracted dump" % (app0, SEG))
        return dict(mode="dir", problems=problems, notes=notes)
    if not pkg or not helper:
        problems.append("%s is set but %s is not: the runtime needs both to read the package (it ignores one alone)"
                        % (("NPS5_PKG", "NPS5_PKGFSD") if pkg else ("NPS5_PKGFSD", "NPS5_PKG")))
        return dict(mode="pkg", problems=problems, notes=notes)
    if not os.path.isfile(pkg):
        problems.append("NPS5_PKG %s is not a file" % pkg)
    if not (os.path.isfile(helper) and os.access(helper, os.X_OK)):
        problems.append("NPS5_PKGFSD %s is not an executable file (the nps5-pkgfsd helper)" % helper)
    cache = env.get("NPS5_PKG_CACHE_DIR", "")
    if cache and os.path.exists(cache) and not os.path.isdir(cache):
        problems.append("NPS5_PKG_CACHE_DIR %s is not a folder" % cache)
    if app0 and os.path.isdir(app0):
        eboot = os.path.join(app0, "eboot.bin")
        if not os.path.isfile(eboot):
            problems.append("APP0 %s has no real eboot.bin: the unwrapped eboot (and sce_module/*.prx) must be real files beside "
                            "the stubs (tools/pkgref_stubs.py never extracts executables)" % app0)
        if not stubs:
            notes.append("package words are set but APP0 %s has no stubs in its top folders: files are read from the folder" % app0)
    return dict(mode="pkg", problems=problems, notes=notes)


def describe(src, env):
    """One line for the dry run and run.json warnings."""
    if src["mode"] == "dir":
        return "app0 source: folder"
    return "app0 source: package %s via %s" % (env.get("NPS5_PKG", "?"), os.path.basename(env.get("NPS5_PKGFSD", "") or "?"))
