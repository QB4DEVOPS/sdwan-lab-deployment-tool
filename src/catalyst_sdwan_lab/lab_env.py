"""Load a gitignored env file without overriding real environment variables."""

import os
import sys
from pathlib import Path


class LabEnvError(Exception):
    pass


def load_startup_env(argv: list[str] | None = None) -> None:
    """Load an env file only when --env-file or CSDWAN_ENV_FILE points at one."""
    path = startup_env_file(argv)
    if path is None:
        return
    try:
        load_lab_env(path, required=True)
    except LabEnvError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


def startup_env_file(argv: list[str] | None = None) -> Path | None:
    """Return the env file the user pointed at, or None when loading is off."""
    args = sys.argv[1:] if argv is None else argv
    for index, arg in enumerate(args):
        if arg == "--env-file" and index + 1 < len(args):
            return Path(args[index + 1])
        if arg.startswith("--env-file="):
            return Path(arg.split("=", 1)[1])
    pointed = os.environ.get("CSDWAN_ENV_FILE")
    if pointed:
        return Path(pointed)
    return None


def load_lab_env(path: Path | None = None, *, required: bool = False) -> None:
    """Read an env file into the process environment.

    Variables already set in the environment win, so a shell or CI secret is
    never replaced by the file. Values are not logged. A missing file is an
    error only when required is set.
    """
    env_path = path or Path.cwd() / "lab.env"
    if not env_path.is_file():
        if required:
            raise LabEnvError(f"Env file not found: {env_path}")
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        parsed = _parse_env_line(raw)
        if parsed is None:
            continue
        key, value = parsed
        if key not in os.environ:
            os.environ[key] = value


def _parse_env_line(raw: str) -> tuple[str, str] | None:
    line = raw.strip()
    if not line or line.startswith("#"):
        return None
    if line.startswith("export "):
        line = line[len("export ") :].strip()
    if "=" not in line:
        return None
    key, value = line.split("=", 1)
    key = key.strip()
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        value = value[1:-1]
    if not key:
        return None
    return key, value
