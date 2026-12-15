# Pokémon Pokopia

Title ID `0400A3A01EE4C000`, update v327680 or 2.0.1 (v655360).

## Four builds

Pokopia can be built four ways. pokopia-native, horizon-nx2 and nxnative share one save and each has its own shared shader list; Recompia keeps its own save and shaders in its own folder.

| Build (`--engine`) | Engine | Takes | Build time |
|---|---|---|---|
| `pokopia-native` (default) | [azmasm/pokopia-native](https://github.com/azmasm/pokopia-native): xFractals' Pokopia Native (MIT), copied from each release on the project's site ([pokopia-native.vercel.app](https://pokopia-native.vercel.app/source)) | update v327680 or 2.0.1, a dump folder or a `.nup` | about 25 minutes on an M1 Max: the ~3,900 shaders the game needs |
| `recompia` | [Dittobyte/Recompia](https://github.com/Dittobyte/Recompia) (GPL-3.0): a recompilation that grew out of pokopia-native's Windows and Linux port, with a Mac version | made for update 3.0.0; 2.0.1 while Recompia supports it | a few minutes for the game, then about 1 to 2 hours for its shaders (about 26 GB), in Recompia's own window |
| `horizon-nx2` | [joaoalvess/horizon-nx2](https://github.com/joaoalvess/horizon-nx2) (MIT), an nxnative fork tuned on a fanless 16 GB MacBook Air M4 | 2.0.1 (v655360) only | hours: all of the game's shaders, and over 200 GB of disk while it builds |
| `nxnative` | upstream [nxnative](https://github.com/seedds/nxnative)'s Pokopia profile (commit in `game.json`) | 2.0.1 (v655360) only | hours: all ~131,000 shaders, and over 200 GB of disk while it builds ([#1174](https://github.com/seedds/nxnative/issues/1174)) |

`./hermit.py build` takes horizon-nx2's on a MacBook Air or a Mac with 16 GB or less when the dump is 2.0.1, and pokopia-native's otherwise; `--engine` builds another (the app has a Build menu for it). `./hermit.py builds pokemon-pokopia` shows all four and how each ran on players' Macs. Neither has been test-built in Hermit.

pokopia-native, horizon-nx2 and nxnative are built with Hermit's front end added (`tools/engine/patch.py`), so they play like the Mario Kart World port:

- **key 1**: the performance overlay in the top right (compact FPS and resolution → detailed graph, GPU, frame time, CPU, memory → off)
- **key 2**: the game's settings in the Mario Kart style; most apply at the next launch

The dump is a `.nup` or a folder holding `base/exefs` and `updates/<version>/` (exefs, romfs), or `exefs/` and `romfs/` of the update directly; the base game alone is not enough.

**pokopia-native** is xFractals' builder (it fetches nxnative and applies its Switch 2 patch, then builds a Mac app). Its GitHub repository is gone; the project now publishes its source, downloads and guides on its own site, [pokopia-native.vercel.app](https://pokopia-native.vercel.app), which still names that repository as its home. Hermit builds it from [azmasm/pokopia-native](https://github.com/azmasm/pokopia-native): every commit of xFractals' repository up to 3 November 2026, then each release from the site, copied there by a workflow that checks the site every 6 hours (gameplay pictures and clips left out). The update bot then moves this build to the new copy. Version 1.6.7 built the whole game here from a `.nup` in about 25 minutes.

**Recompia** is Dittobyte's recompilation of Pokopia (GPL-3.0), which started from pokopia-native's Windows and Linux port and plays together with it on 2.0.1 (Link Play). It comes ready-made, so Hermit downloads its Mac release (pinned with its SHA-256), unpacks it once into `~/Library/Application Support/Hermit/ports/recompia` and makes a small app that opens it; the game, your saves and its shader cache stay in that folder, and Recompia updates itself from its launcher. You set the game up in Recompia's own window: pick your dump and press Set up. Hermit's overlay and key-2 settings are not added. Recompia is made for the game's update 3.0.0 and will stop taking 2.0.1 dumps in a later release.

## Black screen on the first run (pokopia-native)

The first time you play a pokopia-native build, parts of the game look black, and at first it can be nearly everything. This is known and expected: the game makes some of its shaders while it runs, and they aren't in the game's files, so no build has them yet. Hermit can't ship them for you, because they are part of the game itself. The game records them as you play.

To fix it:

1. Play for 2-3 minutes: the opening, the menus, the first area.
2. Quit the game.
3. Build the game again in Hermit. The new build adds the shaders the game recorded. In Terminal, `./hermit.py refresh` does the same in a few minutes, if the build files are still there (`HERMIT_KEEP_BUILD=1` keeps them after the install), then `./hermit.py install`.
4. If a new place is black later, play there a little and do it again.

Your save stays as it is. On an M1 Max the first refresh added 106 shaders and took about 4 minutes, and the game then played normally.

## Shared shader lists

[`shader_list.tsv`](shader_list.tsv) (pokopia-native), [`shader_list-horizon-nx2.tsv`](shader_list-horizon-nx2.tsv) and [`shader_list-nxnative.tsv`](shader_list-nxnative.tsv): each build's own list of shaders and pipelines players have met, for its engine version only (the first line says which). When you close the game, the app offers to send what it built (every 100 new rows), as described in the main README's Contributing section.

## How it runs on players' Macs

[`reports.tsv`](reports.tsv): every report that names the Mac, with the fps and memory where given, and whether it was fixed.

## Build

In the Hermit app: press **+ Build game**, choose your dump and press **Build**. In Terminal:

```bash
./hermit.py build "<your dump folder>"
```

Then `./hermit.py install`. `refresh` and `run` are for Mario Kart World only.

A dump copied over FTP must be copied in **binary** mode: a text-mode copy damages the code files, and the build stops saying they are cut short or damaged.
