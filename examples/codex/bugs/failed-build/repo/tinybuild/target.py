from collections.abc import Callable
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Target:
    name: str
    action: Callable[[dict[str, str | None], dict[str, str]], str]
    inputs: list[str] = field(default_factory=list)
    needs: list[str] = field(default_factory=list)
    version: str = "1"
