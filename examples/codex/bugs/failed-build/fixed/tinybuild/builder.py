import hashlib
import json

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
        ran, failed, held = [], [], set()
        for target in in_order(self.targets, names):
            if held & set(target.needs):
                held.add(target.name)
                continue
            inputs = {path: self.files.get(path) for path in target.inputs}
            needs = {name: self.state[name]["output"] for name in target.needs}
            facts = json.dumps([target.version, inputs, needs], sort_keys=True)
            key = hashlib.sha256(facts.encode()).hexdigest()
            if self.state.get(target.name, {}).get("key") == key:
                continue
            try:
                output = target.action(inputs, needs)
            except Exception:
                failed.append(target.name)
                held.add(target.name)
                continue
            self.state[target.name] = {"key": key, "output": output}
            ran.append(target.name)
        if failed:
            raise BuildFailed(sorted(failed))
        return ran
