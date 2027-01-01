"""Turns move notation and cancel timing into practice-recording inputs."""
import re

LEAD_IN = 30       # neutral before the string, so playback is easy to read
TAIL = 60          # neutral afterwards, so the defender can take their punish
TAP = 2            # frames a direction or button is held
LEAD = 3           # press this many frames before the earliest cancel point
MIN_GAP = 4        # frames between the starts of two presses
DEFAULT_GAP = 15   # used when the site has no cancel timing

# What to hold before the opener for moves that do not start standing.
SETUPS = {
    "standing": [],
    "ws": [("d", ".", 25), ("n", ".", 2)],
    "FC": [("d", ".", 25)],
    "SS": [("u", ".", TAP), ("n", ".", 8)],
}

_TOKEN = re.compile(r"(?:(?P<dir>[udfb]{1,2}|[UDFB]{1,2}|n)(?:\+|$))?(?P<btn>[1-4](?:\+[1-4])*)?")


class NotationError(ValueError):
    pass


def parse_inputs(text):
    """Splits "f,F+2~1" into [(direction, buttons, held)] presses."""
    presses = []
    for token in re.split(r"[,~]", text.strip(",")):
        m = _TOKEN.fullmatch(token)
        if not token or not m:
            raise NotationError(f"can't convert {text!r}")
        direction = m.group("dir") or "n"
        if direction.lower() not in {"n", "u", "d", "f", "b", "uf", "df", "ub", "db"}:
            raise NotationError(f"can't convert {text!r}")
        presses.append((direction.lower(), m.group("btn") or ".", direction.isupper()))
    return presses


def string_events(steps, situation="standing"):
    """Builds events for a string.

    `steps` is a list of (inputs, window), where window is the site's cancel
    window for that step in frames from the start of the previous hit.
    """
    if situation not in SETUPS:
        raise NotationError(f"starts from {situation}, which needs a manual setup")
    events = [("n", ".", LEAD_IN)] + list(SETUPS[situation])
    since_press = 0
    for index, (inputs, window) in enumerate(steps):
        if index:
            # The opener starts when pressed, later hits start at their cancel
            # point, which is LEAD frames after they are pressed.
            target = window["earliest"] if window else DEFAULT_GAP
            target = max(MIN_GAP, target - LEAD if index == 1 else target)
            if target > since_press:
                events.append(("n", ".", target - since_press))
        for number, (direction, buttons, held) in enumerate(parse_inputs(inputs)):
            if situation == "FC" and not index and not number and direction == "n":
                direction = "d"     # letting go of down would stand up
            if number and direction != "n" and events[-1][0] == direction:
                events.append(("n", ".", TAP))    # f,F needs a release between
            events.append((direction, buttons, TAP))
            since_press = TAP
            if held and buttons != ".":
                events.append((direction, ".", 8))
                since_press += 8
    events.append(("n", ".", TAIL))
    return events
