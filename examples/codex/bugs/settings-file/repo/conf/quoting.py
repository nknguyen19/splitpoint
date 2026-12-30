def needs_quotes(value: str) -> bool:
    return value != value.strip() or any(c in value for c in '#"\n')


def quote(value: str) -> str:
    return '"' + value.replace('"', '\\"').replace("\n", "\\n") + '"'


def unquote(text: str) -> str:
    inner = text[1:-1]
    return inner.replace("\\n", "\n").replace("\\t", "\t").replace('\\"', '"').replace("\\\\", "\\")
