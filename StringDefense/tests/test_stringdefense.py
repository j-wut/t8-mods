import contextlib
import io
import json
import random
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import generate
from stringdefense import autoload, djab, install, library, notation, opendojo, recognise
from stringdefense.analysis import Analyzer, Settings
from stringdefense.page_data import PageFormatError, route_matches


def move(parent, levels, startup, window=None, rank=None, block=-5, **more):
    base = {"parent": parent, "situation": "standing", "conditions": [], "inputs": ["1"],
            "levels": levels.split(","), "startup": startup, "window": window, "jail": None,
            "combo": None, "free": 0, "block": block, "airborne": False, "armor": False,
            "homing": False,
            "name": None, "share": None, "rank": rank}
    return {**base, **more}


def win(earliest, latest):
    return {"earliest": earliest, "latest": latest}


# Law's b+2 family, with the timings and usage order djab.gg lists.
JUNKYARD = {
    "b+2": move(None, "m", 16, rank=18, block=-8),
    "b+2,1": move("b+2", "m", 26, win(19, 33), 103, -15, free=10),
    "b+2,2": move("b+2", "h", 13, win(19, 33), 51, -9, jail=2, free=None),
    "b+2,3": move("b+2", "l", 23, win(19, 33), 91, -12, free=7),
    "b+2,3,4": move("b+2,3", "m", 23, win(24, 36), 37, -7, free=4),
    "b+2,3,d+4": move("b+2,3", "l", 34, win(24, 36), 149, -37, free=15),
}


class Filter(unittest.TestCase):
    def judge(self, moves, move_id, **settings):
        return Analyzer(moves, Settings(**settings)).judge(move_id)

    def test_junkyard_is_kept_because_of_the_low_parry(self):
        for ender in ("b+2,3,4", "b+2,3,d+4"):
            verdict = self.judge(JUNKYARD, ender)
            self.assertTrue(verdict.included, verdict.reason)
            self.assertEqual([(a.kind, a.hit) for a in verdict.answers], [("parry", 2)])
            self.assertIn("b+2,1", verdict.answers[0].caveat)

    def test_strings_with_the_same_answer_are_drilled_once(self):
        verdicts = {v.move_id: v for v in Analyzer(JUNKYARD).strings()}
        self.assertTrue(verdicts["b+2,3,4"].included)
        self.assertEqual(verdicts["b+2,3,d+4"].reason, "same answer as b+2,3,4")
        self.assertEqual(verdicts["b+2,3,4"].same, ["b+2,3,d+4"])
        shares = {"b+2,3,4": (0.01, True), "b+2,3,d+4": (0.002, False)}
        self.assertEqual(generate.usage(verdicts["b+2,3,4"], shares), (0.012, True))

    def test_stopping_inside_the_mixup_is_left_out(self):
        self.assertFalse(self.judge(JUNKYARD, "b+2,1").included)
        self.assertFalse(self.judge(JUNKYARD, "b+2,3").included)

    def test_common_mid_makes_the_parry_a_guess(self):
        moves = {**JUNKYARD, "b+2,1": {**JUNKYARD["b+2,1"], "rank": 40}}
        self.assertFalse(self.judge(moves, "b+2,3,4").included)
        self.assertFalse(self.judge(JUNKYARD, "b+2,3,4", rare_ratio=0).included)

    def test_5050_without_counterplay_is_left_out(self):
        moves = {"1": move(None, "m", 10, rank=1),
                 "1,2": move("1", "m", 20, win(10, 20), 2, -15),
                 "1,3": move("1", "l", 20, win(10, 20), 3, -15)}
        for ender in ("1,2", "1,3"):
            self.assertEqual(self.judge(moves, ender).mixup_hit, 2)
            self.assertFalse(self.judge(moves, ender).included)
        # The opener's 50/50 is only there because of the other branch.
        del moves["1,3"]
        self.assertTrue(self.judge(moves, "1,2").included)

    def test_reactable_low_is_not_a_5050(self):
        moves = {"1": move(None, "m", 10, rank=1),
                 "1,2": move("1", "m", 22, win(10, 30), 2, -15),
                 "1,3": move("1", "l", 25, win(10, 30), 3, -15)}
        self.assertTrue(self.judge(moves, "1,2").included)
        self.assertFalse(self.judge(moves, "1,2", low_frames=26).included)

    def test_low_well_after_the_mid_is_not_a_5050(self):
        def judge(low):
            return self.judge({"1": move(None, "m", 10, rank=1),
                               "1,2": move("1", "m", 16, win(10, 30), 2, -15),
                               "1,3": move("1", "l", low, win(10, 30), 3, -15)}, "1,2")

        self.assertTrue(judge(20).included)
        self.assertEqual(judge(19).mixup_hit, 2)

    def test_separate_timing_is_a_fuzzy_guard(self):
        moves = {"1": move(None, "m", 10, rank=1),
                 "1,2": move("1", "m", 12, win(10, 10), 2),
                 "1,3": move("1", "l", 26, win(10, 10), 3)}
        self.assertIsNone(self.judge(moves, "1,3").mixup_hit)
        self.assertTrue(self.judge(moves, "1,3").included)

    def test_string_before_a_5050_is_left_out(self):
        moves = {"1": move(None, "h", 10, rank=1),
                 "1,1": move("1", "m", 12, win(10, 10), 2, -12),
                 "1,1,2": move("1,1", "m", 20, win(10, 20), 3),
                 "1,1,3": move("1,1", "l", 20, win(10, 20), 4)}
        self.assertEqual(self.judge(moves, "1,1").mixup_hit, 3)
        self.assertFalse(self.judge(moves, "1,1").included)

    def test_unreactable_low_opener_is_left_out(self):
        moves = {"db+4": move(None, "l", 20, rank=1),
                 "db+4,1": move("db+4", "h", 20, win(20, 20), 2, -14)}
        self.assertEqual(self.judge(moves, "db+4,1").reason, "starts with an unreactable low")
        self.assertTrue(self.judge(moves, "db+4,1", low_frames=20).included)
        moves["db+4"]["levels"] = ["sl"]    # a special low is blocked standing
        self.assertTrue(self.judge(moves, "db+4,1").included)

    def test_earliest_answer_ends_the_string(self):
        moves = {"1": move(None, "h", 10, rank=1),
                 "1,1": move("1", "h", 18, win(11, 11), 2),
                 "1,1,1": move("1,1", "m", 20, win(30, 30), 3, -15),
                 "1,1,3": move("1,1", "l", 20, win(30, 30), 4, -15)}
        # The duck on hit 2 comes before the 50/50 on hit 3.
        for ender in ("1,1,1", "1,1,3"):
            verdict = self.judge(moves, ender)
            self.assertEqual([(a.kind, a.hit) for a in verdict.answers], [("duck", 2)])
        # A mid that is used as much beats the duck, so there is no answer left.
        moves["1,2"] = move("1", "m", 18, win(11, 11), 2)
        self.assertFalse(self.judge(moves, "1,1,1").included)

    def test_duck_needs_time_to_punish(self):
        # Law's jab strings: 1,1,1 lands 20 frames after the second jab.
        moves = {"1": move(None, "h", 10, rank=1),
                 "1,1": move("1", "h", 18, win(11, 11), 32, -8),
                 "1,1,2": move("1,1", "h", 17, win(18, 18), 4, -6),
                 "1,1,1": move("1,1", "m", 20, win(18, 18), 68, -12)}

        def answers(move_id):
            return [(a.kind, a.hit) for a in self.judge(moves, move_id).answers]

        # Ducking hit 3 instead loses to 1,1,1, which looks the same. It is
        # rarer, but blocking is safe, so there is no reason to guess.
        self.assertEqual(answers("1,1,2"), [])
        self.assertEqual(answers("1,1,1"), [])
        self.assertEqual(self.judge(moves, "1,1,1").mixup_hit, 3)
        self.assertEqual(self.judge(moves, "1,1,2").mixup_hit, 3)
        self.assertEqual(answers("1,1"), [])
        # Without the mid, hit 3 can be ducked. Hit 2 still can't: the high
        # lands 17 frames later and stops the launcher.
        del moves["1,1,1"]
        self.assertEqual(answers("1,1,2"), [("duck", 3)])
        # With 30 frames there is time to see the whiff and launch.
        moves["1,1,2"]["window"] = win(31, 31)
        self.assertEqual(answers("1,1,2"), [("duck", 2)])
        moves["1,1,2"]["window"] = win(30, 30)
        self.assertEqual(answers("1,1,2"), [("duck", 3)])

    def test_slow_mid_is_told_apart_from_faster_follow_ups(self):
        # Law's f,F+2: a 31-frame mid or a 22-frame high that catches steps.
        def judge(startup, block=-6):
            return self.judge({"2": move(None, "m", 14, rank=70, block=block),
                               "2,1+2": move("2", "m", startup, win(16, 33), 52, 4, free=10),
                               "2,1": move("2", "h", 22, win(16, 33), 117, -4, free=1)}, "2,1+2")

        self.assertEqual([(a.kind, a.hit) for a in judge(31).answers], [("fuzzy", 2), ("step", 2)])
        self.assertIn("37 frames", judge(31).answers[0].text)
        # What matters is how far apart the two options are.
        self.assertTrue(judge(26).included)
        self.assertFalse(judge(25).included)
        # The frames the previous hit is minus count as time to react.
        self.assertTrue(judge(26, block=1).included)
        self.assertFalse(judge(26, block=2).included)

    def test_duck_needs_an_escapable_high(self):
        moves = {"1": move(None, "m", 10, rank=1), "1,2": move("1", "h", 12, win(10, 10), 2)}
        self.assertEqual(self.judge(moves, "1,2").answers[0].kind, "duck")
        moves["1,2"]["jail"] = 0
        self.assertFalse(self.judge(moves, "1,2").included)


    def test_sidesteps(self):
        moves = {"1": move(None, "m", 10, rank=1),
                 "1,2": move("1", "m", 18, win(10, 20), 2, free=6),
                 "1,2,3": move("1,2", "m", 18, win(10, 20), 3),
                 "1,2,4": move("1,2", "l", 18, win(10, 20), 4)}
        # Only a confirmed step can excuse the 50/50 that follows.
        self.assertFalse(self.judge(moves, "1,2,3").included)
        sure = self.judge(moves, "1,2,3", steppable=frozenset(["1,2"]))
        self.assertEqual([(a.kind, a.hit) for a in sure.answers], [("step", 2)])
        del moves["1,2,4"]
        answer = self.judge(moves, "1,2").answers[0]
        self.assertEqual((answer.kind, answer.hit, answer.sure), ("step", 2, False))
        self.assertFalse(self.judge(moves, "1,2", step_frames=0).included)
        moves["1,1"] = move("1", "h", 12, win(10, 20), 2, jail=0, free=None)
        self.assertTrue(self.judge(moves, "1,2").included)
        moves["1,1"].update(jail=None, free=5)
        self.assertFalse(self.judge(moves, "1,2").included)
        del moves["1,1"]
        for change in ({"homing": True}, {"free": 5}, {"jail": 0}):
            changed = {**moves, "1,2": {**moves["1,2"], **change}}
            self.assertFalse(self.judge(changed, "1,2").included)


class Notation(unittest.TestCase):
    def test_presses_follow_the_cancel_windows(self):
        events = notation.string_events([("b+2", None), ("3", win(19, 33)), ("4", win(24, 36))])
        at, starts = 0, []
        for _, buttons, frames in events:
            if buttons != ".":
                starts.append(at)
            at += frames
        self.assertEqual([s - starts[0] for s in starts], [0, 16, 40])

    def test_motion_and_setup(self):
        events = notation.string_events([("f,F+2", None)], "ws")
        self.assertEqual(events[1:5], [("d", ".", 6), ("f", ".", 2),
                                       ("n", ".", 2), ("f", "2", 2)])

    def test_unknown_input_is_refused(self):
        for text in ("1+2+3+4*", "H.2", "P", "bf+1"):
            with self.assertRaises(notation.NotationError):
                notation.parse_inputs(text)
        with self.assertRaises(notation.NotationError):
            notation.string_events([("1", None)], "BT")


class Page(unittest.TestCase):
    HTML = ('<script>$_TSR.router=($R=>$R[0]={matches:$R[1]=[$R[2]={i:"a",l:$R[3]={x:!0,y:void 0,'
            'z:[-1.5,.5,"q\\x41"],w:$R[1]}}]})($R["tsr"])</script>')

    def test_reads_the_embedded_literal(self):
        data = route_matches(self.HTML)["a"]
        self.assertEqual((data["x"], data["y"], data["z"]), (True, None, [-1.5, 0.5, "qA"]))

    def test_changed_page_is_reported(self):
        for html in ("<html></html>", self.HTML):
            with self.assertRaises(PageFormatError):
                djab.extract(html)
        with self.assertRaises(PageFormatError):
            route_matches(self.HTML.replace("!0", "alert(1)"))


class Draw(unittest.TestCase):
    def test_follows_the_weights_without_repeats(self):
        rng = random.Random(1)
        first = [generate.draw("abc", [6, 3, 1], 1, rng)[0] for _ in range(5000)]
        for name, share in (("a", 0.6), ("b", 0.3), ("c", 0.1)):
            self.assertAlmostEqual(first.count(name) / 5000, share, delta=0.03)
        self.assertEqual(sorted(generate.draw("abc", [6, 3, 1], 8, rng)), ["a", "b", "c"])

    def test_every_drill_gets_a_reactable_low(self):
        moves = {"1": move(None, "h", 10, rank=1)}
        for n in range(20):
            moves[f"1,{n}"] = move("1", "m", 20, win(10, 10), 2 + n, -15)
        lows = {"db+4": move(None, "l", 25, rank=30, block=-37), "uf+3+4": move(None, "l", 29, rank=31),
                "d+3": move(None, "l", 24, rank=3), "BT.d+4": move(None, "l", 29, rank=4, situation="BT")}

        def kinds(moves, count):
            drills, _ = generate.build_drills({"moves": moves}, Settings(), count, random.Random(3))
            return [[v.move_id for _, v in d if v.answers[0].kind == "low"] for d in drills], \
                [len(d) for d in drills]

        with mock.patch.object(notation, "string_events", lambda *_: []):
            self.assertEqual(kinds(moves, 16), ([[], []], [8, 8]))
            found, sizes = kinds({**moves, **lows}, 16)
            self.assertEqual((sorted(sum(found, [])), sizes), (["db+4", "uf+3+4"], [8, 8]))
            self.assertEqual(kinds({**moves, **lows}, 8)[1], [8])
            del lows["uf+3+4"]
            self.assertEqual(kinds({**moves, **lows}, 24)[0], [["db+4"]] * 3)

    def test_unpublished_usage_is_estimated_from_the_order(self):
        moves = {"1": move(None, "h", 10, rank=1, share=0.05), "2": move(None, "h", 10, rank=2, share=0.02),
                 "3": move(None, "h", 10, rank=3), "4": move(None, "h", 10, rank=40),
                 "5": move(None, "h", 10)}
        shares = generate.usage_shares(moves)
        self.assertEqual(shares["1"], (0.05, False))
        self.assertAlmostEqual(shares["3"][0], 0.02 * 4 / 9)
        self.assertAlmostEqual(shares["4"][0], 0.00005)
        self.assertNotIn("5", shares)


class CommandLine(unittest.TestCase):
    def test_one_download_per_character_until_refresh(self):
        calls = []
        moves = {k: dict(v, inputs=[k.rsplit(",", 1)[-1]]) for k, v in JUNKYARD.items()}
        original, djab.extract = djab.extract, lambda html: {
            "version": djab.CACHE_VERSION, "slug": "jack-8", "name": "Jack-8", "ranks": "god",
            "fetched": "2027-01-01", "moves": moves}
        self.addCleanup(setattr, djab, "extract", original)
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            args = ["jack-8", "--cache", tmp + "/cache", "--out", tmp + "/out"]
            fetch = lambda slug: calls.append(slug)
            self.assertEqual(generate.main(args, fetch), 0)
            self.assertEqual(generate.main(args, fetch), 0)
            self.assertEqual(calls, ["jack-8"])
            self.assertEqual(generate.main(args + ["--refresh"], fetch), 0)
            self.assertEqual(calls, ["jack-8", "jack-8"])
            text = Path(tmp, "out", "jack_8_string_defense.drill.txt").read_text()
            loaded = Path(tmp, "out", "_autosave_jack8.drill.txt")
            self.assertFalse(loaded.exists())
            self.assertEqual(generate.main(args + ["--load"], fetch), 0)
            self.assertIn("character:    jack8\n", loaded.read_text())
        self.assertTrue(text.startswith("# OpenDojo drill\n"))
        self.assertIn("character:    jack8\n", text)
        self.assertIn("recordings:   1\n", text)


class Solve(unittest.TestCase):
    MOVES = {k: dict(v, inputs=[k.rsplit(",", 1)[-1]]) for k, v in JUNKYARD.items()}

    def recognised(self, events):
        found = recognise.Recogniser(self.MOVES).moves_in(events)
        return [f.move_id or f.press for f in found]

    def test_reads_strings_from_hand_made_inputs(self):
        # Down is held from hit 3 on, and the recording starts with a walk.
        string = [("f", ".", 20), ("n", ".", 9), ("b", "2", 4), ("b", ".", 9), ("n", "3", 3),
                  ("n", ".", 18), ("n", "4", 5), ("n", ".", 50)]
        self.assertEqual(self.recognised(string), ["b+2,3,4"])
        self.assertEqual(self.recognised(string + string[2:5] + [("n", ".", 60)]), ["b+2,3,4", "b+2,3"])
        # Too late for the string, so the 3 is a move of its own.
        self.assertEqual(self.recognised([("b", "2", 4), ("n", ".", 80), ("n", "3", 3)]), ["b+2", "3"])
        self.assertEqual(self.recognised([("n", ".", 30)]), [])

    def test_solves_a_drill_made_in_the_game(self):
        recordings = [
            opendojo.Recording("slot 1", [("b", "2", 3), ("n", ".", 12), ("n", "3", 3), ("n", ".", 15),
                                          ("n", "4", 3), ("n", ".", 40)]),
            opendojo.Recording("slot 2", [("b", "2", 3), ("n", ".", 60), ("d", "1+2", 3)]),
            opendojo.Recording("slot 3", [("n", ".", 60)])]
        drill = opendojo.Drill("mine", "jack8", recordings=recordings)
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(generate.solve(drill, tmp))
            Path(tmp, "jack-8.json").write_text(json.dumps(
                {"version": djab.CACHE_VERSION, "slug": "jack-8", "name": "Jack-8", "moves": self.MOVES}))
            solved = generate.solve(drill, tmp)
        self.assertEqual([(s.number, s.string, s.answer) for s in solved], [
            (1, "b+2,3,4", "low parry hit 2"), (2, "b+2", "block"), (2, "d+1+2", ""), (3, "slot 3", "")])
        self.assertIn("no attacks", solved[3].note)

    def test_tells_crouching_and_rising_moves_from_standing_ones(self):
        moves = {name: move(None, "m", 12, situation=where, inputs=[text]) for name, where, text in (
            ("FC.1", "FC", "1"), ("FC.df+3", "FC", "df+3"), ("df+3", "standing", "df+3"), ("ws.1", "ws", "1"), ("1", "standing", "1"), ("d+1", "standing", "d+1"))}

        def first(*events):
            return recognise.Recogniser(moves).moves_in(events)[0].move_id

        self.assertEqual(first(("d", ".", 6), ("d", "1", 3)), "FC.1")
        self.assertEqual(first(("d", ".", 5), ("d", "1", 3)), "d+1")
        # A character's own crouching moves need the full crouch.
        self.assertEqual(first(("d", ".", 11), ("df", "3", 3)), "FC.df+3")
        self.assertEqual(first(("d", ".", 9), ("df", "3", 3)), "df+3")
        self.assertEqual(first(("d", ".", 11), ("n", ".", 6), ("n", "1", 3)), "ws.1")
        self.assertEqual(first(("d", ".", 11), ("n", ".", 7), ("n", "1", 3)), "1")
        self.assertEqual(first(("d", ".", 6), ("n", ".", 1), ("n", "1", 3)), "ws.1")
        self.assertEqual(first(("d", ".", 5), ("n", ".", 1), ("n", "1", 3)), "1")

    def test_crouching_moves_are_pressed_while_holding_down(self):
        events = notation.string_events([("1", None)], "FC")
        self.assertEqual(events[1:3], [("d", ".", 6), ("d", "1", 2)])
        events = notation.string_events([("df+3", None)], "FC")
        self.assertEqual(events[1:3], [("d", ".", 11), ("df", "3", 2)])
        events = notation.string_events([("d+1+2", None)], "FC")
        self.assertEqual(events[1:3], [("db", ".", 11), ("d", "1+2", 2)])
        events = notation.string_events([("1", None)], "ws")
        self.assertEqual(events[1:3], [("d", ".", 6), ("n", "1", 2)])
        moves = {name: move(None, "m", 12, situation=where, inputs=[text]) for name, where, text in (
            ("ws.1", "ws", "1"), ("ws.2", "ws", "2"), ("ws.4", "ws", "4"), ("ws.3+4", "ws", "3+4"),
            ("b+1", "standing", "b+1"), ("f+1", "standing", "f+1"),
            ("f+2", "standing", "f+2"), ("CD.1", "standing", "f,n,d,df+1"))}

        def inputs(who, button):
            dash = notation.CROUCH_DASH.get(who)
            events = notation.string_events([(button, None)], "ws", dash)
            found = recognise.Recogniser(moves, who).moves_in(events)
            self.assertEqual([f.move_id for f in found], [f"ws.{button}"])
            press = max(i for i, e in enumerate(events) if e[1] != ".")
            return [e[0] for e in events[1:press + 1]], sum(e[2] for e in events[1:press])

        # A crouch dash is used where it is known to be quicker than holding down.
        for who in ("kazuya", "armor-king", "heihachi", "paul", "bob", "jin", "devil-jin"):
            self.assertEqual(inputs(who, "2"), (["d", "n"], 6))
        # Letting go in the dash works for buttons without a move of the dash.
        for who in ("hwoarang", "king"):
            self.assertEqual(inputs(who, "2"), (["f", "n", "d", "df", "n"], 4))
        for who in ("armor-king", "heihachi", "kazuya", "bob", "jin"):
            self.assertEqual(inputs(who, "3+4"), (["f", "n", "d", "df", "n"], 4))
        for who in ("feng", "leo", "lili", "paul"):
            self.assertEqual(inputs(who, "4"), (["d", "df", "f", "n"], 3))
        self.assertEqual(inputs("nina", "1"), (["d", "df", "f", "n"], 3))
        self.assertEqual(inputs("bryan", "1"), (["d", "df", "f", "n"], 3))
        self.assertEqual(inputs("raven", "4"), (["d", "n"], 6))
        self.assertEqual(inputs("bryan", "2"), (["d", "df", "f", "b"], 3))
        self.assertEqual(inputs("reina", "4"), (["df", "n", "n"], 3))
        self.assertEqual(inputs("reina", "1"), (["d", "n"], 6))
        self.assertEqual(inputs("reina", "2"), (["d", "n"], 6))
        reina = notation.string_events([("4", None)], "ws", notation.CROUCH_DASH["reina"])
        self.assertEqual(reina[1:4], [("df", "3", 2), ("n", ".", 1), ("n", "4", 2)])
        # A button with the f would be the dash's own move.
        for dash in notation.CROUCH_DASH.values():
            self.assertFalse(any(motion.endswith("f") for motion in dash.values()))

        def read_as(who, events):
            return recognise.Recogniser(moves, who).moves_in(events)[0].move_id

        # Back blocks early in a wavedash, and leads to crouching later.
        def cancel(hold):
            return [("f", ".", 1), ("n", ".", 1), ("d", ".", 1), ("df", ".", hold), ("b", ".", 1), ("b", "2", 2)]

        self.assertEqual(read_as("kazuya", cancel(7)), "ws.2")
        self.assertNotEqual(read_as("kazuya", cancel(2)), "ws.2")
        self.assertEqual(read_as("reina", [(d, ".", 1) for d in ("f", "n", "d", "df")] + [("n", "4", 2)]), "ws.4")
        # Her 1 and 2 are moves of the dash.
        self.assertEqual(read_as("reina", [("df", "3", 2), ("n", ".", 1), ("n", "2", 2)]), "")
        self.assertEqual(read_as("reina", [(d, ".", 1) for d in ("f", "n", "d", "df")] + [("n", "1", 2)]), "")
        # Somebody else's df+3 is a move, and so is one with nothing after it.
        self.assertEqual(read_as("kazuya", reina), "")
        self.assertEqual(len(recognise.Recogniser(moves, "reina").moves_in([("df", "3", 2)])), 1)
        self.assertEqual(read_as("feng", [("d", ".", 2), ("df", ".", 2), ("n", "1", 2)]), "ws.1")
        # With the f held, the dash's own move comes first if it has one.
        self.assertEqual(read_as("leo", [("d", ".", 2), ("df", ".", 2), ("f", "4", 3)]), "ws.4")
        # Paul's qcf+2 is a move of the dash, not ws2 or f+2.
        read = recognise.Recogniser(moves, "paul")
        self.assertEqual(read.moves_in([("d", ".", 2), ("df", ".", 2), ("f", "2", 3)])[0].move_id, "")
        read = recognise.Recogniser(moves, "kazuya")
        self.assertEqual(read.moves_in([("n", ".", 9), ("b", "1", 3)])[0].move_id, "b+1")
        ewgf = notation.string_events([("f,n,d,df+1", None)])
        self.assertEqual(read.moves_in(ewgf)[0].move_id, "CD.1")


class Autoload(unittest.TestCase):
    def test_backs_up_the_old_drill_and_replaces_it(self):
        now = datetime(2027, 1, 2, 3, 4, 5)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp, "opendojo")
            current = folder / "_autosave_law.drill.txt"
            self.assertEqual(autoload.install(folder, "law", b"first", now), (None, True))
            self.assertEqual(current.read_text(), "first")
            self.assertTrue((folder / "_autosave_enabled").exists())
            old = "# OpenDojo drill\r\nname:         [autosave] law\r\n\r\n--- recording 1\r\nname:         mine\r\n"
            current.write_bytes(old.encode())
            backup, was_off = autoload.install(folder, "law", b"second", now)
            self.assertFalse(was_off)
            self.assertEqual(current.read_text(), "second")
            self.assertEqual(backup.name, "backup_law_20270102_030405.drill.txt")
            self.assertEqual(backup.read_bytes().decode(),
                             old.replace("[autosave] law", "Backup law 2027-01-02 03:04:05"))
            # A second one in the same second doesn't replace the first.
            again, _ = autoload.install(folder, "law", b"third", now)
            self.assertEqual(again.read_text(), "second")
            self.assertNotEqual(again, backup)
            self.assertEqual(len(list(folder.iterdir())), 4)

    def test_swapping_lists_and_backs_up_only_what_is_not_saved(self):
        def write(folder, name, recording, character="law", description=""):
            path = Path(folder, name + ".drill.txt")
            path.write_text(opendojo.encode(opendojo.Drill(name, character, description, recordings=[
                opendojo.Recording(recording, [("n", ".", 300), ("d", "1+2", 3)])])))
            return path

        with tempfile.TemporaryDirectory() as tmp:
            one = write(tmp, "one", "b+2,3,4: parry 2", description="intro\nb+2,3,4 (~0.6%): low parry "
                        "hit 2 [loses to the rarer b+2,1] or sidestep hit 2")
            two = write(tmp, "two", "mine")
            Path(tmp, "broken.drill.txt").write_text("nothing here")
            autoload.activate(one, lambda _: None)

            def active():
                return {s.drill.name: s.active for s in library.saved_drills(tmp)}

            self.assertEqual(active(), {"one": True, "two": False})
            autoload.activate(two, lambda _: None)
            self.assertEqual(active(), {"one": False, "two": True})
            self.assertFalse(list(Path(tmp).glob("backup_*")))
            # A drill recorded in the game is listed, and backed up by a swap.
            write(tmp, "_autosave_law", "b+2,3,4: parry 2", description="Auto-saved")
            text = Path(tmp, "_autosave_law.drill.txt").read_text().replace("255", "200")
            Path(tmp, "_autosave_law.drill.txt").write_text(text)
            listed = [s for s in library.saved_drills(tmp) if s.active]
            self.assertEqual([s.is_active_file for s in listed], [True])
            self.assertEqual(library.solutions(listed[0].drill)[0].answer, "low parry hit 2")
            autoload.activate(one, lambda _: None)
            self.assertEqual(len(list(Path(tmp).glob("backup_*"))), 1)

            full = library.solutions(library.read(one))[0]
            self.assertEqual((full.string, full.usage, full.answer, full.others, full.note),
                             ("b+2,3,4", "~0.6%", "low parry hit 2", ["sidestep hit 2"],
                              "loses to the rarer b+2,1"))
            self.assertIn("no solution", library.solutions(library.read(two))[0].note)
            odd = write(tmp, "odd", "mine", character="../law")
            with self.assertRaises(ValueError):
                autoload.activate(odd, lambda _: None)

    def test_keeps_the_old_drill_if_the_backup_fails(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(autoload, "back_up", side_effect=OSError("disk full")):
            current = Path(tmp, "_autosave_law.drill.txt")
            current.write_text("mine")
            with self.assertRaises(OSError):
                autoload.install(tmp, "law", b"new")
            self.assertEqual(current.read_text(), "mine")


class Install(unittest.TestCase):
    def test_finds_the_game_from_nearby_folders(self):
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp, "Library", "steamapps", "common", "TEKKEN 8")
            win64 = game / "Polaris" / "Binaries" / "Win64"
            win64.mkdir(parents=True)
            for chosen in (game, win64, game.parent, Path(tmp, "Library")):
                self.assertEqual(install.game_folder(chosen), game)
            self.assertIsNone(install.game_folder(tmp))
            self.assertIsNone(install.game_folder(""))
            self.assertEqual(install.drills_folder(game), win64 / "opendojo")
            self.assertFalse(install.has_opendojo(game))
            (win64 / "dinput8.dll").touch()
            self.assertTrue(install.has_opendojo(game))

    def test_reads_steam_libraries(self):
        text = '"libraryfolders" { "0" { "path"  "C:\\\\Steam" } "1" { "path" "D:\\\\Games" } }'
        self.assertEqual(install.library_paths(text), ["C:\\Steam", "D:\\Games"])


def tk_root():
    """A Tk root, or a skipped test where there is no screen."""
    try:
        import tkinter
        return tkinter.Tk()
    except Exception as err:
        raise unittest.SkipTest(f"no display: {err}")


class WindowTest(unittest.TestCase):
    def test_generates_into_opendojo_and_remembers_the_folder(self):
        root = tk_root()
        self.addCleanup(root.destroy)
        from stringdefense import gui
        jobs = []

        def fake(character, out, count, refresh, log):
            jobs.append((character, out, count, refresh))
            for name in ("old", "new"):
                Path(out).mkdir(exist_ok=True)
                path = Path(out, name + ".drill.txt")
                path.write_text(opendojo.encode(opendojo.Drill(name, "devil_jin", recordings=[
                    opendojo.Recording(name + ": duck 2", [("n", "1", 3)])])))
                autoload.activate(path, lambda _: None)
            log("done")

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(install, "find_game", lambda: None):
            window = gui.Window(root, tmp, fake)
            self.assertEqual(str(window.button["state"]), "disabled")
            game = Path(tmp, "TEKKEN 8")
            (game / install.WIN64).mkdir(parents=True)
            window.game.set(str(game))
            self.assertEqual(str(window.button["state"]), "normal")
            window.character.set("Devil Jin")
            window.count.set("0")
            window.start()
            self.assertIn("1 or more", window.output.get("1.0", "end"))
            window.count.set("16")
            window.refresh.set(True)
            window.start()
            deadline = time.monotonic() + 10
            while str(window.button["state"]) == "disabled" and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            # The new active drill is shown, and another one can take its place.
            self.assertEqual(window.selected().drill.name, "new")
            self.assertEqual(str(window.use["state"]), "disabled")
            row = window.solutions.get_children()[0]
            self.assertEqual(window.solutions.item(row, "values")[3], "duck hit 2 and punish")
            other = next(r for r, s in window.saved.items() if s.drill.name == "old")
            window.drills.selection_set(other)
            root.update()
            self.assertEqual(str(window.use["state"]), "normal")
            self.assertEqual(window.output.get("1.0", "end").strip(), "done")
            window.use.invoke()
            self.assertTrue(window.selected().active)
            self.assertEqual(window.selected().drill.name, "old")
            self.assertEqual(jobs, [("Devil Jin", install.drills_folder(game), 16, True)])
            self.assertFalse(window.refresh.get())
            again = gui.Window(root, tmp, fake)
            self.assertEqual((again.game.get(), again.character.get(), again.count.get()),
                             (str(game), "Devil Jin", "16"))


class FetchTest(unittest.TestCase):
    def test_downloads_once_and_solves_when_asked(self):
        root = tk_root()
        self.addCleanup(root.destroy)
        from stringdefense import gui
        calls, known = [], []

        def solve(drill):
            return [library.Solution("1,2", answer="solved")] if known else None

        def get_data(character, log):
            calls.append(character)
            known.append(character)

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(install, "find_game", lambda: Path(tmp)):
            folder = install.drills_folder(tmp)
            folder.mkdir(parents=True)
            (folder / "mine.drill.txt").write_text(opendojo.encode(opendojo.Drill(
                "mine", "bryan", recordings=[opendojo.Recording("x", [("n", "1", 3)])])))
            window = gui.Window(root, tmp, None, solve, get_data)
            self.assertEqual(calls, [])     # nothing is downloaded unasked
            self.assertTrue(window.fetch.winfo_manager())
            window.fetch.invoke()
            deadline = time.monotonic() + 10
            while window.busy and time.monotonic() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertEqual(calls, ["bryan"])
            self.assertFalse(window.fetch.winfo_manager())
            row = window.solutions.get_children()[0]
            self.assertEqual(window.solutions.item(row, "values")[3], "solved")


class Writer(unittest.TestCase):
    def test_limits(self):
        rec = opendojo.Recording("a", [("n", ".", 600)])
        text = opendojo.encode(opendojo.Drill("x\ny", "law", "one\ntwo", recordings=[rec]))
        self.assertIn("name:         x y\n", text)
        self.assertIn("events:       3\ntotal_frames: 600\n", text)
        with self.assertRaises(ValueError):
            opendojo.encode(opendojo.Drill("x", "law", recordings=[rec] * 9))


if __name__ == "__main__":
    unittest.main()
