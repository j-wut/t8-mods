"""Gets one character's frame data and usage order from djab.gg.

The character's "pressure sequences" page carries both inside its HTML, so one
request per character is enough. The result is cached on disk, and the site is
only contacted again when a refresh is asked for.
"""
import json
import time
import urllib.request
from pathlib import Path

from .page_data import PageFormatError, route_matches

PAGE = "https://djab.gg/{slug}/insights/sequences"
CACHE_VERSION = 2


def fetch_page(slug):
    request = urllib.request.Request(PAGE.format(slug=slug),
                                     headers={"User-Agent": "StringDefense/1.0"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8")


def _value(field):
    return field.get("value") if isinstance(field, dict) else field


def extract(html):
    """Keeps only what the generator needs, in a flat form."""
    data = next((v for v in route_matches(html).values()
                 if isinstance(v, dict) and "doc" in v and "sequences" in v), None)
    if data is None:
        raise PageFormatError("the page has no move data")
    try:
        doc = data["doc"]
        actions = {a["id"]: a for a in doc["rows"]["actions"]}
        names = [a["id"] for a in doc["actions"]]
        ranked = [names[i] for i in data["sequences"]["next"]]
        general = next((s for s in data["moves"]["situations"] if s["id"] == "general"), {"uses": []})
        shares = {names[u["action"]]: u["share"] for u in general["uses"]}
        moves = {}
        for row in doc["rows"]["moves"]:
            steps = row["steps"]
            last = steps[-1] if steps else {}
            hits = [h for s in steps for h in actions.get(s["action"], {"hits": []})["hits"]]
            follows = _value(last.get("follows")) or {}
            moves[row["id"]] = {
                "parent": row["parent"],
                "situation": row["situation"],
                "conditions": row["conditions"],
                "inputs": [s["input"] for s in steps],
                "levels": [str(_value(h["level"])).lower() for h in hits],
                "startup": _value(hits[0]["frame"]) if hits else None,
                "window": last.get("window"),
                "jail": follows.get("jail"),
                "combo": follows.get("combo"),
                "free": follows.get("free_on_block"),
                "block": _value(row["figures"]["block"]),
                "airborne": any(actions.get(s["action"], {}).get("airborne") for s in steps),
                "armor": any(actions.get(s["action"], {}).get("power_crush") for s in steps),
                "homing": any(b["kind"] == "homing" and not b["when"] for b in row["badges"]),
                "name": _value(row["name"]),
                "share": shares.get(row["id"]),
                "rank": None,
            }
    except (KeyError, IndexError, TypeError) as err:
        raise PageFormatError(f"the page's move data has changed shape ({err!r})") from err
    for position, move_id in enumerate(ranked, 1):
        if move_id in moves:
            moves[move_id]["rank"] = position
    if not moves or not ranked:
        raise PageFormatError("the page has no moves or no usage data")
    return {"version": CACHE_VERSION, "slug": doc["character"], "name": doc["name"],
            "ranks": doc.get("ranks"), "fetched": time.strftime("%Y-%m-%d"), "moves": moves}


def cached(slug, cache_dir):
    """The saved data, or None. Never downloads."""
    try:
        data = json.loads((Path(cache_dir) / f"{slug}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if data.get("version") == CACHE_VERSION else None


def load(slug, cache_dir, refresh=False, fetch=fetch_page):
    """Returns (data, came_from_cache)."""
    path = Path(cache_dir) / f"{slug}.json"
    if path.exists() and not refresh:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("version") == CACHE_VERSION:
            return data, True
    data = extract(fetch(slug))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    return data, False
