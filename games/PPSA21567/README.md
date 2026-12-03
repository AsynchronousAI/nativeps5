# ASTRO BOT (`PPSA21567`)

Game note for the EU package build of ASTRO BOT. **To play it, start with the [player guide and bring-up record](../../docs/astrobot-eu-01019.md)** (build, prepare times, defaults, keys, save migration). No game data is here and none is accepted; you need your own dump
([CONTRIBUTING.md](../../CONTRIBUTING.md)). The same game's 01.007 build has its own profile,
[PPSA21564](../PPSA21564/README.md); everything said there about the engine and the Kyty back end holds here too.

- **Version:** 01.019 (content ID `EP9000-PPSA21567_00-...`, region EU), from a debug/fake-signed package (FIH signed
  byte 0x00) read in place: no keys are used and a retail package is refused. Addresses are guest addresses of 01.019.
- **Different eboot from 01.007:** ELF 258,861,284 bytes against 251,850,759; 323,141 functions found against 319,575;
  the first part of the code is laid out the same, everything after it moved. 01.019 adds 13 `libScePsml` imports (the
  PS5 Pro upscaler) and `sceKernelIsTrinityMode`: the runtime answers as a base PS5 (no Pro mode, PSSR not
  initialised), so the game keeps its base path.
- **Package:** 166,734 files, 160 GB logical in a 37 GB package. The game folder is the package plus a stub tree
  (`<file>.nps5seg/manifest.json`, `nps5pkgref/1`) made by `tools/pkgref_stubs.py` of ps5recomp; the runtime reads the
  bytes through the helper `nps5-pkgfsd` (`NPS5_PKG`, `NPS5_PKGFSD` in `titles/PPSA21567.env`). Only `eboot.bin` and the
  two modules are real files (plus `sce_sys/param.json` from the package's outer container).
- **Package pieces outside the file tree:** `param.json`, `icon0.png` and `pic0-2.png` live in the package's outer CNT
  container; `pkgref_stubs.py` copies those plain entries to `sce_sys/` (the .app icon comes from `icon0.png`).
- **Movies:** the logo and level movies are package-backed files; AvPlayer reads them through the VFS (custom FFmpeg
  I/O). Without that the logo movie failed to open and the title stayed black.
- **Saves:** 01.019 writes the same save as 01.007 (`savedata/user_10000000/sce_sdmemory/`: `memory.dat` 2 MiB,
  `sce_sys/param.sfo` and `param.bin`); its `param.sfo` differs from an 01.007 one only in `TITLE_ID`. A PPSA21564 save
  copied in (only `TITLE_ID` rewritten, `memory.dat` untouched) loads: the game opened the player's hub and saved it
  back in its own format. The runtime does not check the title ID of a save, so no alias is needed.
- **Stage:** supported (preview) in v1.4.6: title, world map and levels render, saves load, the larger shader list ships
  (0 live shader compiles in the release checks), 2026-12-01, box 3 (Mac17,16, M5 Pro, macOS 27.0).

## Carried over from PPSA21564

| Kind | Carried over | Why |
|---|---|---|
| `env` rows, `env_forbidden`, preset, memory, window, scene keys, `scenes.tsv`, `bench.tsv`, `smoke.tsv`, `pad/` | yes, unchanged (two cache-ID words name this title) | title-generic: no guest address in them |
| `framerate_block` (real-time game speed) | yes, at the 01.019 address `0x93f0040` | the only block of its value pattern in 01.019; the runtime checks the layout before use |
| `scenery` rows of the two Sky Garden files with the same sha256 in 01.019 | yes | the `src=` hash matches |
| `scenery` rows of the Apes level and of the third Sky Garden file, the Apes `levelfix` row | re-derived (same keys, new `src=`) | those level files changed in 01.019; on 01.019 the same objects match (Apes: 1,058 removed by `reduced`; the Sky Garden file: 549 / 761 / 333 as in 01.007) and the level fix finds the same delay trigger (same object id, class, value 0.6 and trigger chain) |
| recompiler patch point fast lighting | yes, re-found: 01.019 site `0x73b4522` in function `0x73b43d0` (ps5recomp `profiles/patches/PPSA21567.json`) | located by the byte signature AstroHybrid v1.2.33 publishes for 01.019 (credit below), asserted by the function's SHA-256 |
| `patches.py` cuts (`mode`, `gi`), diagnostics tables, tier-1 seeds | no | guest-address keyed; in 01.019 the functions moved and most changed (re-find by instruction, then re-validate) |
| `pipelines.kyplst` | rebuilt (v1.4.6) | 1,764 shaders, 2,019 permutations, 3,542 pipelines: the KytyPS5 upstream list for this title (credit below) converted to our build and Apple form with `kyrebind` (link + rebind), our 01.007 list carried to the 01.019 code, and our 01.019 harvests; rebound for the v1.4.6 codegen (fast-math deny list included). `pipelines.kyplst.ship` records the source, the USER decision and the codegen it was rebound for; `scripts/nps5lib/shiplist.py` fails the release when the list shrinks below 1,700 / 2,000 / 3,500 or the deny list changes without a rebind |
| Metal key lists (`metal-*.tsv`, `fast-math-deny.txt`, key guards) | yes | keyed by shader hash and checked against the player's own dump at prepare time; a key that is not in 01.019 is simply not used |
| `validated.tsv`, `lineage` rows of 01.007 | no | evidence of the other build |

## Known issues

| Issue | Where | Cause | State |
|---|---|---|---|
| Scenery keys 4-9 (`--scenery-keys on`, opt-in): no key event reached the handler in the one 01.019 playtest | all | not known: run scripts cannot press keys; the shipped key table is tested to cover what 01.007 covers | open: a real-key check (press, then enter the level again; a change shows only then) |
| Soft-lock on the 6th catch in "Apes on the Loose": the ape bar stays stuck and the rescue animation does not play | `hero_ape_escape` | the same as in 01.007 ([PPSA21564](../PPSA21564/README.md), `levelfix`): the delay before the statue sequence (0.6 s) runs out before the rescue presentation at our frame rates | Fixed by the profile's `levelfix` row for the 01.019 level file (0.6 s -> 8.0 s; default on, `NPS5_LEVELFIX=0` turns it off). `nps5 run` writes the changed copy (a package-backed level file is read through `nps5-pkgfsd`) and logs `scenery: level fixes: hero_ape_escape: generated (fixed EnterDelay ...)`; another level-file version gets no overlay and one warning |

Credit: the 01.019 code sites (non-tiled lighting, dynamic resolution, cloth, Havok contact, Garlic pool and
command-buffer sites) were located with the byte signatures published by AstroHybrid v1.2.33 (imnotsharingmyname,
pcportastrobot). Only the facts (addresses, instruction bytes, intent) are used; no AstroHybrid code.

Credit: the shader list starts from the KytyPS5 project's pipeline list for this title (KytyPS5/KytyPS5, `tools/PipelineLists/PPSA21567.kyplst`, recorded on 01.018 and shared by Jetsku). We converted it to our build's bindings and to the Apple device form with `kyrebind` and merged it with our own lists; the list holds hashes, keys and state words only, no game code (`pipelines.kyplst.verified`).

AstroHybrid 01.019 sites in ps5recomp (`profiles/patches/PPSA21567.json`, `profiles/funcrepl/PPSA21567-physsub.json`),
each asserted by its function's SHA-256:

| Setting (env) | Site | Ours | Default |
|---|---|---|---|
| `fast_lighting` (`NPS5_ASTRO_FAST_LIGHTING`) | `0x73b4522` | branch-always | on |
| `garlic_pool` (`NPS5_ASTRO_GARLIC_POOL=game\|raised`) | `0x2a118e` `mov eax,0x87c00000` | value choice, raised = +256 MiB | game |
| `havok_contact_guard` (`NPS5_ASTRO_HAVOK_GUARD`) | `jb` at `0x86d94b` | branch-never-if-zero r15 (NULL shape) | on |
| `dynres` (`NPS5_ASTRO_DYNRES=game\|fixed`) | `add r14d,[rbx+8]` at `0x73e5ab1` | override keep_negative, level 0 = 1080p | game |
| `soft_cmdbuf_assert` (`NPS5_ASTRO_SOFT_ASSERT`) | `je` at `0x4a0c3c` | branch-always past `int 0x42` | on |
| cloth dt clamp (`NPS5_PHYS_SUBSTEP=0` off) | ApCloth::Step `0x10e08b0` | physsub cloth wrap, dt <= 1/60 s | on |
| texture-name crash guard (`NPS5_TEXNAME_GUARD=0` off; ours, not AstroHybrid) | std::function invoker `0x70081d0` (byte-identical to 01.007) | physsub table wrap, NULL name -> "not found" | on |
| Havok world step clamp (`NPS5_PHYS_SUBSTEP_WORLD_CLAMP=1`, profile; `NPS5_PHYS_SUBSTEP_WORLD=0` off) | world step `0xa32d50`, attaching update `0xa0c3a0`, simulation `0xa32240`, particle collide `0xa98720` (re-found by instruction shape + call graph; ours) | physsub wraps as on 01.007: one world step per frame, dt <= 1/25 s. The inner split (`NPS5_PHYS_SUBSTEP_INNER=1`) is not available on 01.019 | on |
| bridge springs (`NPS5_PHYS_SPRING=0` off) | JungleBridge::Step `0x5a999a0`, SuspentionBridge::Step `0x4da7500` | physsub spring wraps, steps <= 1/600 s | on |
| object dt clamps (`NPS5_PHYS_DTCLAMP_OBJ=all`, profile) | BigLeafPlant `0x5364620`, SpringBone `0x222d280`, ApRope `0x10f9420` / `0x10fc110`, ApSoftBody `0x110d070`, soft-body ball `0x1102250` | physsub dt clamp slots 0-5 (1/60 s plant, 1/30 s others) | on |
| hair / skin dt clamps (v1.4.7, `NPS5_PHYS_DTCLAMP_OBJ=all,a4502f90,a4502150,a454d6f0,a454cb30,a451d4c0,a109bb60`, recomp profile + game.tsv) | two skin component update pairs, the hair attachment update, a model sub-update the skin calls (auto slots `a<addr>` of the 01.019 table, found with the counting-wrap probe) | physsub auto dt clamp slots, 1/60 s; the other five auto slots stay off | on (USER playtest release_play_bigset019_9: hair fixed) |
| `upscaling` (`NPS5_ASTRO_UPSCALING=off\|metalfx900\|metalfx720`; ours, the 01.007 setting) | level 0 of the two per-level size tables `0x87f1e80`, `0x8714550` ({width[5], height[5], float width[5]}; 01.007 had constants in the two scene-parameter functions, here `0x7384f20` / `0x707ef70` read tables) and of the light-tile grid tables `0x87edb8c` | table words written before the game starts; the MetalFX options also set `KYTY_METALFX=spatial` and `NPS5_ASTRO_DYNRES=fixed` | MetalFX 720p (as on 01.007) |
| `render_scale` (`NPS5_RENDER=auto\|720\|540`; ours, the 01.007 setting) | selector `0xc62a87` / `0xc62a97` in `0xc627d0`, scene level getter `0x73e5cad`, level 1 of the same tables | overrides + table words (level 1 built at 960x540) | auto (as on 01.007) |
| command-buffer table 7,7,4,4,6 -> 16 | `0x8491550` (read-only segment) | not ported: needs a data writer that runs before the guest starts | - |
| memcpy NULL guards | `0x47170d`, `0x4717ef`, `0x4718bc` | not ported: they change jump targets | - |
