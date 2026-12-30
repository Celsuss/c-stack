"""The committed per-repository `.c-stack.toml`.

Only project properties belong here: which agent and model suit the project,
how to prepare a new worktree, and how to check a landing. Permission and
command-shaping settings (`auto`, `sign_commits`, `harness_args`, custom
`[harnesses]`) stay in the user config, so a cloned repository cannot change
what an agent is allowed to do.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import subprocess
import tomllib
from typing import Any

from .config import ConfigError

REPO_CONFIG_NAME = ".c-stack.toml"
_JUSTFILE_NAMES = ("justfile", "Justfile", ".justfile")

# Agent choice is top-level so every command that runs an agent shares it;
# tables group settings for one feature.
_TABLE_KEYS = {
    "worktree": frozenset({"setup_cmd"}),
    "land": frozenset({"check_cmd"}),
}
_TOP_LEVEL_KEYS = frozenset({"harness", "model", *_TABLE_KEYS})
# Accepted in the user config but refused here, with a pointer to the user config.
_USER_ONLY_TABLES = ("harnesses", "loop")


class RepoConfigError(ConfigError):
    """Raised when a repository's `.c-stack.toml` is unreadable or invalid."""


@dataclass(frozen=True)
class RepoConfig:
    """Parsed `.c-stack.toml`; `None` means the key is absent.

    An empty `setup_cmd` or `check_cmd` is kept as "" (explicitly disabled).
    """

    path: Path | None = None
    harness: str | None = None
    model: str | None = None
    setup_cmd: str | None = None
    check_cmd: str | None = None


def repo_root(cwd: Path) -> Path | None:
    """Return the Git top-level directory containing cwd, or None."""
    try:
        result = subprocess.run(
            ["git", "-C", str(cwd), "rev-parse", "--show-toplevel"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
        )
    except (FileNotFoundError, NotADirectoryError):
        return None
    if result.returncode != 0:
        return None
    return Path(result.stdout.strip())


def _str(value: Any, path: Path, label: str, *, empty_ok: bool) -> str:
    if not isinstance(value, str) or (not empty_ok and not value.strip()):
        kind = "a string" if empty_ok else "a non-empty string"
        raise RepoConfigError(f"{path}: {label} must be {kind}")
    return value.strip()


def load_repo_config(root: Path) -> RepoConfig:
    """Load `.c-stack.toml` at root; a missing file gives an empty config."""
    path = root / REPO_CONFIG_NAME
    if not path.is_file():
        return RepoConfig()
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise RepoConfigError(f"failed to read {path}: {exc}") from exc

    for key, table in data.items():
        if key in _TABLE_KEYS and not isinstance(table, dict):
            raise RepoConfigError(f"{path}: [{key}] must be a table")
    if isinstance(data.get("loop"), dict) and "model" in data["loop"]:
        raise RepoConfigError(f"{path}: move loop.model to a top-level `model` key")
    user_only = [f"[{key}]" for key in _USER_ONLY_TABLES if key in data]
    if user_only:
        raise RepoConfigError(
            f"{path}: {', '.join(user_only)} can only be set in the user config "
            "(~/.config/c-stack/config.toml), not in a repository's .c-stack.toml"
        )
    unknown = set(data) - _TOP_LEVEL_KEYS
    if unknown:
        raise RepoConfigError(f"{path}: unknown top-level keys: {', '.join(sorted(unknown))}")
    for name, allowed in _TABLE_KEYS.items():
        extra = set(data.get(name, {})) - allowed
        if extra:
            raise RepoConfigError(f"{path}: unknown keys in [{name}]: {', '.join(sorted(extra))}")

    worktree = data.get("worktree", {})
    land = data.get("land", {})
    harness = _str(data["harness"], path, "harness", empty_ok=False) if "harness" in data else None
    model = _str(data["model"], path, "model", empty_ok=False) if "model" in data else None
    if model is not None and harness is None:
        raise RepoConfigError(
            f"{path}: model requires harness (a model name only "
            "makes sense for a specific harness)"
        )
    return RepoConfig(
        path=path,
        harness=harness,
        model=model,
        setup_cmd=(
            _str(worktree["setup_cmd"], path, "worktree.setup_cmd", empty_ok=True)
            if "setup_cmd" in worktree
            else None
        ),
        check_cmd=(
            _str(land["check_cmd"], path, "land.check_cmd", empty_ok=True)
            if "check_cmd" in land
            else None
        ),
    )


def load_repo_config_for(cwd: Path) -> RepoConfig:
    """Load the `.c-stack.toml` of the repository containing cwd, if any."""
    root = repo_root(cwd)
    return load_repo_config(root) if root is not None else RepoConfig()


def has_just_test(root: Path) -> bool:
    """True when root itself (not a parent) has a justfile with a `test` recipe."""
    for name in _JUSTFILE_NAMES:
        justfile = root / name
        if not justfile.is_file():
            continue
        try:
            result = subprocess.run(
                ["just", "--justfile", str(justfile), "--working-directory", str(root), "--show", "test"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except FileNotFoundError:
            return False
        return result.returncode == 0
    return False


def init_repo_config(
    cwd: Path,
    *,
    harness: str | None = None,
    model: str | None = None,
    setup_cmd: str | None = None,
    check_cmd: str | None = None,
    force: bool = False,
) -> tuple[Path, RepoConfig]:
    """Write a starter `.c-stack.toml` at the repository root of cwd.

    Without check_cmd, uses `just test` when the root justfile has a `test`
    recipe. The written file is parsed back, so invalid values never land.
    """
    root = repo_root(cwd)
    if root is None:
        raise RepoConfigError(f"{cwd} is not inside a Git repository")
    path = root / REPO_CONFIG_NAME
    if path.exists() and not force:
        raise RepoConfigError(f"{path} already exists (pass --force to overwrite)")
    if model is not None and harness is None:
        raise RepoConfigError("--model requires --harness")
    if check_cmd is None and has_just_test(root):
        check_cmd = "just test"
    text = render_repo_config(
        harness=harness, model=model, setup_cmd=setup_cmd, check_cmd=check_cmd
    )
    try:
        tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:  # pragma: no cover - render bug
        raise RepoConfigError(f"generated invalid TOML: {exc}") from exc
    path.write_text(text, encoding="utf-8")
    return path, load_repo_config(root)


def _toml_str(value: str) -> str:
    # A JSON string is a valid TOML basic string.
    return json.dumps(value)


def render_repo_config(
    *,
    harness: str | None = None,
    model: str | None = None,
    setup_cmd: str | None = None,
    check_cmd: str | None = None,
) -> str:
    """Return starter `.c-stack.toml` text; None leaves a setting commented out."""

    def line(key: str, value: str | None, example: str) -> str:
        if value is None:
            return f"# {key} = {_toml_str(example)}"
        return f"{key} = {_toml_str(value)}"

    return (
        "# c-stack repository configuration (commit this file)\n"
        "#\n"
        "# Project settings shared by everyone who runs c-stack here. Personal\n"
        "# defaults and agent permissions belong in ~/.config/c-stack/config.toml.\n"
        "\n"
        "# Agent harness for this project. Precedence: --harness, $C_STACK_HARNESS,\n"
        "# this file, then the user config. Must be built in (agy, claude, codex,\n"
        "# opencode) or defined in the user config.\n"
        f"{line('harness', harness, 'claude')}\n"
        "# Model for the harness above; used only when that harness is selected.\n"
        f"{line('model', model, 'opus')}\n"
        "\n"
        "[worktree]\n"
        "# Shell command run once in each new loop worktree, e.g. to install\n"
        "# dependencies. If it fails, the new worktree is removed.\n"
        f"{line('setup_cmd', setup_cmd, 'uv sync')}\n"
        "\n"
        "[land]\n"
        "# Shell command run in the worktree after merging, before pushing.\n"
        "# Unset: `just test` if the root justfile has a test recipe, else no\n"
        "# check. An empty string disables the check for this repository.\n"
        f"{line('check_cmd', check_cmd, 'just test')}\n"
    )
