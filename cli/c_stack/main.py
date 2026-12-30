"""Top-level command-line interface for `c-stack`."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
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
from .harnesses import HarnessError, HarnessSpec, build_subprocess_env
from .land import (
    FIX_TEMPLATE,
    RESOLVE_TEMPLATE,
    AgentRunner,
    LandError,
    LandSettings,
    describe_land,
    land_branch,
    land_env,
    resolve_target,
)
from .loop import (
    EXIT_ERROR,
    EXIT_INTERRUPTED,
    EXIT_LAND_FAILED,
    EXIT_OK,
    EXIT_USAGE,
    run_loop,
)
from .prompts import (
    PromptError,
    default_prompts_dir,
    list_templates,
    load_template,
    parse_var_assignments,
    render_variables,
)
from .repo_config import (
    REPO_CONFIG_NAME,
    RepoConfig,
    init_repo_config,
    load_repo_config_for,
)
from .worktree import (
    BRANCH_PREFIX,
    WorktreeError,
    WorktreePlan,
    create_worktree,
    default_worktree_name,
    plan_worktree,
)


def _split_passthrough(argv: Sequence[str]) -> tuple[list[str], tuple[str, ...]]:
    """Split CLI arguments from trailing harness passthrough args after `--`."""
    items = list(argv)
    if "--" in items:
        idx = items.index("--")
        return items[:idx], tuple(items[idx + 1 :])
    return items, ()


def _add_agent_options(parser: argparse.ArgumentParser) -> None:
    """Options selecting and configuring the agent harness."""
    parser.add_argument(
        "-H",
        "--harness",
        default=None,
        help="Agent harness to run (default from config or agy)",
    )
    parser.add_argument(
        "--auto",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Pass the harness's safe auto permission flag (default: true; never uses --yolo)",
    )
    parser.add_argument(
        "--sign-commits",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Allow Git commit signing inside the loop (default: false)",
    )
    parser.add_argument(
        "-m",
        "--model",
        default=None,
        help="Model name forwarded to the harness",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=None,
        metavar="SECONDS",
        help="Per-iteration timeout in seconds (0 disables timeout)",
    )
    parser.add_argument(
        "--prompts-dir",
        type=Path,
        default=None,
        help="Override the prompt templates directory",
    )
    parser.add_argument(
        "--stream",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Stream live tool calls and text deltas when supported by the harness (default: true)",
    )


def _add_land_options(parser: argparse.ArgumentParser) -> None:
    """Options controlling how a branch is landed (defaults from [land] config)."""
    parser.add_argument(
        "--into",
        default=None,
        metavar="BRANCH",
        help="Target branch to land into (default: config, remote HEAD, or main)",
    )
    parser.add_argument(
        "--remote",
        default=None,
        metavar="NAME",
        help="Remote to fetch from and push to (default: config or origin)",
    )
    parser.add_argument(
        "--push",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Fetch the target first and push the result (default: true)",
    )
    check_group = parser.add_mutually_exclusive_group()
    check_group.add_argument(
        "--check",
        default=None,
        metavar="CMD",
        help=(
            "Shell command run in the worktree after merging (default: [land] check_cmd "
            "in the repository's .c-stack.toml, else `just test` if the justfile has a "
            "test recipe, else no check)"
        ),
    )
    check_group.add_argument(
        "--no-check",
        action="store_true",
        help="Land without running a check command",
    )
    parser.add_argument(
        "--cleanup",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Remove the worktree and branch after landing (default: true)",
    )
    parser.add_argument(
        "--fix-attempts",
        type=int,
        default=None,
        metavar="N",
        help="Agent attempts to fix a failing check (default: config or 2)",
    )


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
    _add_agent_options(loop_parser)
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
        "--land",
        "--merge",
        dest="land",
        action="store_true",
        help=(
            "After the stop token matches, land the worktree branch into the target "
            "branch (see `c-stack land`); implies --worktree"
        ),
    )
    _add_land_options(loop_parser)
    loop_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print resolved harness command, settings, and rendered prompt without running",
    )

    # --- land ---
    land_parser = subparsers.add_parser(
        "land",
        help="Merge a finished loop worktree branch into the target branch, push, and clean up",
        description=(
            "Merge branch c-stack/NAME into the latest target branch as one --no-ff merge "
            "commit, run the check command, push, fast-forward the local target branch, "
            "and remove the worktree and branch. Agents run only to resolve conflicts or "
            "fix a failing check."
        ),
    )
    land_parser.add_argument(
        "name",
        help=(
            "Worktree name or branch (c-stack/NAME); with -v, a template name whose "
            "variables derive the name like `c-stack loop`"
        ),
    )
    land_parser.add_argument(
        "-v",
        "--var",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="Template variables used to derive the worktree name (repeatable)",
    )
    _add_agent_options(land_parser)
    _add_land_options(land_parser)
    land_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print what would be landed without changing anything",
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

    # --- init ---
    repo_init_parser = subparsers.add_parser(
        "init",
        help="Create a starter .c-stack.toml at the current repository's root",
    )
    repo_init_parser.add_argument(
        "--check",
        default=None,
        metavar="CMD",
        help=(
            "Check command for landing (default: `just test` if the root justfile "
            "has a test recipe, else left commented out)"
        ),
    )
    repo_init_parser.add_argument(
        "--harness",
        default=None,
        metavar="NAME",
        help="Agent harness for this repository (default: left commented out)",
    )
    repo_init_parser.add_argument(
        "--model",
        default=None,
        help="Model for --harness in this repository (requires --harness)",
    )
    repo_init_parser.add_argument(
        "--setup",
        default=None,
        metavar="CMD",
        help="Shell command run once in each new loop worktree, e.g. 'uv sync'",
    )
    repo_init_parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite an existing .c-stack.toml",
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

    agent = _resolve_agent(
        args, config, passthrough, env=env, repo=load_repo_config_for(cwd)
    )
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

    loop_cwd: Path | None = None
    worktree_note: str | None = None
    land_note: str | None = None
    plan: WorktreePlan | None = None
    land_settings: LandSettings | None = None
    if (
        args.land
        or args.worktree
        or args.worktree_name is not None
        or args.worktree_base is not None
    ):
        name = args.worktree_name or default_worktree_name(
            args.template, parse_var_assignments(args.var)
        )
        plan = plan_worktree(name, cwd=cwd, base_ref=args.worktree_base or "HEAD")
        worktree_note = plan.describe()
        loop_cwd = plan.path
        if args.land:
            land_settings = _resolve_land_settings(args, config)
            land_note = describe_land(
                plan, land_settings, resolve_target(plan.main_checkout, land_settings)
            )
            # Fail before the loop starts if the land prompts are unusable.
            land_runner = _make_land_agent(
                agent, args, env=env, stdout_stream=stdout_stream, stderr_stream=stderr_stream
            )
        if not args.dry_run:
            create_worktree(plan, cwd=cwd, run_setup=True, env=env, out=stderr_stream)
            verb = "reusing" if plan.action == "reuse" else "created"
            stderr_stream.write(
                f"[c-stack loop] {verb} worktree {plan.path} on branch {plan.branch}\n"
            )
            stderr_stream.flush()

    code = run_loop(
        harness=agent.harness,
        prompt=prompt,
        stop_token=stop_token,
        max_iterations=max_iterations,
        auto=agent.auto,
        sign_commits=agent.sign_commits,
        model=agent.model,
        extra_args=agent.extra_args,
        timeout_seconds=agent.timeout_seconds,
        until_cmd=args.until_cmd,
        log_dir=args.log_dir,
        stream=args.stream,
        dry_run=args.dry_run,
        cwd=loop_cwd,
        worktree_note=worktree_note,
        land_note=land_note,
        base_env=env,
        stdout_stream=stdout_stream,
        stderr_stream=stderr_stream,
    )
    if land_settings is None or plan is None or args.dry_run:
        return code
    if code != EXIT_OK:
        stderr_stream.write(
            f"[c-stack land] loop did not finish (exit {code}); not landing {plan.branch}\n"
        )
        stderr_stream.flush()
        return code
    # Re-plan: the worktree now exists, so this resolves to "reuse".
    plan = plan_worktree(plan.path.name, cwd=cwd)
    return _run_land(
        plan,
        land_settings,
        land_runner,
        env=env,
        sign_commits=agent.sign_commits,
        stdout_stream=stdout_stream,
        stderr_stream=stderr_stream,
    )


@dataclass(frozen=True)
class _AgentOptions:
    harness: HarnessSpec
    auto: bool
    sign_commits: bool
    model: str | None
    timeout_seconds: int
    extra_args: tuple[str, ...]


def _resolve_agent(
    args: argparse.Namespace,
    config: AppConfig,
    passthrough: tuple[str, ...],
    *,
    env: Mapping[str, str],
    repo: RepoConfig,
) -> _AgentOptions:
    harness_name, source = _effective_harness(args.harness, env, config, repo)
    if harness_name not in config.harnesses:
        available = ", ".join(sorted(config.harnesses))
        raise HarnessError(
            f"unknown harness {harness_name!r} from {source} (available: {available})"
        )
    timeout_seconds = (
        config.loop.timeout_seconds if args.timeout is None else args.timeout
    )
    if timeout_seconds < 0:
        raise ConfigError("--timeout must be >= 0")
    return _AgentOptions(
        harness=config.harnesses[harness_name],
        auto=config.loop.auto if args.auto is None else args.auto,
        sign_commits=(
            config.loop.sign_commits if args.sign_commits is None else args.sign_commits
        ),
        model=_effective_model(args.model, harness_name, config, repo),
        timeout_seconds=timeout_seconds,
        extra_args=config.loop.harness_args + passthrough,
    )


def _effective_harness(
    flag: str | None, env: Mapping[str, str], config: AppConfig, repo: RepoConfig
) -> tuple[str, str]:
    """Return (harness, source): flag, $C_STACK_HARNESS, repo, user config."""
    if flag:
        return flag, "--harness"
    if env.get("C_STACK_HARNESS"):
        return env["C_STACK_HARNESS"], "$C_STACK_HARNESS"
    if repo.harness:
        return repo.harness, str(repo.path)
    if config.source_path is not None:
        return config.harness, str(config.source_path)
    return config.harness, "built-in default"


def _effective_model(
    flag: str | None, harness: str, config: AppConfig, repo: RepoConfig
) -> str | None:
    """--model, else the repo model when its harness runs, else the user model.

    A model name belongs to a harness: when the repository picks a harness the
    user config does not use, the user's model is not passed to it.
    """
    if flag is not None:
        return flag
    if repo.harness is not None and harness == repo.harness:
        if repo.model is not None:
            return repo.model
        return config.loop.model if config.harness == harness else None
    return config.loop.model


def _resolve_land_settings(args: argparse.Namespace, config: AppConfig) -> LandSettings:
    land = config.land
    fix_attempts = land.fix_attempts if args.fix_attempts is None else args.fix_attempts
    if fix_attempts < 0:
        raise ConfigError("--fix-attempts must be >= 0")
    return LandSettings(
        target=args.into or land.branch,
        remote=args.remote or land.remote,
        push=land.push if args.push is None else args.push,
        check=not args.no_check,
        check_cmd=(args.check or "").strip() or None,
        cleanup=land.cleanup if args.cleanup is None else args.cleanup,
        fix_attempts=fix_attempts,
    )


def _make_land_agent(
    agent: _AgentOptions,
    args: argparse.Namespace,
    *,
    env: Mapping[str, str],
    stdout_stream: TextIO,
    stderr_stream: TextIO,
) -> AgentRunner:
    prompts_dir = (
        args.prompts_dir if args.prompts_dir is not None else default_prompts_dir(dict(env))
    )
    templates = {name: load_template(name, prompts_dir) for name in (RESOLVE_TEMPLATE, FIX_TEMPLATE)}

    def run(template_name: str, variables: dict[str, str], cwd: Path) -> bool:
        template = templates[template_name]
        code = run_loop(
            harness=agent.harness,
            prompt=render_variables(template.body, variables, strict=True),
            stop_token=template.stop_token or "LOOP_DONE",
            max_iterations=1,
            auto=agent.auto,
            sign_commits=agent.sign_commits,
            model=agent.model,
            extra_args=agent.extra_args,
            timeout_seconds=agent.timeout_seconds,
            stream=args.stream,
            cwd=cwd,
            base_env=land_env(env),
            stdout_stream=stdout_stream,
            stderr_stream=stderr_stream,
        )
        if code == EXIT_INTERRUPTED:
            raise KeyboardInterrupt
        return code == EXIT_OK

    return run


def _run_land(
    plan: WorktreePlan,
    settings: LandSettings,
    runner: AgentRunner,
    *,
    env: Mapping[str, str],
    sign_commits: bool,
    stdout_stream: TextIO,
    stderr_stream: TextIO,
) -> int:
    target = resolve_target(plan.main_checkout, settings)
    try:
        land_branch(
            plan,
            settings,
            target,
            run_agent=runner,
            env=build_subprocess_env(env, sign_commits=sign_commits),
            out=stdout_stream,
            err=stderr_stream,
        )
    except LandError as exc:
        stderr_stream.write(
            f"[c-stack land] could not land {plan.branch}: {exc}\n"
            f"[c-stack land] the branch is unchanged; fix the problem and run "
            f"`c-stack land {plan.path.name}`\n"
        )
        stderr_stream.flush()
        return EXIT_LAND_FAILED
    except KeyboardInterrupt:
        stderr_stream.write("\n[c-stack land] interrupted.\n")
        stderr_stream.flush()
        return EXIT_INTERRUPTED
    stderr_stream.write(f"[c-stack land] landed {plan.branch} into {target}\n")
    stderr_stream.flush()
    return EXIT_OK


def _cmd_land(
    args: argparse.Namespace,
    config: AppConfig,
    passthrough: tuple[str, ...],
    *,
    env: Mapping[str, str],
    stdout_stream: TextIO,
    stderr_stream: TextIO,
    cwd: Path,
) -> int:
    name = args.name.removeprefix(BRANCH_PREFIX)
    if args.var:
        name = default_worktree_name(name, parse_var_assignments(args.var))
    plan = plan_worktree(name, cwd=cwd)
    if plan.action == "create":
        raise WorktreeError(f"branch {plan.branch} does not exist; nothing to land")
    settings = _resolve_land_settings(args, config)
    agent = _resolve_agent(
        args, config, passthrough, env=env, repo=load_repo_config_for(cwd)
    )
    if args.dry_run:
        target = resolve_target(plan.main_checkout, settings)
        stdout_stream.write(f"worktree:       {plan.describe()}\n")
        stdout_stream.write(f"land:           {describe_land(plan, settings, target)}\n")
        stdout_stream.write(f"harness:        {agent.harness.name}\n")
        return EXIT_OK
    runner = _make_land_agent(
        agent, args, env=env, stdout_stream=stdout_stream, stderr_stream=stderr_stream
    )
    return _run_land(
        plan,
        settings,
        runner,
        env=env,
        sign_commits=agent.sign_commits,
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


def _cmd_init(args: argparse.Namespace, *, stdout_stream: TextIO, cwd: Path) -> int:
    path, repo = init_repo_config(
        cwd,
        harness=args.harness,
        model=args.model,
        setup_cmd=args.setup,
        check_cmd=args.check,
        force=args.force,
    )
    stdout_stream.write(f"created {path}\n")
    _write_repo_settings(repo, stdout_stream)
    return EXIT_OK


def _write_repo_settings(repo: RepoConfig, out: TextIO) -> None:
    def shown(value: str | None) -> str:
        if value is None:
            return "(not set)"
        return value or "(disabled)"

    out.write(f"repo.harness:   {shown(repo.harness)}\n")
    out.write(f"repo.model:     {shown(repo.model)}\n")
    out.write(f"repo.setup:     {shown(repo.setup_cmd)}\n")
    out.write(f"repo.check:     {shown(repo.check_cmd)}\n")


def _cmd_config(
    args: argparse.Namespace,
    config_path: Path,
    config: AppConfig,
    *,
    env: Mapping[str, str],
    stdout_stream: TextIO,
    cwd: Path,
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
        repo = load_repo_config_for(cwd)
        effective_harness, harness_source = _effective_harness(None, env, config, repo)
        status = "loaded" if config.source_path is not None else "not found (using defaults)"
        stdout_stream.write(f"config_file:    {config_path} ({status})\n")
        stdout_stream.write(
            f"repo_config:    {repo.path or f'no {REPO_CONFIG_NAME} in this repository'}\n"
        )
        stdout_stream.write(f"harness:        {effective_harness} (from {harness_source})\n")
        stdout_stream.write(f"harnesses:      {', '.join(sorted(config.harnesses))}\n")
        stdout_stream.write(f"max_iterations: {config.loop.max_iterations}\n")
        stdout_stream.write(f"stop_token:     {config.loop.stop_token}\n")
        stdout_stream.write(f"auto:           {str(config.loop.auto).lower()}\n")
        stdout_stream.write(f"sign_commits:   {str(config.loop.sign_commits).lower()}\n")
        stdout_stream.write(f"timeout:        {config.loop.timeout_seconds}s\n")
        model = _effective_model(None, effective_harness, config, repo)
        if model:
            stdout_stream.write(f"model:          {model}\n")
        land = config.land
        stdout_stream.write(f"land.target:    {land.branch or '(remote HEAD, else main)'}\n")
        stdout_stream.write(f"land.remote:    {land.remote}\n")
        stdout_stream.write(f"land.push:      {str(land.push).lower()}\n")
        stdout_stream.write(f"land.cleanup:   {str(land.cleanup).lower()}\n")
        stdout_stream.write(f"land.fix_attempts: {land.fix_attempts}\n")
        if repo.setup_cmd is not None:
            stdout_stream.write(f"worktree.setup: {repo.setup_cmd or '(disabled)'}\n")
        if repo.check_cmd is not None:
            stdout_stream.write(f"land.check:     {repo.check_cmd or '(disabled)'}\n")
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

    if passthrough and args.command not in ("loop", "land"):
        err_stream.write(
            "c-stack: error: '--' passthrough arguments are only supported by 'loop' and 'land'\n"
        )
        return EXIT_USAGE

    config_path = (
        args.config.expanduser()
        if args.config is not None
        else default_config_path(dict(run_env))
    )

    try:
        if args.command == "init" or (
            args.command == "config" and args.config_action in ("path", "init")
        ):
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
        if args.command == "land":
            return _cmd_land(
                args,
                config,
                passthrough,
                env=run_env,
                stdout_stream=out_stream,
                stderr_stream=err_stream,
                cwd=Path.cwd() if cwd is None else cwd,
            )
        if args.command == "init":
            return _cmd_init(
                args,
                stdout_stream=out_stream,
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
                cwd=Path.cwd() if cwd is None else cwd,
            )
        err_stream.write(f"c-stack: error: unknown command {args.command!r}\n")
        return EXIT_USAGE
    except (ConfigError, PromptError, HarnessError, WorktreeError) as exc:
        err_stream.write(f"c-stack: error: {exc}\n")
        return EXIT_USAGE
