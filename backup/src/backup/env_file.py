"""Reads and changes a .env file, as compose understands it."""

import re

LINE = re.compile(r"^\s*(?:export\s+)?(?P<name>\w+)\s*=\s*(?P<value>.*?)\s*$")


def read(text: str) -> dict[str, str]:
    return {
        match["name"]: _unquote(match["value"])
        for match in map(LINE.match, text.splitlines())
        if match
    }


def change(text: str, values: dict[str, str]) -> str:
    """Sets each value, in its place when the file has it, and leaves all else as it is."""
    lines = []
    left = dict(values)
    for line in text.splitlines():
        match = LINE.match(line)
        if match is None or match["name"] not in values:
            lines.append(line)
        elif match["name"] in left:
            lines.append(f"{match['name']}={_quote(left.pop(match['name']))}")
        # Else it is set twice, of which only the last counts for compose: one is enough.
    lines += [f"{name}={_quote(value)}" for name, value in left.items()]
    return "\n".join(lines) + "\n"


def _quote(value: str) -> str:
    """Compose takes a value in single quotes as it is, but it cannot hold one."""
    if "'" not in value:
        return f"'{value}'"
    return '"' + re.sub(r'(["\\$])', r"\\\1", value) + '"'


def _unquote(value: str) -> str:
    if value.startswith("'"):
        return value[1:].partition("'")[0]
    if value.startswith('"'):
        quoted = re.match(r'"((?:[^"\\]|\\.)*)', value)
        return re.sub(r"\\(.)", r"\1", quoted[1]) if quoted else ""
    # Without quotes, a comment may follow.
    return re.split(r"(?:^|\s)#", value, maxsplit=1)[0].strip()
