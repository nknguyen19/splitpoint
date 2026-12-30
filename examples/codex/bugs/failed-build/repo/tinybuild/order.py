from tinybuild.target import Target


def in_order(targets: dict[str, Target], names: list[str]) -> list[Target]:
    """The named targets and all they need, each after what it needs."""
    done: dict[str, Target] = {}
    path: list[str] = []

    def visit(name: str) -> None:
        if name in done:
            return
        if name in path:
            raise ValueError(f"targets need each other: {' -> '.join([*path, name])}")
        path.append(name)
        for needed in targets[name].needs:
            visit(needed)
        path.pop()
        done[name] = targets[name]

    for name in names:
        visit(name)
    return list(done.values())
