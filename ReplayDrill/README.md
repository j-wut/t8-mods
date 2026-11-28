# ReplayDrill for TEKKEN 8

An in-game mod for replay review. While you watch a replay it notes the
defense you could have done without guessing, and when the replay ends it
offers to take you to practice with those situations loaded on the dummy.

What it looks for:

- **Breakable throws** that landed. The break button (1, 2 or 1+2) is shown.
- **Duckable strings**: a high in a string where the attacker has no mid
  follow-up from that point, and you were not stuck in a natural combo.
- **Sidesteppable strings**: a string hit that came after a gap you were free
  during, from a move that does not track, where the attacker has no mid/low
  50/50 from that point.

Strings with a real 50/50 at that point are left out. ReplayDrill learns each
character's follow-ups from every replay it watches (saved in
`Mods\ReplayDrill\knowledge`), so a mixup it has seen once is recognised from
then on.

When the replay ends, a menu appears on the game's screen:

```
ReplayDrill: 2 breakable throws, 3 escapable strings by Kazuya (P2)
  1. Break throw vs Kazuya (break 1+2) x2
  2. Duck hit 2 vs Kazuya (m,h)
  3. Sidestep hit 3 vs Kazuya (m,m,m)
[F6] Practice vs Kazuya with these    [F7] Other player    [F8] Close
```

F6 writes the attacker's inputs for each situation into the practice dummy's
recording slots (one per slot, most frequent first) when practice starts,
and sets playback to random if that setting has been located, so you can
defend them straight away.

## Status: needs in-game calibration first

The analysis, the menu and the hand-off to practice are built and tested
against simulated replays, but the game addresses they rely on are not filled
in yet. Nothing in TEKKEN 8's public modding documentation gives the live
player struct, the recording slot layout or the replay/practice widget names,
so they ship empty in `ReplayDrill.ini` and each feature stays off until its
values are set. [VERIFY.md](VERIFY.md) lists every value and the in-game steps
(using the mod's own calibration keys) to find it.

| Part | State |
| --- | --- |
| Detection logic (throws, duck, sidestep, 50/50 check) | Built, unit tested |
| End-of-replay menu, keys, drill file | Built, tested against a stand-in UE4SS API |
| Replay and practice detection | Needs real widget names (logged for you) |
| Player fields (move, hit level, throw, outcome, stun, input) | Needs offsets |
| Writing practice recording slots | Needs the slot layout |
| Opening practice against the character automatically | Off: needs a game function; until then you open practice yourself and the drills load when it starts |

## Install

1. In Steam, right-click TEKKEN 8 > Manage > Browse local files, then open
   `Polaris\Binaries\Win64`.
2. If you don't have UE4SS yet, install
   [UE4SS v3.0.1](https://github.com/UE4SS-RE/RE-UE4SS/releases/tag/v3.0.1)
   into that folder.
3. Copy the `mod\ReplayDrill` folder into `Win64\Mods`, so you have
   `Mods\ReplayDrill\enabled.txt`, `Mods\ReplayDrill\Scripts\main.lua`,
   `Mods\ReplayDrill\dlls\main.dll` and `Mods\ReplayDrill\ReplayDrill.ini`.
4. Start the game. `UE4SS.log` should show `[ReplayDrill] loaded`.

## Keys

| Key | Does |
| --- | --- |
| F6 | Menu: practice with these drills. In practice: load the drills anyway (if the dummy is a different character) |
| F7 | Menu: show drills against the other player |
| F8 | Menu: close |
| F9 | Start/stop replay capture by hand, if replay detection misses |
| F10 | Calibration: dump both player structs |
| F11 | Calibration: log game objects and scan for movesets |
| F5 | Re-read `ReplayDrill.ini` |

Keys can be changed in `ReplayDrill.ini` under `[keys]`.

## How it works

- `dlls\main.dll` (UE4SS C++ mod, `src/native/main.cpp`) reads both players'
  fields each game frame during a replay and appends them to
  `ReplayDrill_frames.txt` in the `Win64` folder. All reads and writes go
  through Read/WriteProcessMemory on the game's own process, so a wrong
  offset fails the call instead of crashing the game.
- `Scripts\main.lua` follows the replay and practice screens, feeds the frames
  to the detector (`Scripts\rd\detector.lua`) and draws the menu as a text
  block added to the game's own widget on screen.
- A sequence is a run of attacks where each one cancels out of the last. The
  first defender outcome (hit, counter hit, block, thrown, broke) while a move
  is out is that move's result. A hit is a gap hit when the defender was out
  of stun for at least `min_gap_frames` frames just before it.
- The two halves talk through `ReplayDrill_cmd.txt`, `ReplayDrill_status.txt`
  and `ReplayDrill_drills.txt` in the `Win64` folder.

## Building and testing

- `main.dll`: needs clang and lld (no Visual Studio): `sh src/native/build.sh`.
  It builds without a C runtime against a stand-in for UE4SS's
  `CppUserModBase` that matches its memory layout (`src/native/ue4ss_abi.hpp`).
- Tests: `pip install lupa`, then `python3 tests/run_tests.py`. They run the
  detector on simulated replays, and `main.lua` against a stand-in UE4SS API.
