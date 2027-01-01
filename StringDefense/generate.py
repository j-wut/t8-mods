#!/usr/bin/env python3
"""Generates OpenDojo string defense drills from djab.gg usage data.

    python generate.py law
    python generate.py law king --count 16
    python generate.py law --refresh

Started without arguments, or by double-clicking StringDefense.exe, it asks
what to generate instead.
"""
import argparse
import json
import sys
import urllib.error
from pathlib import Path

from stringdefense import djab, notation, opendojo
from stringdefense.analysis import Analyzer, Settings
from stringdefense.page_data import PageFormatError

BUNDLED = Path(__file__).resolve().parent
# The .exe unpacks itself to a temporary folder, so its files go next to it.
HERE = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else BUNDLED
# OpenDojo ids that are not just the site's id with underscores.
CHARACTER_IDS = {"jack-8": "jack8"}


def build_recordings(data, settings, limit):
    """Returns ([(recording, verdict)], [(move id, why it was left out)])."""
    moves = data["moves"]
    analyzer = Analyzer(moves, settings)
    picked, skipped = [], []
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
        if len(picked) == limit:
            skipped.append((verdict.move_id, "less used than the strings picked"))
            continue
        answer = verdict.answers[0]
        # OpenDojo shows at most 32 characters of a recording's name.
        label = f"{verdict.move_id}: {answer.kind} {answer.hit}"
        name = label if len(label) <= 32 else verdict.move_id[:32]
        picked.append((opendojo.Recording(name, events), verdict))
    return picked, skipped


def describe(verdict):
    parts = [a.text + (f" [{a.caveat}]" if a.caveat else "") for a in verdict.answers[:3]]
    mixup = f", before the 50/50 on hit {verdict.mixup_hit}" if verdict.mixup_hit else ""
    return f"{verdict.move_id}: {' or '.join(parts)}{mixup}"


def write_drills(data, picked, out_dir):
    paths = []
    groups = [picked[i:i + opendojo.MAX_RECORDINGS]
              for i in range(0, len(picked), opendojo.MAX_RECORDINGS)]
    for number, group in enumerate(groups, 1):
        title = f"{data['name']} string defense" + (f" {number}" if len(groups) > 1 else "")
        description = "\n".join(["Most used strings first, usage from djab.gg"]
                                + [describe(v) for _, v in group])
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


def ask(fetch, ask_line=input):
    """Asks what to generate until an empty answer."""
    print("StringDefense: OpenDojo drills for a character's most used strings")
    while True:
        character = ask_line("\nCharacter, such as law or devil jin (Enter to quit): ").strip()
        if not character:
            return 0
        args = [to_slug(character)]
        count = ask_line("How many strings? (Enter for 8): ").strip()
        if count:
            args += ["--count", count]
        if (HERE / "cache" / f"{args[0]}.json").exists():
            if ask_line("Download fresh data? (y/N): ").strip().lower() in ("y", "yes"):
                args.append("--refresh")
        try:
            main(args, fetch)
        except SystemExit:
            pass    # a bad answer: the message is already printed, so ask again


def main(argv=None, fetch=djab.fetch_page):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        try:
            return ask(fetch)
        except (EOFError, KeyboardInterrupt):
            return 0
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
    steppable = load_steppable()

    failed = False
    for character in args.characters:
        slug = to_slug(character)
        if not slug.replace("-", "").isalnum():
            parser.error(f"not a character name: {character}")
        try:
            data, cached = djab.load(slug, args.cache, args.refresh, fetch)
        except (urllib.error.URLError, PageFormatError, OSError) as err:
            print(f"{character}: couldn't get data: {err}", file=sys.stderr)
            failed = True
            continue
        print(f"{data['name']}: using " + (f"cached data from {data['fetched']} (--refresh to update)"
                                           if cached else "freshly downloaded data"))
        settings = Settings(react_frames=args.react_frames, rare_ratio=args.rare_ratio,
                            steppable=frozenset(steppable.get(slug, [])),
                            step_frames=args.step_frames)
        picked, skipped = build_recordings(data, settings, args.count)
        if not picked:
            print("  no strings passed the filter")
        for _, verdict in picked:
            print("  " + describe(verdict))
        if args.show_skipped:
            for move_id, reason in skipped:
                print(f"  left out {move_id}: {reason}")
        for path in write_drills(data, picked, args.out):
            print(f"  wrote {path}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
