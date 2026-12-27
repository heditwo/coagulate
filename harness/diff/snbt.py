"""A small SNBT reader for RCON output (data get). It returns Python values with typed numbers, so
that "1b" and "1" stay different, and prints them back with sorted compound keys.
"""

import re

_NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?[bBsSlLfFdD]?")
_BARE = re.compile(r"[A-Za-z0-9_\-.+]+")


# Each level costs several Python frames; deeper RCON output is not expected in the lab.
MAX_DEPTH = 128


class SnbtError(ValueError):
    pass


def parse(text: str):
    parser = _Parser(text)
    value = parser.value()
    parser.space()
    if parser.pos != len(text):
        raise SnbtError(f"trailing text at {parser.pos}")
    return value


def canonical(value) -> str:
    if isinstance(value, dict):
        return "{" + ", ".join(f"{_key(k)}: {canonical(v)}" for k, v in sorted(value.items())) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(canonical(v) for v in value) + "]"
    if isinstance(value, tuple):
        kind, items = value
        return f"[{kind};" + ", ".join(items) + "]"
    return value


def _key(key: str) -> str:
    return key if _BARE.fullmatch(key) else '"' + key.replace("\\", "\\\\").replace('"', '\\"') + '"'


class _Parser:
    def __init__(self, text: str):
        self.text = text
        self.pos = 0
        self.depth = 0

    def space(self) -> None:
        while self.pos < len(self.text) and self.text[self.pos] in " \t\n":
            self.pos += 1

    def peek(self) -> str:
        self.space()
        return self.text[self.pos] if self.pos < len(self.text) else ""

    def expect(self, char: str) -> None:
        if self.peek() != char:
            raise SnbtError(f"expected {char!r} at {self.pos}")
        self.pos += 1

    def value(self):
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise SnbtError("nested too deeply")
        try:
            return self._value()
        finally:
            self.depth -= 1

    def _value(self):
        char = self.peek()
        if char == "{":
            return self.compound()
        if char == "[":
            return self.list()
        if char and char in "\"'":
            return self.quoted()
        match = _BARE.match(self.text, self.pos)
        if not match:
            raise SnbtError(f"unexpected {char!r} at {self.pos}")
        self.pos = match.end()
        token = match.group(0)
        if _NUMBER.fullmatch(token):
            return token
        return '"' + token + '"' if token not in ("true", "false") else token

    def quoted(self) -> str:
        quote = self.text[self.pos]
        self.pos += 1
        out = []
        while True:
            if self.pos >= len(self.text):
                raise SnbtError("unterminated string")
            char = self.text[self.pos]
            self.pos += 1
            if char == "\\":
                if self.pos >= len(self.text):
                    raise SnbtError("unterminated string")
                out.append(self.text[self.pos])
                self.pos += 1
            elif char == quote:
                break
            else:
                out.append(char)
        text = "".join(out)
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'

    def compound(self) -> dict:
        self.expect("{")
        out = {}
        if self.peek() == "}":
            self.pos += 1
            return out
        while True:
            key = self.quoted()[1:-1] if self.peek() and self.peek() in "\"'" else self._bare_key()
            self.expect(":")
            out[key] = self.value()
            if self.peek() == ",":
                self.pos += 1
                continue
            self.expect("}")
            return out

    def _bare_key(self) -> str:
        match = _BARE.match(self.text, self.pos)
        if not match:
            raise SnbtError(f"bad key at {self.pos}")
        self.pos = match.end()
        return match.group(0)

    def list(self):
        self.expect("[")
        if self.text[self.pos:self.pos + 2] in ("B;", "I;", "L;"):
            kind = self.text[self.pos]
            self.pos += 2
            items = []
            while self.peek() != "]":
                match = _NUMBER.match(self.text, self.pos)
                if not match:
                    raise SnbtError(f"bad array item at {self.pos}")
                items.append(match.group(0))
                self.pos = match.end()
                if self.peek() == ",":
                    self.pos += 1
            self.pos += 1
            return (kind, items)
        out = []
        if self.peek() == "]":
            self.pos += 1
            return out
        while True:
            out.append(self.value())
            if self.peek() == ",":
                self.pos += 1
                continue
            self.expect("]")
            return out
