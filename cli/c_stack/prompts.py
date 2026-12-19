"""Prompt template discovery, parsing, rendering, and `prompts` subcommand."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re

from . import repo_root

_VAR_RE = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_-]*)\s*\}\}")
_FRONTMATTER_KEYS = frozenset({"description", "stop_token", "max_iterations"})


class PromptError(ValueError):
    """Raised when a prompt template cannot be loaded or rendered."""


@dataclass(frozen=True)
class PromptTemplate:
    name: str
    path: Path
    body: str
    description: str = ""
    stop_token: str | None = None
    max_iterations: int | None = None
    variables: tuple[str, ...] = ()


def default_prompts_dir(env: dict[str, str] | None = None) -> Path:
    """Return the prompts template directory."""
    source_env = os.environ if env is None else env
    explicit = source_env.get("C_STACK_PROMPTS_DIR")
    if explicit:
        return Path(explicit).expanduser()
    return repo_root() / "prompts"


def _strip_quotes(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def parse_prompt_document(text: str, *, source: str = "<prompt>") -> tuple[dict[str, str], str]:
    """Split optional leading `---` frontmatter from the prompt body."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text

    end = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end = idx
            break
    if end is None:
        raise PromptError(f"{source}: missing closing '---' for frontmatter")

    fields: dict[str, str] = {}
    for raw in lines[1:end]:
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        if ":" not in raw:
            raise PromptError(f"{source}: malformed frontmatter line: {raw!r}")
        key, _, value = raw.partition(":")
        key = key.strip()
        if key not in _FRONTMATTER_KEYS:
            allowed = ", ".join(sorted(_FRONTMATTER_KEYS))
            raise PromptError(
                f"{source}: unknown frontmatter key {key!r} (allowed: {allowed})"
            )
        fields[key] = _strip_quotes(value.strip())

    body = "\n".join(lines[end + 1 :]).lstrip("\n")
    if text.endswith("\n") and body and not body.endswith("\n"):
        body += "\n"
    return fields, body


def extract_variables(text: str) -> tuple[str, ...]:
    """Return unique `{{var}}` placeholder names in order of first appearance."""
    seen: list[str] = []
    for match in _VAR_RE.finditer(text):
        name = match.group(1)
        if name not in seen:
            seen.append(name)
    return tuple(seen)


def parse_var_assignments(raw_vars: list[str]) -> dict[str, str]:
    """Parse repeatable KEY=VALUE arguments into a dictionary."""
    result: dict[str, str] = {}
    for item in raw_vars:
        if "=" not in item:
            raise PromptError(f"invalid --var {item!r}; expected KEY=VALUE")
        key, _, value = item.partition("=")
        key = key.strip()
        if not key or not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_-]*", key):
            raise PromptError(f"invalid variable name {key!r} in --var {item!r}")
        result[key] = value
    return result


def render_variables(text: str, variables: dict[str, str], *, strict: bool = True) -> str:
    """Substitute `{{var}}` placeholders in a single pass."""
    required = set(extract_variables(text))
    provided = set(variables)
    missing = sorted(required - provided)
    if missing:
        names = ", ".join(missing)
        hint = " ".join(f"-v {name}=..." for name in missing)
        raise PromptError(f"missing required prompt variable(s): {names} (pass {hint})")
    if strict:
        extra = sorted(provided - required)
        if extra:
            names = ", ".join(extra)
            raise PromptError(f"unexpected prompt variable(s): {names}")

    return _VAR_RE.sub(lambda match: variables[match.group(1)], text)


def load_template(name: str, prompts_dir: Path | None = None) -> PromptTemplate:
    """Load a named template from prompts/<name>.md."""
    directory = prompts_dir if prompts_dir is not None else default_prompts_dir()
    normalized = name[:-3] if name.endswith(".md") else name
    if (
        not normalized
        or normalized.startswith("_")
        or "/" in normalized
        or "\\" in normalized
        or normalized in (".", "..")
    ):
        raise PromptError(f"invalid template name: {name!r}")

    path = directory / f"{normalized}.md"
    if not path.is_file():
        available = [t.name for t in list_templates(directory)] if directory.is_dir() else []
        suffix = (
            f" (available: {', '.join(available)})"
            if available
            else f" (no templates found in {directory})"
        )
        raise PromptError(f"template {normalized!r} not found{suffix}")

    text = path.read_text(encoding="utf-8")
    fields, body = parse_prompt_document(text, source=str(path))
    if not body.strip():
        raise PromptError(f"{path}: prompt body is empty")

    max_iterations: int | None = None
    if "max_iterations" in fields:
        try:
            max_iterations = int(fields["max_iterations"])
        except ValueError as exc:
            raise PromptError(
                f"{path}: frontmatter max_iterations must be a positive integer"
            ) from exc
        if max_iterations < 1:
            raise PromptError(
                f"{path}: frontmatter max_iterations must be >= 1"
            )

    stop_token = fields.get("stop_token") or None
    return PromptTemplate(
        name=normalized,
        path=path,
        body=body,
        description=fields.get("description", ""),
        stop_token=stop_token,
        max_iterations=max_iterations,
        variables=extract_variables(body),
    )


def list_templates(prompts_dir: Path | None = None) -> list[PromptTemplate]:
    """List all non-scaffold templates in prompts/ sorted by name."""
    directory = prompts_dir if prompts_dir is not None else default_prompts_dir()
    if not directory.is_dir():
        return []
    templates: list[PromptTemplate] = []
    for path in sorted(directory.glob("*.md")):
        if path.name.startswith("_"):
            continue
        templates.append(load_template(path.stem, directory))
    return templates
