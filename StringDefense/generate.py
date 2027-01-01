#!/usr/bin/env python3
"""Generates OpenDojo string defense drills from djab.gg usage data.

    python generate.py law
    python generate.py law king --count 16
    python generate.py law --refresh

Started without arguments, or by double-clicking StringDefense.exe, it opens a
window instead.
"""
import argparse
import json
import random
import sys
from pathlib import Path

from stringdefense import djab, notation, opendojo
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
    the smallest published one, shrinking with their place in the usage order.
    """
    published = [m["share"] for m in moves.values() if m["share"]]
    smallest, count = (min(published), len(published)) if published else (0.01, 1)
    return {i: (m["share"], False) if m["share"]
            else (smallest * min(1, count / m["rank"]), True)
            for i, m in moves.items() if m["share"] or m["rank"]}


def draw(candidates, weights, count, rng):
    """Picks up to `count` different candidates, each in proportion to its weight."""
    candidates, weights, drawn = list(candidates), list(weights), []
    while candidates and len(drawn) < count:
        index = rng.choices(range(len(candidates)), weights)[0]
        drawn.append(candidates.pop(index))
        weights.pop(index)
    return drawn


def build_recordings(data, settings, limit, rng=random):
    """Returns ([(recording, verdict)], [(move id, why it was left out)])."""
    moves = data["moves"]
    analyzer = Analyzer(moves, settings)
    usable, skipped = [], []
    for verdict in analyzer.strings():
        if not verdict.included:
            skipped.append((verdict.move_id, verdict.reason))
            continue
        chain = [moves[m] for m in analyzer.chain(verdict.move_id)]
        if any(m["conditions"] for m in chain):
            skipped.append((verdict.move_id, "needs heat, rage or a special position"))
            continue
        try:
            steps = [(",".join(i.strip(",") for i in m["inputs"]), m["window"]) for m in chain]
            events = notation.string_events(steps, chain[0]["situation"])
        except notation.NotationError as err:
            skipped.append((verdict.move_id, str(err)))
            continue
        answer = verdict.answers[0]
        # OpenDojo shows at most 32 characters of a recording's name.
        label = f"{verdict.move_id}: {answer.kind} {answer.hit}"
        name = label if len(label) <= 32 else verdict.move_id[:32]
        usable.append((opendojo.Recording(name, events), verdict))
    shares = usage_shares(moves)
    picked = draw(usable, [shares[v.move_id][0] for _, v in usable], limit, rng)
    drawn = {v.move_id for _, v in picked}
    skipped += [(v.move_id, "not drawn this time") for _, v in usable if v.move_id not in drawn]
    return picked, skipped


def describe(verdict, shares):
    parts = [a.text + (f" [{a.caveat}]" if a.caveat else "") for a in verdict.answers[:3]]
    mixup = f", before the 50/50 on hit {verdict.mixup_hit}" if verdict.mixup_hit else ""
    share, estimated = shares[verdict.move_id]
    usage = f"{'~' if estimated else ''}{share:.1%}"
    return f"{verdict.move_id} ({usage}): {' or '.join(parts)}{mixup}"


def write_drills(data, picked, out_dir):
    paths, shares = [], usage_shares(data["moves"])
    groups = [picked[i:i + opendojo.MAX_RECORDINGS]
              for i in range(0, len(picked), opendojo.MAX_RECORDINGS)]
    for number, group in enumerate(groups, 1):
        title = f"{data['name']} string defense" + (f" {number}" if len(groups) > 1 else "")
        description = "\n".join(["Drawn at random, weighted by djab.gg usage"]
                                + [describe(v, shares) for _, v in group])
        drill = opendojo.Drill(
            title, CHARACTER_IDS.get(data["slug"], data["slug"].replace("-", "_")),
            description, recordings=[r for r, _ in group])
        path = Path(out_dir) / f"{opendojo.slugify(title)}.drill.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(opendojo.encode(drill), encoding="utf-8", newline="\n")
        paths.append(path)
    return paths


def load_steppable():
    """The confirmed sidesteps. A steppable.json next to the .exe wins."""
    own = HERE / "steppable.json"
    path = own if own.exists() else BUNDLED / "steppable.json"
    return json.loads(path.read_text(encoding="utf-8"))


def to_slug(character):
    return character.strip().lower().replace("_", "-").replace(" ", "-")


def generate(character, out, count, refresh=False, log=print, cache=HERE / "cache",
             show_skipped=False, fetch=djab.fetch_page, **options):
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
    picked, skipped = build_recordings(data, settings, count)
    if not picked:
        log("  no strings passed the filter")
    shares = usage_shares(data["moves"])
    for _, verdict in picked:
        log("  " + describe(verdict, shares))
    if show_skipped:
        for move_id, reason in skipped:
            log(f"  left out {move_id}: {reason}")
    try:
        for path in write_drills(data, picked, out):
            log(f"  wrote {path}")
    except OSError as err:
        log(f"{character}: couldn't save the drill: {err}")
        return False
    return True


def main(argv=None, fetch=djab.fetch_page):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        from stringdefense import gui
        return gui.run(HERE, generate)
    defaults = Settings()
    parser = argparse.ArgumentParser(description="Generate OpenDojo string defense drills.")
    parser.add_argument("characters", nargs="+", help="names as in djab.gg links, e.g. law devil-jin")
    parser.add_argument("--refresh", action="store_true", help="download fresh data instead of using the cache")
    parser.add_argument("--count", type=int, default=8, help="strings per character, 8 per file (default 8)")
    parser.add_argument("--out", default=str(HERE / "drills"), help="output folder")
    parser.add_argument("--cache", default=str(HERE / "cache"), help="cache folder")
    parser.add_argument("--react-frames", type=int, default=defaults.react_frames,
                        help="lows at least this slow count as reactable (default %(default)s)")
    parser.add_argument("--rare-ratio", type=float, default=defaults.rare_ratio,
                        help="ignore a follow-up used less than this share of the string when "
                             "picking counterplay, 0 ignores none (default %(default)s)")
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
                        show_skipped=args.show_skipped, fetch=fetch,
                        react_frames=args.react_frames, rare_ratio=args.rare_ratio,
                        step_frames=args.step_frames)
               for c in args.characters]
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
