import re

from conf.errors import ConfError
from conf.quoting import needs_quotes, quote, unquote

KEY = re.compile(r"[A-Za-z0-9_.-]+")


def loads(text: str) -> dict[str, str]:
    settings = {}
    for number, line in enumerate(text.split("\n"), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, equals, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not equals or not KEY.fullmatch(key):
            raise ConfError(number, "expected key = value")
        if value.startswith('"'):
            try:
                settings[key] = unquote(value)
            except ValueError as exc:
                raise ConfError(number, str(exc)) from None
        else:
            settings[key] = value.split("#", 1)[0].strip()
    return settings


def dumps(settings: dict[str, str]) -> str:
    lines = []
    for key, value in settings.items():
        lines.append(f"{key} = {quote(value) if needs_quotes(value) else value}\n")
    return "".join(lines)
