import hashlib

from tinybuild.order import in_order
from tinybuild.target import Target


class BuildFailed(Exception):
    def __init__(self, failed: list[str]):
        self.failed = failed
        super().__init__(f"failed: {', '.join(failed)}")


class Builder:
    def __init__(self, targets: list[Target], files: dict[str, str], state: dict | None = None):
        self.targets = {t.name: t for t in targets}
        self.files = files
        self.state = state if state is not None else {}

    def build(self, names: list[str]) -> list[str]:
        ran, failed = [], []
        for target in in_order(self.targets, names):
            key = self._key(target)
            known = self.state.setdefault(target.name, {"key": None, "output": ""})
            if known["key"] == key:
                continue
            known["key"] = key
            inputs = {path: self.files.get(path) for path in target.inputs}
            needs = {name: self.state[name]["output"] for name in target.needs}
            try:
                known["output"] = target.action(inputs, needs)
            except Exception:
                failed.append(target.name)
                continue
            ran.append(target.name)
        if failed:
            raise BuildFailed(failed)
        return ran

    def _key(self, target: Target) -> str:
        parts = [target.version]
        parts += [self.files.get(path) or "" for path in target.inputs]
        parts += [self.state[name]["key"] for name in target.needs]
        return hashlib.sha256("".join(parts).encode()).hexdigest()
