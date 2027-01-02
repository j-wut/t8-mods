"""Reads the data a djab.gg page ships inside its own HTML.

The pages are rendered with their route data inlined as a JavaScript object
literal (`$_TSR.router=(...)`). This is a small parser for that literal. It
never executes anything from the page.
"""
import json
import re

_TOKEN = re.compile(r"""\s*(?:
    (?P<assign>\$R\[(?P<aid>\d+)\]=)
  | (?P<ref>\$R\[(?P<rid>\d+)\])
  | (?P<str>"(?:[^"\\]|\\.)*")
  | (?P<num>-?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)
  | (?P<bool>!0|!1)
  | (?P<word>[A-Za-z_$][\w$]*(?:\ 0)?)
  | (?P<punct>[{}\[\],:])
)""", re.X)


class PageFormatError(Exception):
    """The page no longer has the structure this tool knows how to read."""


class _Parser:
    def __init__(self, text, pos):
        self.text, self.pos, self.refs = text, pos, {}

    def token(self):
        m = _TOKEN.match(self.text, self.pos)
        if not m:
            raise PageFormatError(f"unexpected data at offset {self.pos}")
        self.pos = m.end()
        return m

    def peek(self):
        m = _TOKEN.match(self.text, self.pos)
        return m.group("punct") if m else None

    def value(self, ref=None):
        m = self.token()
        kind = m.lastgroup if m.lastgroup not in ("aid", "rid") else None
        if m.group("assign"):
            return self.value(int(m.group("aid")))
        if m.group("ref"):
            return self.refs.get(int(m.group("rid")))
        if kind == "str":
            return json.loads(re.sub(r"\\x([0-9a-fA-F]{2})", r"\\u00\1", m.group("str")))
        if kind == "num":
            raw = m.group("num")
            return float(raw) if re.search(r"[.eE]", raw) else int(raw)
        if kind == "bool":
            return m.group("bool") == "!0"
        if kind == "word":
            if m.group("word") in ("null", "void 0", "undefined"):
                return None
            raise PageFormatError(f"unexpected word {m.group('word')!r}")
        if m.group("punct") == "[":
            out = []
            if ref is not None:
                self.refs[ref] = out
            while self.peek() != "]":
                out.append(self.value())
                if self.peek() == ",":
                    self.token()
            self.token()
            return out
        if m.group("punct") == "{":
            out = {}
            if ref is not None:
                self.refs[ref] = out
            while self.peek() != "}":
                k = self.token()
                key = json.loads(k.group("str")) if k.group("str") else k.group("word") or k.group("num")
                if key is None or self.token().group("punct") != ":":
                    raise PageFormatError(f"bad key at offset {self.pos}")
                out[key] = self.value()
                if self.peek() == ",":
                    self.token()
            self.token()
            return out
        raise PageFormatError(f"unexpected {m.group(0)!r}")


def route_matches(html):
    """Returns {route id: loader data} for every route on the page."""
    start = html.find("$_TSR.router=")
    start = html.find("$R[0]=", start) if start >= 0 else -1
    if start < 0:
        raise PageFormatError("no embedded page data found")
    parser = _Parser(html, start)
    data = parser.value()
    return {m.get("i", ""): m.get("l") for m in data.get("matches", [])}
