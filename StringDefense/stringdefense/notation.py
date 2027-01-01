"""Turns move notation and cancel timing into practice-recording inputs."""
import re

LEAD_IN = 30       # neutral before the string, so playback is easy to read
TAIL = 60          # neutral afterwards, so the defender can take their punish
TAP = 2            # frames a direction or button is held
LEAD = 3           # press this many frames before the earliest cancel point
MIN_GAP = 4        # frames between the starts of two presses
DEFAULT_GAP = 15   # used when the site has no cancel timing

# Crouch timing from https://wavu.wiki/t/Crouch
HALF_CROUCH = 6     # frames of holding down before while-standing moves work
FULL_CROUCH = 11    # frames of holding down before full crouch moves work

# What to hold before the opener for moves that do not start standing. The crouches
# are the fastest ones, so a while-standing move is pressed right on release.
SETUPS = {
    "standing": [],
    "ws": [("d", ".", HALF_CROUCH)],
    "FC": [("d", ".", FULL_CROUCH)],    # less for the generic ones
    "SS": [("u", ".", TAP), ("n", ".", 8)],
}

# Characters with a crouch dash and its input, from their pages on wavu.wiki.
# Lili and Nina have a qcf step too, but theirs doesn't lead to while-standing
# moves the same way: https://tekken.fandom.com/wiki/Crouch_Dash
_FNDF = ("f", "n", "d", "df")
_QCF = ("d", "df", "f")
CROUCH_DASH = {
    "armor-king": _FNDF, "bob": _FNDF, "devil-jin": _FNDF, "heihachi": _FNDF, "hwoarang": _FNDF,
    "jin": _FNDF, "kazuya": _FNDF, "king": _FNDF, "reina": _FNDF,
    "bryan": _QCF, "dragunov": _QCF, "feng": _QCF, "leo": _QCF, "paul": _QCF, "raven": _QCF,
}


def crouch_frames(direction, buttons):
    """How long to hold down before a full crouch move.

    The generic ones, such as FC.1 and jumping attacks, already work from half
    crouch. A character's own, such as FC.df+3, need the full one.
    """
    generic = direction in ("u", "ub", "uf") or (direction == "n" and buttons in ("1", "2", "3", "4"))
    return HALF_CROUCH if generic else FULL_CROUCH


def dash_events(motion):
    """A crouch dash, one frame per direction, ending on forward.

    It is the fastest way into a while-standing move. The button goes with the
    back that follows, which keeps the dash's own moves from coming out.
    """
    return [(d, ".", 1) for d in motion] + ([] if motion[-1] == "f" else [("f", ".", 1)])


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


def string_events(steps, situation="standing", crouch_dash=None):
    """Builds events for a string.

    `steps` is a list of (inputs, window), where window is the site's cancel
    window for that step in frames from the start of the previous hit.
    `crouch_dash` is the input of one to start while-standing moves with.
    """
    if situation not in SETUPS:
        raise NotationError(f"starts from {situation}, which needs a manual setup")
    dash = crouch_dash and situation == "ws"
    setup = dash_events(crouch_dash) if dash else SETUPS[situation]
    if situation == "FC":
        direction, buttons, _ = parse_inputs(steps[0][0])[0]
        # A move that starts with plain down needs it pressed anew.
        setup = [("db" if direction == "d" else "d", ".", crouch_frames(direction, buttons))]
    events = [("n", ".", LEAD_IN)] + list(setup)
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
            if not index and not number and direction == "n":
                if situation == "FC":
                    direction = "d"     # letting go of down would stand up
                elif dash:
                    direction = "b"
            if number and direction != "n" and events[-1][0] == direction:
                events.append(("n", ".", TAP))    # f,F needs a release between
            events.append((direction, buttons, TAP))
            since_press = TAP
            if held and buttons != ".":
                events.append((direction, ".", 8))
                since_press += 8
    events.append(("n", ".", TAIL))
    return events
