"""Decides which strings are worth drilling and what the right answer is.

A string is walked hit by hit from its second hit, with the defender blocking
everything so far. At each point every follow-up the character has is looked at
together, because strings that share an opening can form a mix-up even when
each one looks harmless alone.
"""
from dataclasses import dataclass, field

STANDING_BEATS = {"h", "m"}       # standing block deals with these
EITHER = {"sl", "sm"}             # special low / special mid: blockable both ways
KNOWN = {"h", "m", "l"} | EITHER


@dataclass
class Settings:
    # A low at least this slow can be blocked on reaction. Snake edges are
    # around 29.
    low_frames: int = 25
    # A follow-up can be reacted to if its startup plus the frames the previous
    # hit is minus on block reach this. Law's f,F+2,f+1+2 has 31 + 6.
    react_frames: int = 25
    # Two follow-ups can be told apart (a fuzzy guard) if they are at least
    # this many frames apart. Law's 1,1,1 and 1,1,2 are only 3 apart.
    fuzzy_margin: int = 4
    # When picking counterplay before a mix-up, a follow-up that beats it is
    # ignored if it is used this much less than the string itself. djab.gg
    # publishes an order rather than counts for most moves, so usage is
    # approximated as 1 / position.
    rare_ratio: float = 0.5
    # A ducked high can only be punished if no follow-up lands within this many
    # frames of it: about 15 to see the whiff and 15 for a launcher's startup.
    duck_frames: int = 30
    # Frames the defender must be free before a hit to jab it out.
    interrupt_frames: int = 11
    # Block disadvantage at which the last hit can be punished.
    punish_frames: int = 10
    # Moves whose hit is known to lose to a sidestep.
    steppable: frozenset = frozenset()
    # A hit that does not jail, is not homing and leaves the defender free for
    # this long can be sidestepped. The site has no tracking data, so these
    # steps are never the reason a 50/50 is kept. 0 turns them off.
    step_frames: int = 6


@dataclass
class Answer:
    kind: str       # parry, duck, interrupt, step, fuzzy, punish, low
    hit: int        # 1-based number of the hit it deals with
    text: str
    caveat: str = ""
    sure: bool = True


@dataclass
class Verdict:
    move_id: str
    included: bool
    reason: str = ""
    mixup_hit: int = None
    answers: list = field(default_factory=list)
    ends_at: str = None     # the move whose answer ends the string
    same: list = field(default_factory=list)    # other strings with that answer


class Analyzer:
    def __init__(self, moves, settings=None):
        self.moves = moves
        self.settings = settings or Settings()
        self.children = {}
        for move_id, move in moves.items():
            if move["parent"] and move["levels"] and "P" not in move["conditions"]:
                self.children.setdefault(move["parent"], []).append(move_id)

    def chain(self, move_id):
        """The moves from the opener to this one."""
        out = []
        while move_id:
            if move_id not in self.moves or move_id in out:
                return []
            out.insert(0, move_id)
            move_id = self.moves[move_id]["parent"]
        return out

    def _usage(self, move_id):
        """Best usage of a follow-up or of anything it leads to."""
        ranks = [self.moves[move_id]["rank"]] if self.moves[move_id]["rank"] else []
        weight = 1 / ranks[0] if ranks else 0
        return max([weight] + [self._usage(c) for c in self.children.get(move_id, [])])

    def _arrival(self, move_id):
        """Earliest and latest landing time, counted from the previous move's start."""
        move = self.moves[move_id]
        if not move["window"] or not move["startup"]:
            return None
        return (move["window"]["earliest"] + move["startup"],
                move["window"]["latest"] + move["startup"])

    def _separate(self, a, b):
        first, second = self._arrival(a), self._arrival(b)
        if not first or not second:
            return False
        gap = max(first[0] - second[1], second[0] - first[1])
        return gap >= self.settings.fuzzy_margin

    def _reaction_time(self, move_id):
        """Frames to react to a follow-up after blocking the hit before it."""
        move = self.moves[move_id]
        previous = self.moves[move["parent"]]
        return (move["startup"] or 0) - (previous["block"] or 0)

    def _reactable(self, move_id):
        return self._reaction_time(move_id) >= self.settings.react_frames

    def _distinct(self, a, b):
        """True if the defender can answer each of two follow-ups in turn.

        Either their delay windows never meet, or one is enough slower than
        the other and can be reacted to once the fast one hasn't come.
        """
        fast, slow = sorted((a, b), key=lambda o: self.moves[o]["startup"] or 0)
        gap = (self.moves[slow]["startup"] or 0) - (self.moves[fast]["startup"] or 0)
        return self._separate(a, b) or (gap >= self.settings.fuzzy_margin
                                        and self._reactable(slow))

    def _catches_duck(self, move_id):
        """True if a follow-up lands before the defender can punish this whiff.

        Its level and usage don't matter: a launcher loses to a high as well,
        and the attacker only has to finish the string.
        """
        own = self.moves[move_id]
        for child in self.children.get(move_id, []):
            arrival = self._arrival(child)
            if not arrival or arrival[0] - (own["startup"] or 0) < self.settings.duck_frames:
                return True
        return False

    def _conflicts(self, options):
        """Pairs of one low and one mid that cannot be told apart in time.

        Throws and unblockables count with the lows: standing block loses to
        both, and crouching loses to the mid.
        """
        lows = [o for o in options if self.moves[o]["levels"][0] not in STANDING_BEATS | EITHER
                and (self.moves[o]["startup"] or 0) < self.settings.low_frames]
        mids = [o for o in options if "m" == self.moves[o]["levels"][0]]
        return [(low, mid) for low in lows for mid in mids if not self._distinct(low, mid)]

    def _guess(self, move_id, previous_id):
        """True if this hit is half of a high/mid 50/50.

        Ducking the high loses to the mid, and blocking gives up the punish.
        A high that jails can't be ducked, so it is not a guess.
        """
        options = self.children.get(previous_id, [])
        highs = [o for o in options if self.moves[o]["levels"][0] == "h"
                 and "m" not in self.moves[o]["levels"] and self._escapable(o, previous_id)]
        mids = [o for o in options if self.moves[o]["levels"][0] == "m"]
        return any(move_id in (high, mid) and not self._distinct(high, mid)
                   for high in highs for mid in mids)

    def _escapable(self, move_id, previous_id):
        move, previous = self.moves[move_id], self.moves[previous_id]
        if move["jail"] is not None:
            return False
        # A low opener usually hits, so what follows must not be a combo either.
        return not (previous["levels"] and previous["levels"][-1] == "l" and move["combo"] is not None)

    def _caveat(self, move_id, beaten_by):
        """None if a parry of this move loses to a follow-up that is really used."""
        limit = self._usage(move_id) * self.settings.rare_ratio
        if any(self._usage(o) >= limit for o in beaten_by):
            return None
        return f"loses to the rarer {', '.join(beaten_by)}" if beaten_by else ""

    def _step(self, move_id, previous_id, hit):
        """A sidestep at this hit, confirmed or guessed from the gap."""
        cfg = self.settings

        def linear(option):
            move = self.moves[option]
            return not move["homing"] and (move["free"] or 0) >= cfg.step_frames

        sure = move_id in cfg.steppable
        if not sure and not (cfg.step_frames and linear(move_id)
                             and self._escapable(move_id, previous_id)):
            return None
        # A follow-up that jails is blocked anyway, so it does not catch the step.
        tracking = [o for o in self.children.get(previous_id, [])
                    if o != move_id and o not in cfg.steppable and not linear(o)
                    and self.moves[o]["jail"] is None]
        # A slow hit is seen coming, so the step waits for it and the other
        # follow-ups don't matter.
        if any(not self._distinct(o, move_id) for o in tracking) \
                or (tracking and not self._reactable(move_id)):
            return None
        text = f"sidestep hit {hit}" if sure else f"sidestep hit {hit} (tracking not checked)"
        return Answer("step", hit, text, sure=sure)

    def _answer(self, move_id, previous_id, hit):
        """The defender's way out at this hit, if there is one."""
        cfg, move = self.settings, self.moves[move_id]
        level = move["levels"][0]
        others = [o for o in self.children.get(previous_id, []) if o != move_id]

        if not self._escapable(move_id, previous_id):
            return None
        others_mid = [o for o in others if "m" in self.moves[o]["levels"]
                      and not self._distinct(o, move_id)]
        # Blocking standing loses to the low, so the defender has to commit and
        # may play the odds. Ducks, jabs and steps are a choice over a safe
        # block, so a follow-up that beats them rules them out, however rare.
        if level == "l":
            note = self._caveat(move_id, others_mid)
            if note is not None:
                return Answer("parry", hit, f"low parry hit {hit}", note)
        if level == "h" and "m" not in move["levels"] and not others_mid \
                and not self._catches_duck(move_id):
            return Answer("duck", hit, f"duck hit {hit} and punish")
        if level in STANDING_BEATS and (move["free"] or 0) >= cfg.interrupt_frames \
                and not move["armor"] and not move["airborne"]:
            faster = [o for o in others if (self.moves[o]["free"] or 0) < cfg.interrupt_frames
                      or self.moves[o]["armor"] or self.moves[o]["airborne"]
                      or self.moves[o]["levels"][0] == "l"]
            if not faster:
                return Answer("interrupt", hit, f"jab before hit {hit} ({move['free']} frame gap)")
        return None

    def judge(self, move_id):
        def no(reason, **more):
            return Verdict(move_id, False, reason, **more)

        chain = self.chain(move_id)
        if len(chain) < 2:
            return no("not a string")
        steps = [self.moves[c] for c in chain]
        if any(not s["levels"] for s in steps):
            return no("has a step that is not an attack")
        if any(level not in KNOWN for s in steps for level in s["levels"]):
            return no("has a throw or unblockable hit")
        # Nothing warns the defender before the opener, so a fast low one is a
        # guess by itself and the rest of the string does not matter.
        if steps[0]["levels"][0] == "l" and (steps[0]["startup"] or 0) < self.settings.low_frames:
            return no("starts with an unreactable low")

        answers, mixup = [], None
        for hit in range(2, len(chain) + 1):
            current, previous = chain[hit - 1], chain[hit - 2]
            answer = self._answer(current, previous, hit)
            options = self.children.get(previous, [])
            pairs = self._conflicts(options)
            step = self._step(current, previous, hit)
            if pairs and hit == len(chain):
                mixup = hit     # the string itself is half of the guess
                break
            # The earliest answer that no follow-up beats is the one to use.
            # It ends the string, so nothing after it matters.
            for option in (answer, step):
                if option and option.sure:
                    return Verdict(move_id, True, answers=[option], ends_at=current)
            if pairs:
                mixup = hit
                break
            if self._guess(current, previous):
                return no(f"hit {hit} is a high/mid 50/50 with no counterplay before it",
                          mixup_hit=hit)
            if step:
                answers.append(step)
            rivals = [o for o in options if self.moves[o]["levels"][0] in ("h", "l")]
            if self.moves[current]["levels"][0] == "m" and self._reactable(current) \
                    and rivals and all(self._distinct(current, o) for o in rivals):
                answers.append(Answer("fuzzy", hit, f"fuzzy guard hit {hit} "
                                      f"({self._reaction_time(current)} frames to react)"))
            if not pairs and self.moves[current]["levels"][0] == "l" and len(options) > 1 and not answer:
                answers.append(Answer("fuzzy", hit, f"fuzzy guard hit {hit} (the low has its own timing)"))

        # The string can also stop right before a 50/50 among its continuations.
        endings = self.children.get(move_id, [])
        if mixup is None and self._conflicts(endings):
            mixup = len(chain) + 1

        if mixup:
            return no(f"hit {mixup} is a mid/low 50/50 with no counterplay before it", mixup_hit=mixup)

        block = steps[-1]["block"]
        # Trying to punish loses if the string commonly keeps going from here.
        goes_on = any(self._usage(e) >= (1 / steps[-1]["rank"] if steps[-1]["rank"] else 0)
                      * self.settings.rare_ratio for e in endings)
        if block is not None and block <= -self.settings.punish_frames and not goes_on:
            answers.append(Answer("punish", len(chain), f"block it all and punish ({block} on block)"))
        if not answers:
            return no("block only: no duck, parry, interrupt, step or punish")
        answers.sort(key=lambda a: not a.sure)   # guesses go last
        return Verdict(move_id, True, answers=answers)

    def single(self, move_id):
        """The defense against one move on its own, as (answer, note)."""
        move, cfg = self.moves[move_id], self.settings
        levels, block = move["levels"], move["block"]
        if not levels:
            return "", "not an attack"
        if any(level not in KNOWN for level in levels):
            return "", "a throw or unblockable"
        punish = block is not None and block <= -cfg.punish_frames
        ending = f" and punish ({block} on block)" if punish else ""
        if levels[0] == "l":
            if (move["startup"] or 0) >= cfg.low_frames:
                return f"reactable low ({move['startup']} frames), block low{ending}", ""
            return f"block low{ending}", f"too fast to react to ({move['startup']} frames)"
        return f"block{ending}", "" if punish else "nothing to punish on block"

    def reactable_lows(self):
        """Single lows with known usage that are slow enough to block on reaction."""
        found = []
        for move_id, move in self.moves.items():
            if (move["parent"] or not move["rank"] or move["conditions"]
                    or move["situation"] != "standing" or move["levels"] != ["l"]
                    or (move["startup"] or 0) < self.settings.low_frames):
                continue
            text = f"reactable low ({move['startup']} frames), block low"
            if move["block"] is not None and move["block"] <= -self.settings.punish_frames:
                text += f" and punish ({move['block']} on block)"
            found.append(Verdict(move_id, True, answers=[Answer("low", 1, text)]))
        return found

    def strings(self):
        """Verdicts for every string with known usage, most used first.

        Strings that share the answer that ends them are the same to the
        defender, whatever comes after it. Only the most used one is kept, and
        it stands for the others' usage too.
        """
        ranked = sorted((m["rank"], i) for i, m in self.moves.items() if m["rank"] and m["parent"])
        verdicts, first = [], {}
        for _, move_id in ranked:
            verdict = self.judge(move_id)
            if verdict.ends_at and not any(self.moves[c]["conditions"] for c in self.chain(move_id)):
                kept = first.setdefault(verdict.ends_at, verdict)
                if kept is not verdict:
                    kept.same.append(move_id)
                    verdict = Verdict(move_id, False, f"same answer as {kept.move_id}")
            verdicts.append(verdict)
        return verdicts
