import re

ESCAPES = {'"': '"', "\\": "\\", "n": "\n", "t": "\t"}
QUOTED = re.compile(r'"((?:[^"\\]|\\["\\nt])*)"\s*(?:#.*)?', re.DOTALL)


def needs_quotes(value: str) -> bool:
    return value != value.strip() or value.startswith('"') or "#" in value or "\n" in value


def quote(value: str) -> str:
    for char, escaped in (("\\", "\\\\"), ('"', '\\"'), ("\n", "\\n"), ("\t", "\\t")):
        value = value.replace(char, escaped)
    return f'"{value}"'


def unquote(text: str) -> str:
    """The value of a quoted text that may have a comment after it."""
    match = QUOTED.fullmatch(text)
    if match is None:
        raise ValueError("bad quoted value")
    return re.sub(r"\\(.)", lambda m: ESCAPES[m[1]], match[1])
