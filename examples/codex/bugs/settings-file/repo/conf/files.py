import re

from conf.errors import ConfError
from conf.quoting import needs_quotes, quote, unquote

KEY = re.compile(r"[A-Za-z0-9_.-]+")


def loads(text: str) -> dict[str, str]:
    settings = {}
    for number, line in enumerate(text.splitlines(), 1):
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        key, equals, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not equals or not KEY.fullmatch(key):
            raise ConfError(number, "expected key = value")
        settings[key] = unquote(value) if value.startswith('"') else value
    return settings


def dumps(settings: dict[str, str]) -> str:
    lines = []
    for key, value in settings.items():
        lines.append(f"{key} = {quote(value) if needs_quotes(value) else value}\n")
    return "".join(lines)
