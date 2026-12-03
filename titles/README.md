# titles/: this machine's paths

`games/<id>/` says what a title needs (the same on every Mac). `titles/<id>.env` says where things are on THIS Mac.
Copy `example.env` to `titles/<TITLE ID>.env`. Git ignores every file here except `example.env`, `README.md` and
`kyty-preset.env`; never commit a real path, never put game data in this folder.

| Key | Meaning |
|---|---|
| `BIN` | one translated binary; wins over `BIN_DIR` |
| `BIN_DIR` | folder holding `native_<lineage>`; `nps5 run` makes `<scratch>/native-cache/<id>/<lineage>+<patches>` from the profile's `canonical_lineage` and `patches_default` with `nps5 patch` on first use |
| `APP0` | your dump (read only) |
| `GPU` | `kyty` or `anyps5`; the profile's `gpu` when absent |
| `ENV` | extra environment words (above the profile, below the scene, `--arm` and `--env`) |
| `KK`, `LIBS`, `KYTY_LIB` | component builds to use (KosmicKrisp checkout, AnyPS5 build folder, Kyty library or its folder) |
| `WORKDIR`, `USERDATA` | work folder (HOME of the run) and save folder |
| `DUMP_VERIFY` | a command run after the title; non-zero is exit 99 "RUN MODIFIED THE DUMP" |
| `PKG`, `PKGFSD`, `PKG_CACHE_DIR` | run from the PS5 debug package instead of an extracted folder: the package, the `nps5-pkgfsd` helper and its index folder. Shorthand for the ENV words `NPS5_PKG`, `NPS5_PKGFSD`, `NPS5_PKG_CACHE_DIR` (an ENV word of the same name wins). `APP0` is then the stub tree that ps5recomp `tools/pkgref_stubs.py` makes, with the unwrapped `eboot.bin` and modules as real files |

Order of everything: safety base < profile (`game.py --env`) < `ENV` here < scene pad < `--arm` < `--env`.
`nps5 run <id> --scene worldmap --dry-run` prints the final environment, the binary and the command.

**Folder or package.** Any title can be read from its package: the source is the package exactly when `NPS5_PKG` and `NPS5_PKGFSD` are
both in the final environment (the runtime's rule), else the folder. A title without them is unchanged. `nps5 run` refuses (exit 2) a
start that cannot work and the runtime would not report: a stub tree without both words, one word without the other, a missing
package or helper, an `eboot.bin` that is not a real file. `--dry-run` prints `app0 source: ...` (scripts/nps5lib/pkgsource.py).
