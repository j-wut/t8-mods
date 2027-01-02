"""Works out which moves and strings a practice recording plays."""
from dataclasses import dataclass

from . import notation

RISE = 6            # frames a while-standing move works after full crouch, less after half
SIDESTEP = 30       # a sidestep move comes this soon after the tap
CHORD = 2           # buttons this close together are one press
DASH_GAP = 15       # the same for a crouch dash
MOTION = 30         # frames for the directions of f,F and the like
HELD = 8            # frames for a hopkick to count as UF instead of uf
LATE = 10           # slack after the last cancel frame, still too early for a new move
NO_WINDOW = 40      # cancel window for moves the site has none for
DOWN = {"d", "db", "df"}


@dataclass
class Press:
    time: int
    direction: str
    buttons: str
    run: int            # which direction run it is in
    dashed: bool = False    # came out of a crouch dash entered with a button


@dataclass
class Found:
    move_id: str = ""   # empty if the press isn't a known move
    press: str = ""
    stance: str = ""    # the string went into a stance, so the rest is unknown


def timeline(events):
    """(button presses, [[direction, start, end]]) of a recording."""
    runs, presses, held, now, last = [], [], set(), 0, None
    for direction, buttons, frames, *_ in events:
        if runs and runs[-1][0] == direction:
            runs[-1][2] = now + frames
        else:
            runs.append([direction, now, now + frames])
        down = set() if buttons == "." else set(buttons.split("+"))
        new = down - held
        if new:
            if last and now - last.time <= CHORD and set(last.buttons.split("+")) <= down:
                last.buttons = "+".join(sorted(set(last.buttons.split("+")) | new))
            else:
                last = Press(now, direction, "+".join(sorted(new)), len(runs) - 1)
                presses.append(last)
        held, now = down, now + frames
    return presses, runs


class Recogniser:
    def __init__(self, moves, character=""):
        self.moves, self.character = moves, character
        self.openers, self.children = [], {}
        for move_id, move in moves.items():
            if move["conditions"]:
                continue
            try:
                steps = notation.parse_inputs(",".join(i.strip(",") for i in move["inputs"]))
            except notation.NotationError:
                continue
            if move["parent"]:
                self.children.setdefault(move["parent"], []).append((move_id, steps))
            elif move["situation"] in notation.SETUPS and steps[-1][1] != ".":
                self.openers.append((move_id, move["situation"], steps))
        # The longest input wins, so f,F+2 is not read as f+2.
        self.openers.sort(key=lambda o: -len(o[2]))

    def moves_in(self, events):
        """What the recording does, as the last move of each string."""
        presses, runs = timeline(events)
        if self.character in notation.BUTTON_DASH:
            self._drop_dash_presses(presses, runs)
        found, index = [], 0
        while index < len(presses):
            opener, used = self._opener(presses, runs, index)
            if not opener:
                press = presses[index]
                text = press.buttons if press.direction == "n" else f"{press.direction}+{press.buttons}"
                found.append(Found(press=text))
                index += 1
                continue
            move, start = opener, presses[index].time
            index += used
            while index < len(presses):
                child = self._follow_up(move, start, presses, index)
                if not child:
                    break
                move, start, used = child
                index += used
            stance = self._stance(move, start, presses, index, runs)
            found.append(Found(move, stance=stance))
            if stance:
                break
        return found

    def _opener(self, presses, runs, index):
        press = presses[index]
        before = press.time
        situations, shortest = ["standing"], 1
        dash = self._dash(runs, press)
        crouched = 0
        past = runs[:press.run + 1]
        if press.direction not in DOWN | {"n"} and before - past[-1][1] <= 1:
            past = past[:-1]    # straight from crouching, such as FC.uf+4
        for direction, start, end in reversed(past):
            if direction not in DOWN:
                break
            crouched += min(end, before) - start
        if dash == "ws":
            situations = ["ws"]
            press.direction = "n"
        elif crouched >= notation.HALF_CROUCH:
            situations.insert(0, "FC")
        elif dash:
            # A move of the dash itself. Only one written with its motion is
            # known here, a plain f+2 would be the wrong one.
            shortest = 3
        elif press.direction == "n" and press.run:
            direction, start, end = runs[press.run - 1]
            crouched = end - start
            if direction in DOWN and crouched >= notation.HALF_CROUCH \
                    and before - end <= min(RISE, crouched - notation.HALF_CROUCH + 1):
                situations.insert(0, "ws")
            elif direction in ("u", "d") and end - start < HELD and 3 <= before - end <= SIDESTEP:
                situations.insert(0, "SS")
        for situation in situations:
            for loose in (False, True):
                matches = []
                for move_id, where, steps in self.openers:
                    if where != situation or len(steps) < shortest or (
                            situation == "FC" and crouched < notation.crouch_frames(*steps[0][:2])):
                        continue
                    used = self._matches(steps, presses, runs, index, loose)
                    if used:
                        matches.append((move_id, steps, used))
                if matches:
                    size = len(matches[0][1])
                    matches = [m for m in matches if len(m[1]) == size]
                    run = runs[presses[index + matches[0][2] - 1].run]
                    held = run[2] - press.time >= HELD
                    matches.sort(key=lambda m: m[1][-1][2] != held)
                    return matches[0][0], matches[0][2]
                if situation not in ("FC", "ws"):
                    break       # only crouching lets a plain button ignore the direction
        return None, 0

    def _drop_dash_presses(self, presses, runs):
        """Takes out presses that only enter the dash, so they aren't read as a move."""
        entry = notation.BUTTON_DASH[self.character]
        for index in range(len(presses) - 1, 0, -1):
            dash, press = presses[index - 1], presses[index]
            if (f"{dash.direction}+{dash.buttons}" == entry and press.direction == "n"
                    and press.run == dash.run + 1 and press.time - runs[dash.run][2] <= DASH_GAP):
                press.dashed = True
                del presses[index - 1]

    def _dash(self, runs, press):
        """The crouch dash right before a press: "ws" or "other" for its move."""
        dashes = notation.CROUCH_DASH.get(self.character)
        motion = notation.dash_input(dashes, press.buttons)
        if press.dashed:
            return "ws" if motion else "other"
        directions, run = [], press.run
        while run >= 0 and len(directions) < 6 and press.time - runs[run][2] <= DASH_GAP:
            directions.insert(0, runs[run][0])
            run -= 1
        if self.character in notation.BUTTON_DASH and directions[-5:] == ["f", "n", "d", "df", "n"]:
            return "ws" if motion else "other"
        if motion:
            quarter = self.character in notation.QUARTER_DASH
            if directions[-len(motion):] in [motion] + quarter * [motion[:-1] + ["b"]]:
                return "ws"
            # Holding the dash's f is fine for a button it has no move for.
            if quarter and motion[-1] == "n" and press.buttons in dashes and directions[-3:] == motion[:-1]:
                return "ws"
        if self.character in notation.SHORT_DASH and directions[-3:] == ["d", "df", "n"]:
            return "ws"
        if self.character in notation.WAVE_DASH and directions[-5:] == ["f", "n", "d", "df", "b"]:
            _, start, _ = runs[press.run - 2]
            if runs[press.run - 1][2] - start >= notation.HALF_CROUCH:
                return "ws"
        quarter = self.character in notation.QUARTER_DASH
        return "other" if quarter and directions[-3:] == ["d", "df", "f"] else ""

    def _matches(self, steps, presses, runs, index, loose):
        """How many presses an opener's input takes from here, or 0."""
        first = next(i for i, s in enumerate(steps) if s[1] != ".")
        press = presses[index]
        direction, buttons, _ = steps[first]
        if press.buttons != buttons:
            return 0
        if press.direction != direction and not (loose and direction == "n" and press.direction in DOWN | {"b"}):
            return 0
        # Directions before the button, walking back through the stick.
        run = press.run - 1
        for number in range(first - 1, -1, -1):
            wanted = steps[number][0]
            if wanted == steps[number + 1][0] == "n":
                continue
            if wanted != "n":
                while run >= 0 and runs[run][0] == "n":
                    run -= 1
            if run < 0 or runs[run][0] != wanted or press.time - runs[run][2] > MOTION:
                return 0
            run -= 1
        # Presses that belong to the opener itself, such as f+2~1.
        for offset, (direction, buttons, _) in enumerate(steps[first + 1:], 1):
            if index + offset >= len(presses):
                return 0
            after = presses[index + offset]
            if (after.buttons != buttons or direction not in ("n", after.direction)
                    or after.time - presses[index + offset - 1].time > 10):
                return 0
        return len(steps) - first

    def _window(self, move_id):
        window = self.moves[move_id]["window"]
        return (window["earliest"], window["latest"]) if window else (0, NO_WINDOW)

    def _follow_up(self, parent, start, presses, index):
        """(move, its start, presses used) for a press that continues a string."""
        press, options = presses[index], []
        for move_id, steps in self.children.get(parent, []):
            following = presses[index + 1:index + len(steps)]
            if steps[0][1] != press.buttons or [p.buttons for p in following] != [s[1] for s in steps[1:]]:
                continue
            earliest, latest = self._window(move_id)
            if press.time - start > latest + LATE:
                continue
            direction = steps[0][0]
            if direction == press.direction or direction == "n":
                options.append((-len(steps), direction != press.direction, move_id,
                                max(press.time, start + earliest)))
        if not options:
            return None
        size, _, move_id, begins = min(options)
        return move_id, begins, -size

    def _stance(self, move, start, presses, index, runs):
        """The stance a held direction leads to after a string, if it goes on."""
        if index >= len(presses):
            return ""
        for move_id, steps in self.children.get(move, []):
            if any(buttons != "." for _, buttons, _ in steps):
                continue
            latest = self._window(move_id)[1]
            for direction, begins, _ in runs:
                if direction == steps[0][0] and start < begins <= start + latest + LATE \
                        and begins < presses[index].time:
                    return move_id
        return ""
