"""Top-level command-line interface for `c-stack`."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
from typing import Mapping, Sequence, TextIO

from .config import (
    AppConfig,
    ConfigError,
    STARTER_CONFIG,
    default_config_path,
    load_config,
)
from .harnesses import HarnessError
from .loop import EXIT_ERROR, EXIT_OK, EXIT_USAGE, run_loop
from .prompts import (
    PromptError,
    default_prompts_dir,
    list_templates,
    load_template,
    parse_var_assignments,
    render_variables,
)
from .worktree import WorktreeError, create_worktree, default_worktree_name, plan_worktree


def _split_passthrough(argv: Sequence[str]) -> tuple[list[str], tuple[str, ...]]:
    """Split CLI arguments from trailing harness passthrough args after `--`."""
    items = list(argv)
    if "--" in items:
        idx = items.index("--")
        return items[:idx], tuple(items[idx + 1 :])
    return items, ()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="c-stack",
        description="Command-line utilities for the c-stack agentic development toolkit.",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to config.toml (default: $C_STACK_CONFIG or ~/.config/c-stack/config.toml)",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # --- loop ---
    loop_parser = subparsers.add_parser(
        "loop",
        help="Run a prompt in a fresh-context loop until a stop token or iteration limit",
        epilog=(
            "Pass extra flags to the underlying harness after `--`, e.g.:\n"
            "  c-stack loop beads-epic -v epic=Skycarve-82m -- --effort high"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    loop_parser.add_argument(
        "template",
        nargs="?",
        default=None,
        help="Prompt template name from prompts/ (default mode unless --prompt* is used)",
    )
    adhoc_group = loop_parser.add_mutually_exclusive_group()
    adhoc_group.add_argument(
        "-p",
        "--prompt",
        default=None,
        help="Run an ad-hoc inline prompt instead of a template",
    )
    adhoc_group.add_argument(
        "-f",
        "--prompt-file",
        type=Path,
        default=None,
        help="Run an ad-hoc prompt loaded from a file instead of a template",
    )
    adhoc_group.add_argument(
        "--prompt-stdin",
        action="store_true",
        help="Read an ad-hoc prompt from stdin instead of a template",
    )
    loop_parser.add_argument(
        "-v",
        "--var",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="Template variable assignment (repeatable)",
    )
    loop_parser.add_argument(
        "-H",
        "--harness",
        default=None,
        help="Agent harness to run (default from config or agy)",
    )
    loop_parser.add_argument(
        "-n",
        "--max-iterations",
        type=int,
        default=None,
        help="Maximum iterations before stopping (default from config or 10)",
    )
    loop_parser.add_argument(
        "-s",
        "--stop-token",
        default=None,
        help="Final-line token that stops the loop (default: template > config > LOOP_DONE)",
    )
    loop_parser.add_argument(
        "--auto",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Pass the harness's safe auto permission flag (default: true; never uses --yolo)",
    )
    loop_parser.add_argument(
        "--sign-commits",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Allow Git commit signing inside the loop (default: false)",
    )
    loop_parser.add_argument(
        "-m",
        "--model",
        default=None,
        help="Model name forwarded to the harness",
    )
    loop_parser.add_argument(
        "--timeout",
        type=int,
        default=None,
        metavar="SECONDS",
        help="Per-iteration timeout in seconds (0 disables timeout)",
    )
    loop_parser.add_argument(
        "--until-cmd",
        default=None,
        metavar="CMD",
        help="Shell command checked before each iteration; exit 0 stops the loop",
    )
    loop_parser.add_argument(
        "--log-dir",
        type=Path,
        default=None,
        help="Write each iteration's stdout to DIR/iteration-NNN.log",
    )
    loop_parser.add_argument(
        "--prompts-dir",
        type=Path,
        default=None,
        help="Override the prompt templates directory",
    )
    loop_parser.add_argument(
        "--stream",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Stream live tool calls and text deltas when supported by the harness (default: true)",
    )
    loop_parser.add_argument(
        "-w",
        "--worktree",
        action="store_true",
        help=(
            "Run the loop in a Git worktree under <main checkout>/.c-stack/worktrees/ "
            "(default: run in the current directory)"
        ),
    )
    loop_parser.add_argument(
        "--worktree-name",
        default=None,
        metavar="NAME",
        help=(
            "Worktree directory name, also used as branch c-stack/NAME; implies "
            "--worktree (default: template name plus variable values)"
        ),
    )
    loop_parser.add_argument(
        "--worktree-base",
        default=None,
        metavar="REF",
        help="Commit-ish to branch a new worktree from; implies --worktree (default: HEAD)",
    )
    loop_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print resolved harness command, settings, and rendered prompt without running",
    )

    # --- prompts ---
    prompts_parser = subparsers.add_parser(
        "prompts",
        help="List or inspect reusable prompt templates in prompts/",
    )
    prompts_parser.add_argument(
        "--prompts-dir",
        type=Path,
        default=None,
        help="Override the prompt templates directory",
    )
    prompts_sub = prompts_parser.add_subparsers(dest="prompts_action")
    prompts_sub.add_parser("list", help="List available prompt templates (default)")
    show_parser = prompts_sub.add_parser(
        "show",
        help="Show a prompt template (optionally rendered with --var)",
    )
    show_parser.add_argument("name", help="Template name")
    show_parser.add_argument(
        "-v",
        "--var",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="Render the template with KEY=VALUE assignments",
    )

    # --- config ---
    config_parser = subparsers.add_parser(
        "config",
        help="Inspect or initialize the c-stack configuration file",
    )
    config_sub = config_parser.add_subparsers(dest="config_action")
    config_sub.add_parser("show", help="Show config file path and effective settings (default)")
    config_sub.add_parser("path", help="Print the resolved configuration file path")
    init_parser = config_sub.add_parser(
        "init",
        help="Create a commented starter config.toml at the resolved path",
    )
    init_parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite an existing config file",
    )

    return parser


def _resolve_loop_prompt(
    args: argparse.Namespace,
    *,
    env: Mapping[str, str],
    stdin_stream: TextIO,
) -> tuple[str, str | None, int | None]:
    """Return (rendered_prompt, template_stop_token, template_max_iterations)."""
    has_adhoc = bool(args.prompt is not None or args.prompt_file is not None or args.prompt_stdin)
    if has_adhoc and args.template is not None:
        raise PromptError(
            "cannot combine a template name with --prompt, --prompt-file, or --prompt-stdin"
        )
    if not has_adhoc and args.template is None:
        raise PromptError(
            "provide a template name (e.g. `c-stack loop beads-epic -v epic=...`) "
            "or use --prompt, --prompt-file, or --prompt-stdin"
        )

    variables = parse_var_assignments(args.var)

    if not has_adhoc:
        prompts_dir = (
            args.prompts_dir
            if args.prompts_dir is not None
            else default_prompts_dir(dict(env))
        )
        template = load_template(args.template, prompts_dir)
        rendered = render_variables(template.body, variables, strict=True)
        return rendered, template.stop_token, template.max_iterations

    if args.prompt is not None:
        raw_prompt = args.prompt
    elif args.prompt_file is not None:
        try:
            raw_prompt = args.prompt_file.read_text(encoding="utf-8")
        except OSError as exc:
            raise PromptError(f"failed to read prompt file {args.prompt_file}: {exc}") from exc
    else:
        raw_prompt = stdin_stream.read()

    if not raw_prompt.strip():
        raise PromptError("prompt is empty")

    if variables:
        raw_prompt = render_variables(raw_prompt, variables, strict=True)
    return raw_prompt, None, None


def _cmd_loop(
    args: argparse.Namespace,
    config: AppConfig,
    passthrough: tuple[str, ...],
    *,
    env: Mapping[str, str],
    stdin_stream: TextIO,
    stdout_stream: TextIO,
    stderr_stream: TextIO,
    cwd: Path,
) -> int:
    prompt, template_stop_token, template_max_iterations = _resolve_loop_prompt(
        args,
        env=env,
        stdin_stream=stdin_stream,
    )

    harness_name = args.harness or env.get("C_STACK_HARNESS") or config.harness
    if harness_name not in config.harnesses:
        available = ", ".join(sorted(config.harnesses))
        raise HarnessError(
            f"unknown harness {harness_name!r} (available: {available})"
        )
    harness = config.harnesses[harness_name]

    max_iterations = (
        args.max_iterations
        if args.max_iterations is not None
        else (
            template_max_iterations
            if template_max_iterations is not None
            else config.loop.max_iterations
        )
    )
    if max_iterations < 1:
        raise ConfigError("--max-iterations must be >= 1")

    stop_token = (
        args.stop_token
        if args.stop_token is not None
        else (
            template_stop_token
            if template_stop_token is not None
            else config.loop.stop_token
        )
    )
    if not stop_token:
        raise ConfigError("--stop-token must not be empty")

    auto = config.loop.auto if args.auto is None else args.auto
    sign_commits = (
        config.loop.sign_commits if args.sign_commits is None else args.sign_commits
    )
    model = args.model if args.model is not None else config.loop.model
    timeout_seconds = (
        config.loop.timeout_seconds if args.timeout is None else args.timeout
    )
    if timeout_seconds < 0:
        raise ConfigError("--timeout must be >= 0")

    extra_args = config.loop.harness_args + passthrough

    loop_cwd: Path | None = None
    worktree_note: str | None = None
    if args.worktree or args.worktree_name is not None or args.worktree_base is not None:
        name = args.worktree_name or default_worktree_name(
            args.template, parse_var_assignments(args.var)
        )
        plan = plan_worktree(name, cwd=cwd, base_ref=args.worktree_base or "HEAD")
        worktree_note = plan.describe()
        loop_cwd = plan.path
        if not args.dry_run:
            create_worktree(plan, cwd=cwd)
            verb = "reusing" if plan.action == "reuse" else "created"
            stderr_stream.write(
                f"[c-stack loop] {verb} worktree {plan.path} on branch {plan.branch}\n"
            )
            stderr_stream.flush()

    return run_loop(
        harness=harness,
        prompt=prompt,
        stop_token=stop_token,
        max_iterations=max_iterations,
        auto=auto,
        sign_commits=sign_commits,
        model=model,
        extra_args=extra_args,
        timeout_seconds=timeout_seconds,
        until_cmd=args.until_cmd,
        log_dir=args.log_dir,
        stream=args.stream,
        dry_run=args.dry_run,
        cwd=loop_cwd,
        worktree_note=worktree_note,
        base_env=env,
        stdout_stream=stdout_stream,
        stderr_stream=stderr_stream,
    )


def _cmd_prompts(
    args: argparse.Namespace,
    *,
    env: Mapping[str, str],
    stdout_stream: TextIO,
) -> int:
    prompts_dir = (
        args.prompts_dir
        if args.prompts_dir is not None
        else default_prompts_dir(dict(env))
    )
    action = args.prompts_action or "list"
    if action == "list":
        templates = list_templates(prompts_dir)
        if not templates:
            stdout_stream.write(f"No prompt templates found in {prompts_dir}\n")
            return EXIT_OK
        for tmpl in templates:
            vars_text = ", ".join(tmpl.variables) if tmpl.variables else "-"
            token_text = tmpl.stop_token or "(default)"
            desc = tmpl.description or "(no description)"
            stdout_stream.write(
                f"{tmpl.name}\tstop={token_text}\tvars={vars_text}\t{desc}\n"
            )
        return EXIT_OK

    if action == "show":
        tmpl = load_template(args.name, prompts_dir)
        variables = parse_var_assignments(args.var)
        body = (
            render_variables(tmpl.body, variables, strict=True)
            if variables
            else tmpl.body
        )
        stdout_stream.write(f"name:        {tmpl.name}\n")
        stdout_stream.write(f"path:        {tmpl.path}\n")
        if tmpl.description:
            stdout_stream.write(f"description: {tmpl.description}\n")
        if tmpl.stop_token:
            stdout_stream.write(f"stop_token:  {tmpl.stop_token}\n")
        if tmpl.max_iterations is not None:
            stdout_stream.write(f"max_iter:    {tmpl.max_iterations}\n")
        stdout_stream.write(
            f"variables:   {', '.join(tmpl.variables) if tmpl.variables else 'none'}\n"
        )
        stdout_stream.write("\n")
        stdout_stream.write(body)
        if not body.endswith("\n"):
            stdout_stream.write("\n")
        return EXIT_OK

    raise PromptError(f"unknown prompts action: {action!r}")


def _cmd_config(
    args: argparse.Namespace,
    config_path: Path,
    config: AppConfig,
    *,
    env: Mapping[str, str],
    stdout_stream: TextIO,
) -> int:
    action = args.config_action or "show"
    if action == "path":
        stdout_stream.write(f"{config_path}\n")
        return EXIT_OK

    if action == "init":
        if config_path.exists() and not args.force:
            raise ConfigError(
                f"config file already exists: {config_path} (pass --force to overwrite)"
            )
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(STARTER_CONFIG, encoding="utf-8")
        stdout_stream.write(f"created {config_path}\n")
        return EXIT_OK

    if action == "show":
        effective_harness = env.get("C_STACK_HARNESS") or config.harness
        status = "loaded" if config.source_path is not None else "not found (using defaults)"
        stdout_stream.write(f"config_file:    {config_path} ({status})\n")
        stdout_stream.write(f"harness:        {effective_harness}\n")
        stdout_stream.write(f"harnesses:      {', '.join(sorted(config.harnesses))}\n")
        stdout_stream.write(f"max_iterations: {config.loop.max_iterations}\n")
        stdout_stream.write(f"stop_token:     {config.loop.stop_token}\n")
        stdout_stream.write(f"auto:           {str(config.loop.auto).lower()}\n")
        stdout_stream.write(f"sign_commits:   {str(config.loop.sign_commits).lower()}\n")
        stdout_stream.write(f"timeout:        {config.loop.timeout_seconds}s\n")
        if config.loop.model:
            stdout_stream.write(f"model:          {config.loop.model}\n")
        return EXIT_OK

    raise ConfigError(f"unknown config action: {action!r}")


def main(
    argv: Sequence[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    stdin_stream: TextIO | None = None,
    stdout_stream: TextIO | None = None,
    stderr_stream: TextIO | None = None,
    cwd: Path | None = None,
) -> int:
    """CLI entry point returning an integer exit code."""
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    run_env = os.environ if env is None else env
    in_stream = sys.stdin if stdin_stream is None else stdin_stream
    out_stream = sys.stdout if stdout_stream is None else stdout_stream
    err_stream = sys.stderr if stderr_stream is None else stderr_stream

    cli_argv, passthrough = _split_passthrough(raw_argv)
    parser = _build_parser()
    try:
        args = parser.parse_args(cli_argv)
    except SystemExit as exc:
        code = exc.code
        return int(code) if isinstance(code, int) else EXIT_ERROR

    if passthrough and args.command != "loop":
        err_stream.write(
            f"c-stack: error: '--' passthrough arguments are only supported by 'loop'\n"
        )
        return EXIT_USAGE

    config_path = (
        args.config.expanduser()
        if args.config is not None
        else default_config_path(dict(run_env))
    )

    try:
        if args.command == "config" and args.config_action in ("path", "init"):
            config = AppConfig(source_path=config_path if config_path.exists() else None)
        else:
            config = load_config(
                config_path,
                env=dict(run_env),
                require_exists=args.config is not None,
            )

        if args.command == "loop":
            return _cmd_loop(
                args,
                config,
                passthrough,
                env=run_env,
                stdin_stream=in_stream,
                stdout_stream=out_stream,
                stderr_stream=err_stream,
                cwd=Path.cwd() if cwd is None else cwd,
            )
        if args.command == "prompts":
            return _cmd_prompts(args, env=run_env, stdout_stream=out_stream)
        if args.command == "config":
            return _cmd_config(
                args,
                config_path,
                config,
                env=run_env,
                stdout_stream=out_stream,
            )
        err_stream.write(f"c-stack: error: unknown command {args.command!r}\n")
        return EXIT_USAGE
    except (ConfigError, PromptError, HarnessError, WorktreeError) as exc:
        err_stream.write(f"c-stack: error: {exc}\n")
        return EXIT_USAGE
