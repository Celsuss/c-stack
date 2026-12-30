"""Configuration loading and validation for the c-stack CLI."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
import tomllib
from typing import Any

from .harnesses import BUILTIN_HARNESSES, HarnessSpec
from .stream import SUPPORTED_STREAM_FORMATS

DEFAULT_HARNESS = "agy"
DEFAULT_MAX_ITERATIONS = 10
DEFAULT_STOP_TOKEN = "LOOP_DONE"
DEFAULT_AUTO = True
DEFAULT_SIGN_COMMITS = False
DEFAULT_TIMEOUT_SECONDS = 0
DEFAULT_LAND_REMOTE = "origin"
DEFAULT_LAND_FIX_ATTEMPTS = 2

STARTER_CONFIG = """\
# c-stack CLI configuration
#
# Built-in harnesses: agy, claude, codex, opencode
# harness = "agy"

[loop]
# max_iterations = 10
# stop_token = "LOOP_DONE"
# auto = true
# sign_commits = false
# timeout_seconds = 0
# model = ""
# harness_args = []

# Landing finished worktree loops (`c-stack land`, `c-stack loop --land`)
# The check command is per repository: `[land] check_cmd` in the repository's
# .c-stack.toml, else `just test` when its justfile has a test recipe.
[land]
# remote = "origin"
# branch = ""               # target branch; empty = remote HEAD, else "main"
# push = true
# cleanup = true            # remove the worktree and branch after landing
# fix_attempts = 2          # agent attempts to fix a failing check

# Example custom harness or per-harness override:
# [harnesses.my-agent]
# command = ["my-agent", "run"]
# auto_args = ["--auto"]
# model_flag = "--model"
# prompt_mode = "arg"   # "arg" or "stdin"
# extra_args = []
"""

_TOP_LEVEL_KEYS = frozenset({"harness", "loop", "harnesses", "land"})
_LAND_KEYS = frozenset(
    {"remote", "branch", "push", "cleanup", "fix_attempts"}
)
_LOOP_KEYS = frozenset(
    {
        "max_iterations",
        "stop_token",
        "auto",
        "sign_commits",
        "timeout_seconds",
        "model",
        "harness_args",
    }
)
_HARNESS_KEYS = frozenset(
    {
        "command",
        "auto_args",
        "prompt_flag",
        "prompt_mode",
        "model_flag",
        "extra_args",
        "stream_format",
        "stream_args",
    }
)


class ConfigError(ValueError):
    """Raised when configuration cannot be parsed or fails validation."""


@dataclass(frozen=True)
class LoopConfig:
    max_iterations: int = DEFAULT_MAX_ITERATIONS
    stop_token: str = DEFAULT_STOP_TOKEN
    auto: bool = DEFAULT_AUTO
    sign_commits: bool = DEFAULT_SIGN_COMMITS
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS
    model: str | None = None
    harness_args: tuple[str, ...] = ()


@dataclass(frozen=True)
class LandConfig:
    remote: str = DEFAULT_LAND_REMOTE
    branch: str | None = None
    push: bool = True
    cleanup: bool = True
    fix_attempts: int = DEFAULT_LAND_FIX_ATTEMPTS


@dataclass(frozen=True)
class AppConfig:
    harness: str = DEFAULT_HARNESS
    loop: LoopConfig = field(default_factory=LoopConfig)
    land: LandConfig = field(default_factory=LandConfig)
    harnesses: dict[str, HarnessSpec] = field(
        default_factory=lambda: dict(BUILTIN_HARNESSES)
    )
    source_path: Path | None = None


def default_config_path(env: dict[str, str] | None = None) -> Path:
    """Resolve the user configuration file path."""
    source_env = os.environ if env is None else env
    explicit = source_env.get("C_STACK_CONFIG")
    if explicit:
        return Path(explicit).expanduser()
    xdg = source_env.get("XDG_CONFIG_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".config"
    return base / "c-stack" / "config.toml"


def _require_str(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value:
        raise ConfigError(f"{label} must be a non-empty string")
    return value


def _require_optional_str(value: Any, label: str) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ConfigError(f"{label} must be a string")
    return value


def _require_bool(value: Any, label: str) -> bool:
    if not isinstance(value, bool):
        raise ConfigError(f"{label} must be a boolean")
    return value


def _require_int(value: Any, label: str, *, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ConfigError(f"{label} must be an integer >= {minimum}")
    return value


def _require_str_tuple(value: Any, label: str) -> tuple[str, ...]:
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ConfigError(f"{label} must be an array of strings")
    return tuple(value)


def _parse_harness_table(raw_table: Any) -> dict[str, HarnessSpec]:
    if not isinstance(raw_table, dict):
        raise ConfigError("[harnesses] must be a table")
    merged = dict(BUILTIN_HARNESSES)
    for name, entry in raw_table.items():
        if not isinstance(entry, dict):
            raise ConfigError(f"[harnesses.{name}] must be a table")
        unknown = set(entry) - _HARNESS_KEYS
        if unknown:
            names = ", ".join(sorted(unknown))
            raise ConfigError(f"unknown keys in [harnesses.{name}]: {names}")

        base = merged.get(name)
        if "command" in entry:
            command = _require_str_tuple(entry["command"], f"harnesses.{name}.command")
            if not command:
                raise ConfigError(f"harnesses.{name}.command must not be empty")
        elif base is not None:
            command = base.command
        else:
            raise ConfigError(f"harnesses.{name}.command is required for custom harnesses")

        auto_args = (
            _require_str_tuple(entry["auto_args"], f"harnesses.{name}.auto_args")
            if "auto_args" in entry
            else (base.auto_args if base is not None else ())
        )
        prompt_flag = (
            _require_optional_str(entry["prompt_flag"], f"harnesses.{name}.prompt_flag")
            if "prompt_flag" in entry
            else (base.prompt_flag if base is not None else None)
        )
        prompt_mode = (
            _require_str(entry["prompt_mode"], f"harnesses.{name}.prompt_mode")
            if "prompt_mode" in entry
            else (base.prompt_mode if base is not None else "arg")
        )
        if prompt_mode not in ("arg", "stdin"):
            raise ConfigError(
                f"harnesses.{name}.prompt_mode must be 'arg' or 'stdin'"
            )
        model_flag = (
            _require_optional_str(entry["model_flag"], f"harnesses.{name}.model_flag")
            if "model_flag" in entry
            else (base.model_flag if base is not None else "--model")
        )
        extra_args = (
            _require_str_tuple(entry["extra_args"], f"harnesses.{name}.extra_args")
            if "extra_args" in entry
            else (base.extra_args if base is not None else ())
        )
        stream_format = (
            _require_str(entry["stream_format"], f"harnesses.{name}.stream_format")
            if "stream_format" in entry
            else (base.stream_format if base is not None else "text")
        )
        if stream_format not in SUPPORTED_STREAM_FORMATS:
            allowed = ", ".join(sorted(SUPPORTED_STREAM_FORMATS))
            raise ConfigError(
                f"harnesses.{name}.stream_format must be one of: {allowed}"
            )
        stream_args = (
            _require_str_tuple(entry["stream_args"], f"harnesses.{name}.stream_args")
            if "stream_args" in entry
            else (base.stream_args if base is not None else ())
        )
        merged[name] = HarnessSpec(
            name=name,
            command=command,
            auto_args=auto_args,
            prompt_flag=prompt_flag,
            prompt_mode=prompt_mode,
            model_flag=model_flag,
            extra_args=extra_args,
            stream_format=stream_format,
            stream_args=stream_args,
        )
    return merged


def _parse_loop_table(raw_loop: Any) -> LoopConfig:
    if not isinstance(raw_loop, dict):
        raise ConfigError("[loop] must be a table")
    unknown = set(raw_loop) - _LOOP_KEYS
    if unknown:
        names = ", ".join(sorted(unknown))
        raise ConfigError(f"unknown keys in [loop]: {names}")

    return LoopConfig(
        max_iterations=(
            _require_int(raw_loop["max_iterations"], "loop.max_iterations", minimum=1)
            if "max_iterations" in raw_loop
            else DEFAULT_MAX_ITERATIONS
        ),
        stop_token=(
            _require_str(raw_loop["stop_token"], "loop.stop_token")
            if "stop_token" in raw_loop
            else DEFAULT_STOP_TOKEN
        ),
        auto=(
            _require_bool(raw_loop["auto"], "loop.auto")
            if "auto" in raw_loop
            else DEFAULT_AUTO
        ),
        sign_commits=(
            _require_bool(raw_loop["sign_commits"], "loop.sign_commits")
            if "sign_commits" in raw_loop
            else DEFAULT_SIGN_COMMITS
        ),
        timeout_seconds=(
            _require_int(raw_loop["timeout_seconds"], "loop.timeout_seconds", minimum=0)
            if "timeout_seconds" in raw_loop
            else DEFAULT_TIMEOUT_SECONDS
        ),
        model=(
            _require_optional_str(raw_loop["model"], "loop.model")
            if "model" in raw_loop
            else None
        ),
        harness_args=(
            _require_str_tuple(raw_loop["harness_args"], "loop.harness_args")
            if "harness_args" in raw_loop
            else ()
        ),
    )


def _parse_land_table(raw_land: Any) -> LandConfig:
    if not isinstance(raw_land, dict):
        raise ConfigError("[land] must be a table")
    unknown = set(raw_land) - _LAND_KEYS
    if unknown:
        names = ", ".join(sorted(unknown))
        raise ConfigError(f"unknown keys in [land]: {names}")
    defaults = LandConfig()
    return LandConfig(
        remote=(
            _require_str(raw_land["remote"], "land.remote")
            if "remote" in raw_land
            else defaults.remote
        ),
        branch=(
            _require_optional_str(raw_land["branch"], "land.branch")
            if "branch" in raw_land
            else defaults.branch
        ),
        push=(
            _require_bool(raw_land["push"], "land.push")
            if "push" in raw_land
            else defaults.push
        ),
        cleanup=(
            _require_bool(raw_land["cleanup"], "land.cleanup")
            if "cleanup" in raw_land
            else defaults.cleanup
        ),
        fix_attempts=(
            _require_int(raw_land["fix_attempts"], "land.fix_attempts", minimum=0)
            if "fix_attempts" in raw_land
            else defaults.fix_attempts
        ),
    )


def load_config(
    path: Path | None = None,
    *,
    env: dict[str, str] | None = None,
    require_exists: bool = False,
) -> AppConfig:
    """Load configuration from TOML if present, otherwise return defaults."""
    config_path = path if path is not None else default_config_path(env)
    if not config_path.exists():
        if require_exists:
            raise ConfigError(f"config file not found: {config_path}")
        return AppConfig(source_path=None)

    try:
        with config_path.open("rb") as handle:
            data = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"failed to read config {config_path}: {exc}") from exc

    unknown = set(data) - _TOP_LEVEL_KEYS
    if unknown:
        names = ", ".join(sorted(unknown))
        raise ConfigError(f"unknown top-level keys in {config_path}: {names}")

    harnesses = (
        _parse_harness_table(data["harnesses"])
        if "harnesses" in data
        else dict(BUILTIN_HARNESSES)
    )
    harness = (
        _require_str(data["harness"], "harness")
        if "harness" in data
        else DEFAULT_HARNESS
    )
    if harness not in harnesses:
        available = ", ".join(sorted(harnesses))
        raise ConfigError(
            f"unknown default harness {harness!r} in {config_path} "
            f"(available: {available})"
        )

    loop_cfg = _parse_loop_table(data["loop"]) if "loop" in data else LoopConfig()
    land_cfg = _parse_land_table(data["land"]) if "land" in data else LandConfig()
    return AppConfig(
        harness=harness,
        loop=loop_cfg,
        land=land_cfg,
        harnesses=harnesses,
        source_path=config_path,
    )
