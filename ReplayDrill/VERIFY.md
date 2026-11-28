# Calibrating ReplayDrill

Every value below lives in `Mods\ReplayDrill\ReplayDrill.ini`. After editing,
press F5 in game (or restart). Output files land in the `Win64` folder.

None of these values are known yet. The [tekkenmods.com moveset
documentation](https://tekkenmods.com/documentation/Tekken_8/Basic_Information/Overview/Moveset/)
gives the layout of a loaded moveset (which the moveset scan below relies on)
but not the live player struct, the recording slots or the screen names.

Order matters: scenes first, then players, then fields, then recording slots.

## 1. Replay and practice screens (`[scenes]`)

ReplayDrill logs the class name of every game widget the first time it is
created, to `ReplayDrill_widgets.log`.

1. Open a replay, let it play to the end, then open practice mode.
2. In the log, find the widget that is on screen only while a replay plays
   (its name likely contains `Replay`) and one that is on screen only in
   practice.
3. Put distinctive parts of those names in `replay =` and `practice =`, and
   anything that wrongly matches (replay list, menus) in `replay_exclude =`.

Until then, F9 starts and stops capture by hand.

## 2. Player structs (`[players]`)

1. In practice mode, press F11. The moveset scan writes
   `ReplayDrill_found.txt`: every loaded moveset (it looks for the `TEK`
   header and sane move/cancel lists) and every 8-byte slot that points at it.
   F11 also writes `ReplayDrill_discover.log`: game objects with Replay,
   Practice, Training, Recording, Dummy or Battle in their names, and their
   functions.
2. There should be two movesets in a match (one per character; one if it is
   a mirror match). The slots that point at them include each player's
   "moveset" field. Two refs the same distance apart in both lists are the
   likely pair.
3. The anchor of each player can be that slot itself: field offsets are then
   relative to it and may be negative (`-0x120`).
4. The chain must start in the game image. A ref shown as `image+0x...` can be
   used directly: `p1_chain = 0x<rva>, 0x0`. Otherwise the struct is on the
   heap and needs a pointer path from the image, which a one-time pointer scan
   in a memory tool finds. Then: `p1_chain = 0x<rva>, 0x<off1>, ..., 0x<last>`.
5. If player 2 is always a fixed distance after player 1, set `p2_offset`
   instead of `p2_chain`.

Check: `ReplayDrill_status.txt` shows `players ok`.

## 3. Fields (`[fields]`, `[values]`)

Press F10 to dump both player structs (`struct_size` bytes each) to
`ReplayDrill_dump_<n>_p1.bin` / `_p2.bin`. Take dumps in states that differ
in only one way, then compare them (any hex compare works; send the files
over and they can be compared for you).

| Field | Dumps to compare | What to look for |
| --- | --- | --- |
| `frame` | two dumps about a second apart | grows by about 60 |
| `char_id` | P1 vs P2 with two characters, then a mirror match | differs, then matches |
| `move_id` | dummy idle vs dummy in a recorded move | changes, and is below the moveset's move count |
| `hit_level` | dummy doing a jab (high), a mid, a low | three distinct values: set `level.high/mid/low` |
| `is_throw`, `throw_break` | a 1+3 throw, a 2+4 throw, a 1+2 throw, a mid | nonzero only for throws; one value per break button: set `break.1`, `break.2`, `break.1+2` |
| `outcome` | you get hit, counter hit, block, get thrown, break a throw | set `outcome.hit/counter/block/thrown/broke` |
| `stun` | standing vs blocking vs in hitstun | zero only when you can act |
| `input` | holding left, right, up, down, each button | one bit each: also set `input.left_bit` and `input.right_bit` |
| `homing` | a homing move vs a linear one | nonzero only for homing |

Types: write `offset, u8` (or `u16`, `i32`...) when a field is smaller than
4 bytes. Check: a replay's `ReplayDrill_frames.txt` shows changing values.

## 4. Recording slots (`[recording]`)

The dummy's recordings are not in the player struct.

1. Record a short sequence in slot 1, then record one of a different length.
   The slot's frame count is a 4-byte value that matches the lengths (at 60
   frames per second). Search for it with a memory tool, repeat until one
   address is left, and find a pointer path to it from the game image.
2. Near that count are the recorded frames. Their encoding is expected to
   match the `input` field (one entry per frame). Set `frames_offset`,
   `frame_size` and `length_offset` relative to the slot start.
3. Record slot 2 and find its count the same way: the distance is
   `slot_stride`. Set `slot_count` and `max_frames`.
4. Optional: the dummy's playback setting (to switch it to random slots), as
   `playback_chain` and `playback_value`. Without it, set playback to random
   yourself after the drills load.

Check: from the replay menu press F6, open practice, and the dummy plays the
string when playback runs. If the moves come out mirrored, swap
`input.left_bit` and `input.right_bit` or check `dummy_side`.

## 5. Opening practice directly (`[practice]`, optional)

`ReplayDrill_discover.log` lists objects and functions with Practice or
Training in their names. If one opens practice mode (for example a mode
select function on a menu or game instance object), set `launch_object`
(the class name, as for `FindFirstOf`), `launch_function`, and the property
that holds the opponent character (`character_property`). Until then the
menu asks you to open practice yourself, and the drills load when it starts.

## Character names (`[characters]`)

Ids come from `char_id`. Add `id = Name` lines for the menu.
