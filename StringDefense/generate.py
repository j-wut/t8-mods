#!/usr/bin/env python3
"""Generates OpenDojo string defense drills from djab.gg usage data.

    python generate.py law
    python generate.py law king --count 16
    python generate.py law --refresh

Started without arguments, or by double-clicking StringDefense.exe, it opens a
window instead.
"""
import argparse
import functools
import json
import random
import sys
from pathlib import Path

from stringdefense import autoload, djab, library, notation, opendojo
from stringdefense.analysis import Analyzer, Settings
from stringdefense.page_data import PageFormatError

BUNDLED = Path(__file__).resolve().parent
# The .exe unpacks itself to a temporary folder, so its files go next to it.
HERE = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else BUNDLED
# OpenDojo ids that are not just the site's id with underscores.
CHARACTER_IDS = {"jack-8": "jack8"}


def usage_shares(moves):
    """{move id: (share of all moves used, whether it is an estimate)}.

    The site gives percentages only for its most used moves. The others get
    the smallest published one, shrinking with the square of their place in
    the usage order. Anything slower would add up to more than 100%.
    """
    published = [m["share"] for m in moves.values() if m["share"]]
    smallest, count = (min(published), len(published)) if published else (0.01, 1)
    return {i: (m["share"], False) if m["share"]
            else (smallest * min(1, count / m["rank"]) ** 2, True)
            for i, m in moves.items() if m["share"] or m["rank"]}


def usage(verdict, shares):
    """(share, whether it is an estimate) of a string and those it stands for."""
    parts = [shares[i] for i in [verdict.move_id, *verdict.same]]
    return sum(p[0] for p in parts), any(p[1] for p in parts)


def draw(candidates, weights, count, rng):
    """Picks up to `count` different candidates, each in proportion to its weight."""
    candidates, weights, drawn = list(candidates), list(weights), []
    while candidates and len(drawn) < count:
        index = rng.choices(range(len(candidates)), weights)[0]
        drawn.append(candidates.pop(index))
        weights.pop(index)
    return drawn


def record(moves, analyzer, verdict, crouch_dash=None):
    """The inputs for a verdict's move. Raises NotationError if they can't be made."""
    chain = [moves[m] for m in analyzer.chain(verdict.move_id)]
    if any(m["conditions"] for m in chain):
        raise notation.NotationError("needs heat, rage or a special position")
    steps = [(",".join(i.strip(",") for i in m["inputs"]), m["window"]) for m in chain]
    events = notation.string_events(steps, chain[0]["situation"], crouch_dash)
    answer = verdict.answers[0]
    # OpenDojo shows at most 32 characters of a recording's name.
    label = f"{verdict.move_id}: {answer.kind} {answer.hit}"
    return opendojo.Recording(label if len(label) <= 32 else verdict.move_id[:32], events)


def build_drills(data, settings, count, rng=random):
    """Draws the recordings for each drill file.

    Returns ([[(recording, verdict)] per drill], [(move id, why it was left out)]).
    Every drill gets one reactable low if the character has any.
    """
    moves = data["moves"]
    analyzer = Analyzer(moves, settings)
    crouch_dash = notation.CROUCH_DASH.get(data.get("slug"))
    strings, lows, skipped = [], [], []
    for found, verdicts in ((strings, analyzer.strings()), (lows, analyzer.reactable_lows())):
        for verdict in verdicts:
            if not verdict.included:
                skipped.append((verdict.move_id, verdict.reason))
                continue
            try:
                found.append((record(moves, analyzer, verdict, crouch_dash), verdict))
            except notation.NotationError as err:
                skipped.append((verdict.move_id, str(err)))

    shares = usage_shares(moves)

    def pick(found, amount):
        return draw(found, [usage(v, shares)[0] for _, v in found], amount, rng)

    size = opendojo.MAX_RECORDINGS
    wanted_lows = -(-count // size) if lows else 0    # one per drill
    picked = pick(strings, count - wanted_lows)
    per_drill = size - 1 if lows else size
    drills = [picked[i:i + per_drill] for i in range(0, len(picked), per_drill)]
    if lows:
        drills = drills or [[]]
        # A character with fewer reactable lows than drills repeats them.
        chosen = []
        while len(chosen) < len(drills):
            chosen += pick(lows, len(drills) - len(chosen))
        for drill, low in zip(drills, chosen):
            drill.insert(rng.randrange(len(drill) + 1), low)
    drawn = {v.move_id for drill in drills for _, v in drill}
    skipped += [(v.move_id, "not drawn this time") for _, v in strings + lows if v.move_id not in drawn]
    return drills, skipped


def describe(verdict, shares):
    parts = [a.text + (f" [{a.caveat}]" if a.caveat else "") for a in verdict.answers[:3]]
    share, estimated = usage(verdict, shares)
    return f"{verdict.move_id} ({'~' if estimated else ''}{share * 100:.2g}%): {' or '.join(parts)}"


def site_slug(character):
    """djab.gg's id for an OpenDojo character id."""
    return {v: k for k, v in CHARACTER_IDS.items()}.get(character, character.replace("_", "-"))


def solve(drill, cache=HERE / "cache"):
    """The answers to a saved drill, or None without the character's data."""
    slug = site_slug(drill.character)
    data = djab.cached(slug, cache)
    if not data:
        return None
    shares = usage_shares(data["moves"])

    def usage_of(move_id):
        share, estimated = shares.get(move_id, (None, False))
        return "" if share is None else f"{'~' if estimated else ''}{share * 100:.2g}%"

    settings = Settings(steppable=frozenset(load_steppable().get(slug, [])))
    return library.solve(drill, Analyzer(data["moves"], settings), usage_of,
                         notation.CROUCH_DASH.get(slug))


def get_data(character, log, cache=HERE / "cache", fetch=djab.fetch_page):
    """Downloads the data for a saved drill's character unless it is there."""
    try:
        data, _ = djab.load(site_slug(character), cache, False, fetch)
        log(f"Got the data for {data['name']}")
    except (PageFormatError, OSError) as err:
        log(f"Couldn't get data for {character}: {err}")


def write_drills(data, groups, out_dir):
    """Saves each drill under the next free number, so older ones are kept."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths, shares, number = [], usage_shares(data["moves"]), 0
    for group in groups:
        description = "\n".join(["Drawn at random, weighted by djab.gg usage"]
                                + [describe(v, shares) for _, v in group])
        while True:
            number += 1
            title = f"{data['name']} string defense" + (f" {number}" if number > 1 else "")
            drill = opendojo.Drill(title, opendojo_id(data["slug"]), description,
                                   recordings=[r for r, _ in group])
            path = out_dir / f"{opendojo.slugify(title)}.drill.txt"
            try:
                with open(path, "x", encoding="utf-8", newline="\n") as file:
                    file.write(opendojo.encode(drill))
                break
            except FileExistsError:
                continue
        paths.append(path)
    return paths


def opendojo_id(slug):
    return CHARACTER_IDS.get(slug, slug.replace("-", "_"))


def load_steppable():
    """The confirmed sidesteps. A steppable.json next to the .exe wins."""
    own = HERE / "steppable.json"
    path = own if own.exists() else BUNDLED / "steppable.json"
    return json.loads(path.read_text(encoding="utf-8"))


def to_slug(character):
    return character.strip().lower().replace("_", "-").replace(" ", "-")


def generate(character, out, count, refresh=False, log=print, cache=HERE / "cache",
             show_skipped=False, fetch=djab.fetch_page, load=False, list_strings=True,
             **options):
    """Writes one character's drills. Returns False if that wasn't possible."""
    slug = to_slug(character)
    try:
        data, cached = djab.load(slug, cache, refresh, fetch)
    except (PageFormatError, OSError) as err:    # OSError covers network errors
        log(f"{character}: couldn't get data: {err}")
        return False
    log(f"{data['name']}: using " + (f"saved data from {data['fetched']}" if cached
                                     else "freshly downloaded data"))
    settings = Settings(steppable=frozenset(load_steppable().get(slug, [])), **options)
    drills, skipped = build_drills(data, settings, count)
    if not drills:
        log("  no strings passed the filter")
    shares = usage_shares(data["moves"])
    verdicts = [v for drill in drills for _, v in drill]
    if list_strings:
        for verdict in verdicts:
            log("  " + describe(verdict, shares))
    if drills and not any(a.kind == "low" for v in verdicts for a in v.answers):
        log("  no reactable low added: this character has none the tool can use")
    if show_skipped:
        for move_id, reason in skipped:
            log(f"  left out {move_id}: {reason}")
    try:
        paths = write_drills(data, drills, out)
        for path in paths:
            log(f"  wrote {path}")
        if load and paths:
            autoload.activate(paths[0], lambda line: log("  " + line))
    except (OSError, ValueError) as err:
        log(f"{character}: couldn't save the drill: {err}")
        return False
    return True


def main(argv=None, fetch=djab.fetch_page):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        from stringdefense import gui
        return gui.run(HERE, functools.partial(generate, load=True, list_strings=False),
                       solve, get_data)
    defaults = Settings()
    parser = argparse.ArgumentParser(description="Generate OpenDojo string defense drills.")
    parser.add_argument("characters", nargs="+", help="names as in djab.gg links, e.g. law devil-jin")
    parser.add_argument("--refresh", action="store_true", help="download fresh data instead of using the cache")
    parser.add_argument("--count", type=int, default=8, help="moves per character, 8 per file (default 8)")
    parser.add_argument("--out", default=str(HERE / "drills"), help="output folder")
    parser.add_argument("--load", action="store_true",
                        help="make the first drill the one OpenDojo loads by itself, and back up the "
                             "old one; --out must be the game's opendojo folder")
    parser.add_argument("--cache", default=str(HERE / "cache"), help="cache folder")
    parser.add_argument("--low-frames", type=int, default=defaults.low_frames,
                        help="lows at least this slow count as reactable (default %(default)s)")
    parser.add_argument("--rare-ratio", type=float, default=defaults.rare_ratio,
                        help="when low parrying, ignore a mid follow-up used less than this "
                             "share of the string, 0 ignores none (default %(default)s)")
    parser.add_argument("--step-frames", type=int, default=defaults.step_frames,
                        help="free frames needed to sidestep a hit, 0 for only the steps in "
                             "steppable.json (default %(default)s)")
    parser.add_argument("--show-skipped", action="store_true", help="list left-out strings and why")
    args = parser.parse_args(argv)
    if args.count < 1:
        parser.error("--count must be at least 1")
    for character in args.characters:
        if not to_slug(character).replace("-", "").isalnum():
            parser.error(f"not a character name: {character}")
    results = [generate(c, args.out, args.count, args.refresh, cache=args.cache,
                        show_skipped=args.show_skipped, fetch=fetch, load=args.load,
                        low_frames=args.low_frames, rare_ratio=args.rare_ratio,
                        step_frames=args.step_frames)
               for c in args.characters]
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
