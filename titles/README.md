# titles/: this machine's paths

`games/<id>/` says what a title needs (the same on every Mac). `titles/<id>.env` says where things are on THIS Mac.
Copy `example.env` to `titles/<TITLE ID>.env`. Git ignores every file here except `example.env`, `README.md` and
`kyty-preset.env`; never commit a real path, never put game data in this folder.

| Key | Meaning |
|---|---|
| `BIN` | one translated binary; wins over `BIN_DIR` |
| `BIN_DIR` | folder holding `native_<lineage>`; `nps5 run` makes `<scratch>/native-cache/<id>/<lineage>+<patches>` from the profile's `canonical_lineage` and `patches_default` with `nps5 patch` on first use |
| `GAME` | your dump of the title, read only: its folder or its `.pkg` file. nps5 tells which from the bytes; nothing else to name (below). `APP0` is the same key under its old name |
| `GPU` | `kyty` or `anyps5`; the profile's `gpu` when absent |
| `ENV` | extra environment words (above the profile, below the scene, `--arm` and `--env`) |
| `KK`, `LIBS`, `KYTY_LIB` | component builds to use (KosmicKrisp checkout, AnyPS5 build folder, Kyty library or its folder) |
| `WORKDIR`, `USERDATA` | work folder (HOME of the run) and save folder |
| `DUMP_VERIFY` | a command run after the title; non-zero is exit 99 "RUN MODIFIED THE DUMP" |
| `PKG`, `PKGFSD`, `PKG_CACHE_DIR` | optional overrides for a package dump: the package, the `nps5-pkgfsd` helper and its index folder (shorthand for the ENV words `NPS5_PKG`, `NPS5_PKGFSD`, `NPS5_PKG_CACHE_DIR`; an ENV word of the same name wins). Not needed when `GAME` is the `.pkg`; set then, `PKG` must name that same package (else `nps5 run` refuses) |

Order of everything: safety base < profile (`game.py --env`) < `ENV` here < scene pad < `--arm` < `--env`.
`nps5 run <id> --scene worldmap --dry-run` prints the final environment, the binary and the command.

**Your dump: a folder or a package, nothing to choose.** Set `GAME` to what you have for the game version the profile names: the
dump's folder, or the `.pkg` itself. A package is recognised by its first bytes, whatever its name. nps5 then makes the game folder
once (`<scratch>/game/<package name>/app0`: the game's executables copied out as they are, a small stub for every other file,
`sce_sys`), finds the `nps5-pkgfsd` helper itself (beside the toolkit as `../nps5-pkgfsd`, in `ps5recomp/bin`, or on `PATH`) and
reads the rest from the package while you play. When the package file changes, the game folder is made again from nothing. `nps5 build <your .pkg>` builds from that same folder. Your build is recognised by
its content: the profile's `build` row names the game version once (`canon=`, the program inside the eboot), so every dump of
that version is the same build, whatever form it keeps `eboot.bin` in, and needs no setting; a dump of another version still
stops with "no build row". `--dry-run` prints `game: ...` and, when the content matched, `build <version> ... canon <id>`.

**Folder or package (the rule underneath).** Any title can be read from its package: the source is the package exactly when `NPS5_PKG` and `NPS5_PKGFSD` are
both in the final environment (the runtime's rule), else the folder. A title without them is unchanged. `nps5 run` refuses (exit 2) a
start that cannot work and the runtime would not report: a stub tree without both words, one word without the other, a missing
package or helper, an `eboot.bin` that is not a real file. `--dry-run` prints `app0 source: ...` (scripts/nps5lib/pkgsource.py).
