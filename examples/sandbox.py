"""Keeps a coding agent inside one temporary folder, with the sandbox of macOS.

Exists because some agents have no sandbox of their own, and what they read goes to a model's maker.
"""

from __future__ import annotations

import functools
import importlib.util
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path

from splitpoint.errors import HarnessAbort

_PYTEST = ("pytest", "_pytest", "py", "pluggy", "iniconfig", "packaging", "pygments")

# The agent can't read the user's files or logins, or learn the user's name from file owners or the
# host name. `xcrun_db` is a cache that macOS's git needs.
_PROFILE = """(version 1)
(allow default)
(deny file-write*)
(deny file-read-data
  (subpath "/Users") (subpath "/Volumes") (subpath "/private/tmp") (subpath "/private/var/folders"))
(allow file-read-data {readable})
(allow file-read-data file-write* (subpath "{box}") (subpath "/dev") (regex #"/xcrun_db"))
(deny process-exec (literal "/usr/bin/security"))
(deny mach-lookup
  (global-name "com.apple.system.opendirectoryd.libinfo")
  (global-name "com.apple.system.DirectoryService.libinfo_v1"))
(deny sysctl-read (sysctl-name "kern.hostname"))
"""


class Sandbox:
    """Runs `program` with an empty home folder, a Python with pytest, and only `env` added."""

    def __init__(self, program: list[str], env: dict[str, str]):
        if sys.platform != "darwin":
            raise HarnessAbort("this example needs the sandbox of macOS")
        self.program = program
        self.extra_env = env
        self.python = Path(_copy_python().name).resolve() / "python"
        self.version = self._check(*program, "--version")
        self._check("pytest", "--version")

    def _check(self, *argv: str) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            box = Path(tmp).resolve()
            command, env = self._wrap(box, *argv)
            r = subprocess.run(
                command, cwd=box, env=env, capture_output=True, text=True, timeout=60
            )
        if r.returncode:
            raise HarnessAbort(f"{argv[0]} does not start in the sandbox: {r.stderr[-500:]}")
        return r.stdout.strip()

    def command(self, box: Path, *args: str) -> tuple[list[str], dict[str, str]]:
        """The command and environment that run the program with `args` inside `box`."""
        return self._wrap(box, *self.program, *args)

    def _wrap(self, box: Path, *argv: str) -> tuple[list[str], dict[str, str]]:
        home, temp = box / "home", box / "tmp"
        home.mkdir(exist_ok=True)
        temp.mkdir()
        (home / ".gitconfig").write_text("[user]\nname = agent\nemail = agent@localhost\n")
        files = [f'(literal "{a}")' for a in self.program if a.startswith("/")]
        profile = _PROFILE.format(
            readable=" ".join([f'(subpath "{self.python}")', *files]), box=box
        )
        # Nothing of the user's environment: no keys, no name, no settings.
        env = {
            "PATH": f"{self.python}/bin:/usr/bin:/bin:/usr/sbin:/sbin",
            "HOME": str(home),
            "TMPDIR": str(temp),
            "TMPPREFIX": f"{temp}/zsh",  # where zsh keeps here documents, instead of /tmp
            "USER": "agent",
            "LOGNAME": "agent",
            "LANG": "en_US.UTF-8",
        }
        return ["/usr/bin/sandbox-exec", "-p", profile, *argv], env | self.extra_env


def find_program(name: str | list[str], option: str) -> list[str]:
    if isinstance(name, list):
        return name
    found = shutil.which(name)
    if found is None:
        raise HarnessAbort(f"{name} not found; give its path as {option}")
    return [str(Path(found).resolve())]


@functools.cache
def _copy_python() -> tempfile.TemporaryDirectory:
    """A folder with a Python that has pytest. Its path doesn't hold the user's name."""
    folder = tempfile.TemporaryDirectory(prefix="agent-python-")
    to = Path(folder.name).resolve() / "python"
    # -c makes a clone, which takes no time and no space.
    subprocess.run(["/bin/cp", "-Rc", sys.base_prefix, to], check=True)
    packages = Path(sysconfig.get_path("purelib", "posix_prefix", {"base": str(to)}))
    for name in _PYTEST:
        spec = importlib.util.find_spec(name)
        assert spec is not None and spec.origin is not None, f"{name} is not installed"
        source = Path(spec.origin)
        if source.name == "__init__.py":
            shutil.copytree(source.parent, packages / name, dirs_exist_ok=True)
            # pytest looks up the versions of its packages here.
            for info in source.parent.parent.glob(f"{name}-*.dist-info"):
                shutil.copytree(info, packages / info.name, dirs_exist_ok=True)
        else:
            shutil.copy(source, packages)
    script = to / "bin/pytest"
    ours = (Path(sys.executable).parent / "pytest").read_text()
    script.write_text(f"#!{to}/bin/python\n{ours.split(chr(10), 1)[1]}")
    script.chmod(0o755)
    return folder
