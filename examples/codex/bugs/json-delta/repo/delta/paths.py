def join(path: str, key: str | int) -> str:
    return f"{path}/{key}"


def parts(path: str) -> list[str]:
    return [p for p in path.split("/") if p]
