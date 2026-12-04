# Astro's Playroom (`PPSA01325`)

Game note. No game data is here and none is accepted; you need your own dump ([CONTRIBUTING.md](../../CONTRIBUTING.md)).
**Status (v1.4.7): preview.** Contributed by AsynchronousAI (nativeps5 pull requests #5 and #8, nativeps5-recomp #3 and #6,
nativeps5-kyty #3), reviewed and folded into v1.4.7.

- **Version:** 01.905.000. Every dump form of that version works the same: its folder or its `.pkg`, with a SELF, fake-signed SELF or
  ELF eboot ([titles/README.md](../../titles/README.md)).
- **Back end:** `kyty` (KytyPS5's renderer on KosmicKrisp).
- **What runs:** the opening, the DualSense tour (touch pad included) and the hub (CPU Plaza). The four worlds are reached in the
  game as PS5 activities; v1.4.7 has no way to start one from `nps5 run`, and their shaders are not in the warm list yet.
- **Render size:** the macOS Graphics menu (and the recomp profile) offers native 4K (the default), 1440p, 1080p and 720p, and three
  MetalFX options that draw the scene at 1440p, 1080p or 720p and upscale it to 4K with the MetalFX spatial scaler. The game's own
  final colour pass and the HUD stay at full size.
- **Touch pad:** a DualSense touch pad works. Without one, a left-button drag in the game window is one finger on the touch pad and a
  click is a short touch (`NPS5_MOUSE_TOUCHPAD=0` turns it off).
- **Shader list:** [pipelines.kyplst](pipelines.kyplst) (hashes and keys only, no game code). It is KytyPS5's upstream pipeline list
  for this title (by Jetsku), converted to our bindings, merged with what a session to the hub compiled. Run
  `scripts/nps5 cache prepare PPSA01325` once after `nps5 build`.
- **Memory:** the profile keeps the 17408 MiB footprint guard on 24 GB Macs and up; a 16 GB Mac is untested.
- **Frame rate:** not measured; no claim.
- **Profile files:** [game.tsv](game.tsv), [scenes.tsv](scenes.tsv), [promotions.tsv](promotions.tsv).

## Set it up

1. `scripts/nps5 build "<your dump: its folder or its .pkg>" -o "$NPS5_SCRATCH/apps" -j 4`
2. `cp titles/example.env titles/PPSA01325.env` and set `BIN` (the program `nps5 build` printed), `GAME` (your dump) and `GPU=kyty`.
3. `scripts/nps5 cache prepare PPSA01325`
4. `scripts/nps5 run PPSA01325 --play`, or start the `.app` `nps5 build` made.

## Known issues

- The worlds beyond the hub have not been checked and their shaders are not prepared: expect short stutters on a first visit.
- The picture has not been compared with the console beyond the hub; report anything that looks wrong with `nps5 bug-report`.
