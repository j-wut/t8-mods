"""Writes OpenDojo `.drill.txt` files.

Format reference: dll/src/drill.cpp in github.com/sirmammingtonham/opendojo.
One file holds up to 8 recordings, one per practice slot.
"""
import re
from dataclasses import dataclass, field

MAX_RECORDINGS = 8
MAX_EVENTS = 1800
MAX_FRAMES_PER_EVENT = 255
DIRECTIONS = {"n", "u", "d", "f", "b", "uf", "df", "ub", "db"}


@dataclass
class Recording:
    name: str
    events: list  # (direction, buttons, frames), buttons such as "1+2" or "."


@dataclass
class Drill:
    name: str
    character: str
    description: str = ""
    cpu_side: str = "p2"
    recordings: list = field(default_factory=list)


def _one_line(text):
    return re.sub(r"[\r\n\0]+", " ", text).strip()


def _split_long(events):
    """An event stores its length in one byte, so longer holds are split."""
    for direction, buttons, frames in events:
        if direction not in DIRECTIONS:
            raise ValueError(f"unknown direction: {direction}")
        if not re.fullmatch(r"\.|[1-4](\+[1-4])*", buttons):
            raise ValueError(f"bad buttons: {buttons}")
        while frames > 0:
            step = min(frames, MAX_FRAMES_PER_EVENT)
            yield direction, buttons, step
            frames -= step


def encode(drill):
    if not 1 <= len(drill.recordings) <= MAX_RECORDINGS:
        raise ValueError(f"a drill holds 1 to {MAX_RECORDINGS} recordings")
    lines = drill.description.splitlines() or [""]
    out = ["# OpenDojo drill", f"name:         {_one_line(drill.name)}",
           "description_format: pipe_lines", f"description: {lines[0]}"]
    out += [f"description_line: |{line}" for line in lines[1:]]
    out += [f"character:    {drill.character}", f"cpu_side:     {drill.cpu_side}",
            f"recordings:   {len(drill.recordings)}", "#"]
    for number, rec in enumerate(drill.recordings, 1):
        events = list(_split_long(rec.events))
        if not 1 <= len(events) <= MAX_EVENTS:
            raise ValueError(f"{rec.name}: a recording holds 1 to {MAX_EVENTS} events")
        out += ["", f"--- recording {number}", f"name:         {_one_line(rec.name)}",
                f"events:       {len(events)}",
                f"total_frames: {sum(e[2] for e in events)}", "#"]
        out += [f"  {d:<2}   {b:<5}  {f:>4}" for d, b, f in events]
    return "\n".join(out) + "\n"


def decode(text):
    """Reads a drill file. Raises ValueError if it holds no recordings."""
    drill, rec, header = Drill("", ""), None, True
    description = []
    for line in text.splitlines():
        if line.startswith("---"):
            header, rec = False, Recording("", [])
            drill.recordings.append(rec)
            continue
        if header and line.startswith("description_line:"):
            description.append(line.split(":", 1)[1].strip().removeprefix("|"))
            continue
        if not line.strip() or line.startswith("#"):
            continue
        key, colon, value = line.partition(":")
        if colon and not line[0].isspace():
            value = value.strip()
            if rec and key == "name":
                rec.name = value
            elif header and key in ("name", "character", "cpu_side"):
                setattr(drill, key, value)
            elif header and key == "description":
                description.append(value)
        elif rec:
            direction, buttons, frames, *meta = line.split()
            rec.events.append((direction, buttons, int(frames), *meta))
    if not drill.recordings:
        raise ValueError("no recordings")
    drill.description = "\n".join(description)
    return drill


def slugify(name):
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "drill"
