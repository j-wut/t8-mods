"""The drills saved in OpenDojo's folder, and the answers they come with."""
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import opendojo
from .recognise import Found, Recogniser

ACTIVE = "_autosave_"    # OpenDojo loads _autosave_<character>.drill.txt by itself
MAX_BYTES = 4 * 1024 * 1024    # OpenDojo's own limit

# What the short form in a recording's name ("b+2,3,4: parry 2") stands for.
# OpenDojo keeps the names when it saves a drill again, but not the description.
SHORT = {"duck": "duck hit {} and punish", "parry": "low parry hit {}",
         "interrupt": "jab before hit {}", "step": "sidestep hit {}",
         "fuzzy": "fuzzy guard hit {}", "punish": "block it all and punish", "low": "block low"}
LABEL = re.compile(rf"(.+): ({'|'.join(SHORT)}) (\d+)")


@dataclass
class Saved:
    path: Path
    drill: opendojo.Drill
    when: datetime
    is_active_file: bool    # the file OpenDojo loads, not a saved copy
    active: bool = False    # the same drill as the one OpenDojo loads


@dataclass
class Solution:
    string: str
    usage: str = ""
    answer: str = ""
    others: list = field(default_factory=list)
    note: str = ""
    number: int = 0     # which recording of the drill it belongs to


def read(path):
    """The drill in a file, or None if it isn't one."""
    try:
        if path.stat().st_size > MAX_BYTES:
            return None
        return opendojo.decode(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return None


def same(a, b):
    return a.character == b.character and a.recordings == b.recordings


def same_inputs(a, b):
    """Like same(), but ignores what OpenDojo may change when saving again."""
    def inputs(drill):
        out = []
        for rec in drill.recordings:
            held = []
            for direction, buttons, frames, *_ in rec.events:
                if held and held[-1][:2] == [direction, buttons]:
                    held[-1][2] += frames
                else:
                    held.append([direction, buttons, frames])
            out.append((rec.name, held))
        return out
    return a.character == b.character and inputs(a) == inputs(b)


def saved_drills(folder):
    """Every drill in the folder, newest first.

    The file that OpenDojo loads is only listed if no saved drill matches it.
    """
    found = []
    try:
        paths = sorted(Path(folder).glob("*.drill.txt"))
    except OSError:
        return []
    for path in paths:
        drill = read(path)
        if drill:
            try:
                when = datetime.fromtimestamp(path.stat().st_mtime)
            except OSError:
                continue
            found.append(Saved(path, drill, when, path.name.startswith(ACTIVE)))
    listed = []
    for current in (s for s in found if s.is_active_file):
        copies = [s for s in found if not s.is_active_file and same_inputs(s.drill, current.drill)]
        for copy in copies:
            copy.active = True
        if not copies:
            current.active = True
            listed.append(current)
    listed += [s for s in found if not s.is_active_file]
    return sorted(listed, key=lambda s: s.when, reverse=True)


def solve(drill, analyzer, usage_of, character=""):
    """Works out the answers from frame data, whoever made the drill.

    `usage_of(move id)` gives the text for the usage column. `character` is
    the site's id, for crouch dashes.
    """
    recogniser, out = Recogniser(analyzer.moves, character), []
    for number, rec in enumerate(drill.recordings, 1):
        label = LABEL.fullmatch(rec.name)
        if label and label[1] in analyzer.moves:
            found = [Found(label[1])]
        else:
            found = recogniser.moves_in(rec.events)
            if not any(f.move_id for f in found) and rec.name in analyzer.moves:
                found = [Found(rec.name)]
        if not found:
            out.append(Solution(rec.name, note="no attacks in this recording", number=number))
        for f in found:
            if not f.move_id:
                out.append(Solution(f.press, note="not a move the frame data has", number=number))
                continue
            solution = Solution(f.move_id, usage_of(f.move_id), number=number)
            if len(analyzer.chain(f.move_id)) < 2:
                solution.answer, solution.note = analyzer.single(f.move_id)
            else:
                verdict = analyzer.judge(f.move_id)
                if verdict.answers:
                    solution.answer = verdict.answers[0].text
                    solution.others = [a.text for a in verdict.answers[1:3]]
                    solution.note = "; ".join(a.caveat for a in verdict.answers[:3] if a.caveat)
                elif verdict.reason.startswith("block only"):
                    solution.answer, solution.note = "block it all", "nothing to punish on block"
                else:
                    solution.answer, solution.note = verdict.reason, "no solution"
            if f.stance:
                solution.note = "; ".join(filter(None, [
                    solution.note, "goes into a stance, what follows isn't solved"]))
            out.append(solution)
    return out


def solutions(drill):
    """The answer to each recording, as far as the file says."""
    described = {}
    for line in drill.description.splitlines():
        match = re.fullmatch(r"(.+?) \((~?[\d.e+-]+%)\): (.+)", line)
        if match:
            described[match[1]] = match[2], match[3]
    out = []
    for number, rec in enumerate(drill.recordings, 1):
        label = LABEL.fullmatch(rec.name)
        string = label[1] if label else rec.name
        if string in described:
            usage, text = described[string]
            notes = re.findall(r" \[([^\]]+)\]", text)
            answer, *others = re.sub(r" \[[^\]]+\]", "", text).split(" or ")
            out.append(Solution(string, usage, answer, others, "; ".join(notes), number))
        elif label:
            out.append(Solution(string, answer=SHORT[label[2]].format(label[3]), number=number))
        else:
            out.append(Solution(string, note="no solution saved with this drill",
                                number=number))
    return out
