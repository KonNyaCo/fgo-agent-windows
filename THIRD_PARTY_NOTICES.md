# Third-party notices

fgo-agent is based on open-source work from several projects. This notice
summarizes the main components; the full license texts supplied with this
repository are in [`LICENSE`](LICENSE) and [`LICENSES/`](LICENSES).

## Upstream fgo-agent (snek-git)

The original Linux/Kotlin-bridge project is
[`snek-git/fgo-agent`](https://github.com/snek-git/fgo-agent). The upstream
repository did not contain a LICENSE file. Its original author gave the
project maintainer written permission to redistribute the upstream code and
derivatives under the MIT or Apache-2.0 license; this project distributes its
combined work under the MIT license (see `LICENSE`). The permission record is
held by the project maintainer.

## Fate-Grand-Automata (FGA)

The files under `vendor/FGA/` are derived from
[Fate-Grand-Automata/FGA](https://github.com/Fate-Grand-Automata/FGA), which is
licensed under the MIT License:

> Copyright (c) 2017 Jerry Ho 何建霖

The complete upstream license text is in
[`LICENSES/FGA-MIT.txt`](LICENSES/FGA-MIT.txt). The FGA snapshot included in
this tree is identified by `vendor/FGA_COMMIT.json` and
`vendor/FGA_TREE.json` (commit
`e138a15273dee9cac342833ee2d8aee93d8ae700`).

FGA's MIT license covers FGA's code, not Fate/Grand Order game material or
any third-party images/fonts/characters.

## Atlas Academy data

Servant, Craft Essence, quest and item data comes from the
[Atlas Academy API](https://api.atlasacademy.io) / [Atlas Academy](https://atlasacademy.io).
That data is made available under the
[Open Data Commons Attribution License 1.0 (ODC-BY 1.0)](https://opendatacommons.org/licenses/by/1-0/).
The local cache is generated on demand and is not committed to this
repository.

## Python dependencies

The direct runtime dependencies declared in `pyproject.toml` are:

- `mcp` — MIT
- `numpy` — BSD-3-Clause (plus the component licenses recorded by its own
  distribution, including 0BSD, MIT, Zlib and CC0-1.0)
- `opencv-python-headless` — Apache-2.0
- `starlette` — BSD-3-Clause
- `uvicorn` — BSD-3-Clause
- `zstandard` — BSD-3-Clause

Optional desktop dependencies and the packages pulled in transitively have
their own licenses; their notices ship with the respective packages. The
Windows release also bundles a Python runtime and other third-party software
under their respective licenses.

## Java/Kotlin bridge dependencies

The bridge build declares (among others) `org.jetbrains.kotlinx:kotlinx-coroutines-core`,
`org.jetbrains.kotlinx:kotlinx-serialization-json`, `com.google.dagger:dagger`,
`com.google.dagger:hilt-core`, and `org.openpnp:opencv`; their respective
licenses apply. The Windows release bundles a JDK, the bridge, and their
third-party notices.

## Game material and trademarks

Fate/Grand Order and all related names, images, text, audio, fonts, and
characters are trademarks and/or copyrighted material of their respective
rights holders (including TYPE-MOON, Lasengle, Aniplex, and Bilibili). They
are **not** covered by this project's MIT license. This repository is a
source snapshot and does not include the game image assets used at runtime.
See the README's risk section before using automation or account capture.

## Warnings

This project is not affiliated with or endorsed by the Fate/Grand Order
rights holders, FGA, or Atlas Academy. Automation may violate the game's
terms of service. Use at your own risk.
