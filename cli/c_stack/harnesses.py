"""Agent harness command builders and subprocess environment helpers."""

from __future__ import annotations

from dataclasses import dataclass
import os
from typing import Mapping


from .stream import SUPPORTED_STREAM_FORMATS


class HarnessError(ValueError):
    """Raised when a harness specification or invocation is invalid."""


@dataclass(frozen=True)
class HarnessSpec:
    name: str
    command: tuple[str, ...]
    auto_args: tuple[str, ...] = ()
    prompt_flag: str | None = None
    prompt_mode: str = "arg"
    model_flag: str | None = "--model"
    extra_args: tuple[str, ...] = ()
    stream_format: str = "text"
    stream_args: tuple[str, ...] = ()


BUILTIN_HARNESSES: dict[str, HarnessSpec] = {
    "agy": HarnessSpec(
        name="agy",
        command=("agy",),
        auto_args=("--mode", "auto"),
        prompt_flag="--print",
        prompt_mode="arg",
        model_flag="--model",
        stream_format="agy-stream-json",
        stream_args=("--output-format", "stream-json"),
    ),
    "claude": HarnessSpec(
        name="claude",
        command=("claude",),
        auto_args=("--permission-mode", "auto"),
        prompt_flag="-p",
        prompt_mode="arg",
        model_flag="--model",
        stream_format="claude-stream-json",
        stream_args=(
            "--output-format",
            "stream-json",
            "--verbose",
            "--include-partial-messages",
        ),
    ),
    "codex": HarnessSpec(
        name="codex",
        command=("codex", "exec"),
        auto_args=("--full-auto",),
        prompt_flag=None,
        prompt_mode="arg",
        model_flag="--model",
    ),
    "opencode": HarnessSpec(
        name="opencode",
        command=("opencode", "run"),
        auto_args=(),
        prompt_flag=None,
        prompt_mode="arg",
        model_flag="--model",
    ),
}


def _has_output_format_override(args: tuple[str, ...]) -> bool:
    return any(arg == "--output-format" or arg.startswith("--output-format=") for arg in args)


def build_harness_command(
    spec: HarnessSpec,
    prompt: str,
    *,
    auto: bool = True,
    model: str | None = None,
    extra_args: tuple[str, ...] = (),
    stream: bool = True,
) -> tuple[list[str], str | None, str]:
    """Build (argv, stdin_text, effective_stream_format) for one harness run."""
    if spec.stream_format not in SUPPORTED_STREAM_FORMATS:
        raise HarnessError(
            f"unsupported stream_format {spec.stream_format!r} for {spec.name!r}"
        )

    argv = list(spec.command)
    if auto and spec.auto_args:
        argv.extend(spec.auto_args)

    combined_extra = spec.extra_args + extra_args
    use_stream = (
        stream
        and spec.stream_format != "text"
        and not _has_output_format_override(combined_extra)
    )
    effective_stream_format = spec.stream_format if use_stream else "text"
    if use_stream and spec.stream_args:
        argv.extend(spec.stream_args)

    if model:
        if not spec.model_flag:
            raise HarnessError(
                f"harness {spec.name!r} does not define a model_flag; "
                "pass model options after '--' instead"
            )
        argv.extend([spec.model_flag, model])
    if combined_extra:
        argv.extend(combined_extra)

    if spec.prompt_mode == "stdin":
        if spec.prompt_flag:
            argv.append(spec.prompt_flag)
        return argv, prompt, effective_stream_format

    if spec.prompt_mode == "arg":
        if spec.prompt_flag:
            argv.extend([spec.prompt_flag, prompt])
        else:
            if prompt.startswith("-"):
                argv.append("--")
            argv.append(prompt)
        return argv, None, effective_stream_format

    raise HarnessError(f"unsupported prompt_mode {spec.prompt_mode!r} for {spec.name!r}")


def build_subprocess_env(
    base_env: Mapping[str, str] | None = None,
    *,
    sign_commits: bool = False,
) -> dict[str, str]:
    """Construct child environment, disabling Git commit signing by default."""
    env = dict(os.environ if base_env is None else base_env)
    if sign_commits:
        return env

    env["GIT_TERMINAL_PROMPT"] = "0"
    raw_count = env.get("GIT_CONFIG_COUNT", "0").strip()
    try:
        count = int(raw_count) if raw_count else 0
    except ValueError as exc:
        raise HarnessError(
            f"invalid GIT_CONFIG_COUNT in environment: {raw_count!r}"
        ) from exc
    if count < 0:
        raise HarnessError(f"negative GIT_CONFIG_COUNT in environment: {count}")

    overrides = (
        ("commit.gpgsign", "false"),
        ("tag.gpgsign", "false"),
    )
    for offset, (key, value) in enumerate(overrides):
        idx = count + offset
        env[f"GIT_CONFIG_KEY_{idx}"] = key
        env[f"GIT_CONFIG_VALUE_{idx}"] = value
    env["GIT_CONFIG_COUNT"] = str(count + len(overrides))
    return env
