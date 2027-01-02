# StringDefense

Generates [OpenDojo](https://github.com/sirmammingtonham/opendojo) drills for defending against a character's most used strings. Usage and frame data come from [djab.gg](https://djab.gg). It runs outside the game, as a Windows `.exe` that needs nothing installed or from source with Python 3.9 or newer. The drills themselves are played in practice mode through OpenDojo.

## Use

Double-click `StringDefense.exe`. It finds the TEKKEN 8 folder of a Steam install by itself, or you can pick it with Browse. Choose a character and press Generate, and the drills are saved to OpenDojo's `Polaris\Binaries\Win64\opendojo` folder. Older drills are kept, and new ones get the next number.

**Saved drills** lists every drill in that folder, including ones you made in OpenDojo. Pick one to see the solution for each string.

Drills you recorded yourself are solved too: the strings are recognised from the recorded inputs, and several strings in one recording get a row each. This needs the character's data, so for a character you haven't generated a drill for, press the download button above the solutions once. Moves from a stance, heat or a knockdown can't be recognised from the inputs.

**The active drill** of a character loads by itself the next time you practice against them. A new drill becomes the active one (the first, if you made several), and Make active or a double-click swaps to another. This uses OpenDojo's autosave, so the program turns that setting on.

- If the drill being replaced isn't saved under another name, it is first copied to `backup_<character>_<time>.drill.txt`. Backups show up in the list and in OpenDojo's menu.
- Recordings made while autosave was off exist only in the game, so save those from OpenDojo first.
- Swap while you are not practicing against that character. OpenDojo saves the drill in the game over the active one when you leave.

Your folder and choices are kept in `settings.json`, and downloaded data in `cache`, both next to the `.exe`.

From source, `python generate.py` opens the same window. With a character it runs as a command and writes to `drills`, or to the folder given with `--out`:

```
python generate.py law                  # 8 strings worth drilling, drawn by usage
python generate.py law devil-jin        # several characters
python generate.py law --count 24       # more strings, 8 per drill file
python generate.py law --refresh        # download fresh data first
python generate.py law --load --out "...\Win64\opendojo"   # load by itself next time
python generate.py law --show-skipped   # also list what was left out and why
```

In practice mode, set the CPU to that character on the P2 side, open OpenDojo with F12 and load the drill. The drill's description lists the answer to each string.

Each character takes one page request. The result is saved in `cache/` and reused until you tick "Download fresh data" or pass `--refresh`. Nothing is downloaded in the background.

## Which strings are drawn

Strings are drawn at random without repeats, so every run gives a different drill. The more a string is used, the more likely it is to be drawn. Asking for more strings than the filter keeps gives all of them.

djab.gg publishes percentages only for a character's most used moves. For the others the tool estimates one: the smallest published percentage, shrinking with the square of the move's place in the usage order. Estimates are marked `~`.

Every drill of 8 also holds one reactable low, such as Bryan's snake edge: a single low from standing that takes at least 25 frames to hit (`--low-frames`). It is drawn by usage too, and counts toward the 8. The program says so if a character has none.

## Which strings are kept

Every string with usage data (GoD+ ranked play) is walked hit by hit, assuming the earlier hits were blocked. Every follow-up from the same point is considered together.

- **Kept:** you can duck a high, low parry a low, jab through a gap, sidestep a hit, fuzzy guard, or block it all and punish the last hit.
- **Kept with earlier counterplay:** the string reaches a mid/low 50/50, but an earlier hit can be ducked, parried, interrupted or sidestepped. Law's Junkyard Kick (`b+2,3,4`) is kept because hit 2 can be low parried.
- **The earliest answer wins:** the first duck, low parry, jab or confirmed sidestep that holds up under the rules below is the answer, and nothing after it is looked at. Strings that differ only after that point, such as `b+2,3,4` and `b+2,3,d+4`, are drilled once, as the most used one with their usage added up.
- **Ducks need time to punish:** ducking a high is only an answer if you can see it whiff (about 15 frames) and finish a launcher (about 15 more) before any follow-up lands. In Law's `1,1,1` and `1,1,2` the next hit lands 17 to 20 frames after the second jab, so ducking that jab is not an answer.
- **No needless guesses:** a duck, jab or sidestep is not an answer if another follow-up beats it and can't be told apart in time, however rare. A high and a mid that can't be told apart are a 50/50 like a mid and a low, unless the high jails. Law's `1,1,1` and `1,1,2` are both left out for that.
- **Slow hits can be reacted to:** the time to react to a follow-up is its startup plus the frames the previous hit is minus on block. Two options can be told apart if their startup is at least 4 frames apart and the slower one leaves 25 or more to react. Then the slower one can be fuzzy guarded, a sidestep can wait for it, and a mid and a low are not a 50/50. Law's `1,1,1` and `1,1,2` are only 3 frames apart, so they can't. Law's `f,F+2,f+1+2` (31 startup after a hit that is -6, so 37 frames) is kept even though `f,F+2,1` catches an early step.
- **Left out:** a mid/low 50/50 with nothing before it, strings that start with a low too fast to react to, strings with a throw or unblockable, strings that only need blocking and leave nothing to punish, and strings that need heat or a stance the recording can't enter.

Two settings decide the close calls:

| Option | Default | Meaning |
| --- | --- | --- |
| `--low-frames` | 25 | A low this slow or slower can be blocked on reaction, so it can't be half of a 50/50. Strings that open with a faster low are left out. |
| `--rare-ratio` | 0.5 | When low parrying, ignore a mid follow-up that beats the parry if it is used less than this share of the string. `0` ignores none. |

`--rare-ratio` matters for Junkyard: the low parry on hit 2 loses to the mid `b+2,1`, which is used much less. Low parries get this leeway because standing block loses to the low. The drill description says so whenever this applies. Here usage is compared by each move's position in djab.gg's usage order.

### Sidesteps

A hit counts as steppable when it does not jail, is not homing, and leaves at least 6 free frames after blocking the hit before it. Change the number with `--step-frames`.

djab.gg has no data on how well a move tracks, so these are marked "tracking not checked", are listed after any other answer, and never justify keeping a 50/50. Steps known to work go in `steppable.json`, which lists the moves per character whose last hit can be stepped, such as Law's `b+1,2,2`. Those are trusted fully, and longer strings that pass through a listed move get the same answer.

## Limits

- **Crouching is as fast as the game allows,** going by [Wavu Wiki](https://wavu.wiki/t/Crouch). Down is held for 6 frames before while-standing moves and generic crouching ones like `FC.1`, and 11 before a character's own full crouch moves like `FC.df+3`. While-standing moves come out of a crouch dash only where a source gives an input that is quicker than that: `d,df,f,n` for Nina, `d,df,f,b` for Bryan's `ws2` and `ws4`, and `df+3,n` for [Reina](https://wavu.wiki/t/Reina_strategy), whose `df+3` enters the dash at once. The button never goes with the dash's forward, because that is a move of the dash. A Kazuya style `f,n,d,df` into back blocks at first and [only reaches crouch from frame 7](https://wavu.wiki/t/Kazuya_movelist), so holding down is quicker. `CROUCH_DASH` in `stringdefense/notation.py` lists them. These timings haven't been checked in the game.
- **Playback has not been tested in the game.** The files load in OpenDojo's own decoder, but OpenDojo's notes say each recorded input also carries a checksum of the game's state, and that a wrong one can make playback drift. Generated inputs use OpenDojo's default value because the real one only exists in the game.
- Input timing uses the earliest cancel point, so strings are not delayed.
- Stance mix-ups after a string are not considered.

## Building the .exe

The StringDefense workflow builds and checks it on Windows for every change, and attaches it to the run. To build it yourself on Windows:

```
pip install pyinstaller
pyinstaller --onefile --windowed --name StringDefense --add-data "steppable.json;." generate.py
```

## Tests

```
python tests/test_stringdefense.py
```
