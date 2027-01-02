"""Makes a drill the one OpenDojo loads by itself.

OpenDojo's autosave keeps one file per CPU character, `_autosave_law.drill.txt`,
and loads it when practice mode starts against them. It only does so while the
file `_autosave_enabled` exists, which is its Settings toggle. Reference:
dll/src/autosave.cpp in github.com/sirmammingtonham/opendojo.
"""
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from . import library

GAME_EXE = "Polaris-Win64-Shipping.exe"


def back_up(current, character, now=None):
    """Copies a drill to a new file that OpenDojo lists like any other."""
    now = now or datetime.now()
    content = current.read_bytes()
    # Only the title changes, so that it can be told apart in the drill list.
    title = f"Backup {character} {now:%Y-%m-%d %H:%M:%S}".encode()
    content = re.sub(rb"(?m)^name:[^\r\n]*", b"name:         " + title, content, count=1)
    stem, number = f"backup_{character}_{now:%Y%m%d_%H%M%S}", 1
    while True:
        path = current.with_name(stem + (f"_{number}" if number > 1 else "") + ".drill.txt")
        try:
            with open(path, "xb") as file:    # never overwrites another backup
                file.write(content)
            return path
        except FileExistsError:
            number += 1


def already_saved(current):
    """True if a saved drill in the folder has the same recordings."""
    drill = library.read(current)
    if drill is None:
        return False
    others = (library.read(p) for p in current.parent.glob("*.drill.txt")
              if not p.name.startswith(library.ACTIVE))
    return any(other and library.same(drill, other) for other in others)


def install(folder, character, content, now=None):
    """Replaces the drill that loads for a character.

    Returns (path of the old drill's backup or None, whether autosave was off).
    There is no backup if the old drill is also saved under another name. The
    old drill stays in place if it can't be backed up.
    """
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    current = folder / f"_autosave_{character}.drill.txt"
    backup = None
    if current.exists() and not already_saved(current):
        backup = back_up(current, character, now)
    new = current.with_name(current.name + ".tmp")
    new.write_bytes(content)
    os.replace(new, current)
    marker = folder / "_autosave_enabled"
    was_off = not marker.exists()
    if was_off:
        marker.write_text("autosave enabled\n", encoding="utf-8", newline="\n")
    return backup, was_off


def activate(path, log):
    """Makes a saved drill the one that loads by itself, and says what it did."""
    path = Path(path)
    drill = library.read(path)
    if drill is None or not re.fullmatch(r"[a-z0-9_]+", drill.character) or drill.character == "unknown":
        raise ValueError(f"{path.name} doesn't say which character it is for")
    who = drill.character.replace("_", " ").title()
    running = game_running()
    backup, was_off = install(path.parent, drill.character, path.read_bytes())
    if backup:
        log(f"Backed up the drill you had for {who} as {backup.name}")
    log(f"{drill.name or path.name} loads the next time you practice against {who}")
    if was_off:
        log("Turned on autosave in OpenDojo's settings, which is what loads it")
    if running and was_off:
        log("TEKKEN 8 is running: restart it so OpenDojo notices")
    elif running:
        log(f"TEKKEN 8 is running: if you are practicing against {who} right now, leaving saves your "
            "old drill over this one. Load it from the F12 menu, or make it active again after leaving")


def game_running():
    if sys.platform != "win32":
        return False
    try:
        listing = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH", "/FI", f"IMAGENAME eq {GAME_EXE}"],
            capture_output=True, text=True, errors="replace", timeout=10,
            creationflags=subprocess.CREATE_NO_WINDOW).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return GAME_EXE.lower() in listing.lower()
