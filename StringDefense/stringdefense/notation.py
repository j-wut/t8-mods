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

# While-standing moves that come out of a crouch dash sooner than by holding down,
# by button, with the last direction pressed together with the button. Letting go
# of the stick in the dash gives the while-standing move of any button that the
# dash has no move of its own for. The other buttons hold down. The buttons are
# from each character's movelist, such as https://wavu.wiki/t/Leo_movelist.
_WAVE, _QUARTER, _REINA = "f n d df n", "d df f n", "df+3 n n"
CROUCH_DASH = {
    "armor-king": {"3+4": _WAVE},
    "bob": {"3+4": _WAVE},
    "heihachi": {"1+2": _WAVE, "3+4": _WAVE},
    "hwoarang": {"1": _WAVE, "2": _WAVE, "1+2": _WAVE, "3+4": _WAVE},
    "jin": {"3": _WAVE, "1+2": _WAVE, "3+4": _WAVE},
    "kazuya": {"3+4": _WAVE},
    "king": {"2": _WAVE, "3": _WAVE, "3+4": _WAVE},
    "dragunov": {"1+2": _QUARTER},
    "feng": {"3": _QUARTER, "4": _QUARTER},
    "leo": {"3": _QUARTER, "4": _QUARTER, "1+2": _QUARTER},
    "lili": {"4": _QUARTER},
    "paul": {"4": _QUARTER},
    "raven": {"3+4": _QUARTER},
    # ws2 and ws4 take b+2 and b+4, https://wavu.wiki/t/Bryan_movelist
    "bryan": {"1": _QUARTER, "3": _QUARTER, "3+4": _QUARTER, "2": "d df f b", "4": "d df f b"},
    # Any direction except f, https://wavu.wiki/t/Nina_movelist
    "nina": {"*": _QUARTER},
    # df+3 enters the dash at once, but 1 and 2 are always the dash's, https://wavu.wiki/t/Reina_strategy
    "reina": {"3": _REINA, "4": _REINA, "1+2": _REINA, "3+4": _REINA},
}
# Everyone whose d,df,f is a crouch dash with moves of its own.
QUARTER_DASH = {"bryan", "dragunov", "feng", "leo", "lili", "nina", "paul", "raven"}
# Everyone whose crouch dash is f,n,d,df. Back blocks early in the dash and only
# leads to while-standing moves later on, https://wavu.wiki/t/Kazuya_movelist.
WAVE_DASH = {"armor-king", "bob", "devil-jin", "heihachi", "hwoarang", "jin", "kazuya", "king", "reina"}
# Those known to get while-standing moves by letting go at d,df.
SHORT_DASH = {"dragunov", "feng"}
# Moves that only enter the crouch dash.
BUTTON_DASH = {"reina": "df+3"}


def dash_input(crouch_dash, buttons):
    """The directions of a while-standing move out of a crouch dash, or None."""
    dashes = crouch_dash or {}
    motion = dashes.get(buttons) or dashes.get("*")
    return motion.split() if motion else None


def crouch_frames(direction, buttons):
    """How long to hold down before a full crouch move.

    The generic ones, such as FC.1 and jumping attacks, already work from half
    crouch. A character's own, such as FC.df+3, need the full one.
    """
    generic = direction in ("u", "ub", "uf") or (direction == "n" and buttons in ("1", "2", "3", "4"))
    return HALF_CROUCH if generic else FULL_CROUCH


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
    `crouch_dash` is the character's entry in CROUCH_DASH.
    """
    if situation not in SETUPS:
        raise NotationError(f"starts from {situation}, which needs a manual setup")
    setup, dash = SETUPS[situation], None
    direction, buttons, _ = parse_inputs(steps[0][0])[0]
    if situation == "ws" and direction == "n":
        dash = dash_input(crouch_dash, buttons)
        if dash:
            setup = [(d, button or ".", TAP if button else 1)
                     for d, _, button in (step.partition("+") for step in dash[:-1])]
    if situation == "FC":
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
                    direction = dash[-1]
            if number and direction != "n" and events[-1][0] == direction:
                events.append(("n", ".", TAP))    # f,F needs a release between
            events.append((direction, buttons, TAP))
            since_press = TAP
            if held and buttons != ".":
                events.append((direction, ".", 8))
                since_press += 8
    events.append(("n", ".", TAIL))
    return events
