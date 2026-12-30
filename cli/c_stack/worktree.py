"""Optional Git worktree isolation for `c-stack loop`."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Mapping, TextIO

from .repo_config import RepoConfigError, load_repo_config
from .shell import run_shell

STATE_DIR_NAME = ".c-stack"
WORKTREES_DIR_NAME = "worktrees"
BRANCH_PREFIX = "c-stack/"
IGNORE_RULE = f"/{STATE_DIR_NAME}/"

_SLUG_INVALID = re.compile(r"[^a-z0-9]+")
_MAX_SLUG_LENGTH = 64


class WorktreeError(RuntimeError):
    """Raised when a loop worktree cannot be planned or created."""


@dataclass(frozen=True)
class WorktreePlan:
    main_checkout: Path
    path: Path
    branch: str
    base_ref: str
    # "create": new branch from base_ref; "checkout": existing branch;
    # "reuse": worktree already registered at path on branch.
    action: str

    def describe(self) -> str:
        if self.action == "reuse":
            detail = "reuse existing worktree"
        elif self.action == "checkout":
            detail = "check out existing branch"
        else:
            detail = f"create branch from {self.base_ref}"
        return f"{self.path} (branch {self.branch}, {detail})"


def slugify(text: str) -> str:
    """Return a lowercase kebab-case directory and branch name component."""
    slug = _SLUG_INVALID.sub("-", text.lower()).strip("-")
    return slug[:_MAX_SLUG_LENGTH].rstrip("-")


def default_worktree_name(
    template: str | None,
    variables: Mapping[str, str],
    *,
    now: datetime | None = None,
) -> str:
    """Derive a stable name from the template and its variables, else a timestamp.

    Template runs reuse the same worktree when rerun with the same variables,
    so an interrupted loop can resume where it stopped.
    """
    if template is not None:
        parts = [template, *(variables[key] for key in sorted(variables))]
        slug = slugify("-".join(parts))
        if slug:
            return slug
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    return f"loop-{stamp}"


def _git(
    args: list[str],
    cwd: Path,
    *,
    check: bool = True,
    env: Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(
            ["git", "-C", str(cwd), *args],
            stdin=subprocess.DEVNULL,
            env=dict(env) if env is not None else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError as exc:
        raise WorktreeError("git command not found") from exc
    if check and result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or f"exit {result.returncode}"
        raise WorktreeError(f"git {' '.join(args)} failed: {detail}")
    return result


def _list_worktrees(cwd: Path) -> list[dict[str, str]]:
    output = _git(["worktree", "list", "--porcelain"], cwd).stdout
    entries: list[dict[str, str]] = []
    current: dict[str, str] = {}
    for line in output.splitlines():
        if not line:
            if current:
                entries.append(current)
                current = {}
            continue
        key, _, value = line.partition(" ")
        current[key] = value
    if current:
        entries.append(current)
    return entries


def plan_worktree(name: str, *, cwd: Path, base_ref: str = "HEAD") -> WorktreePlan:
    """Resolve where and how the loop worktree should be created, without writing."""
    slug = slugify(name)
    if not slug:
        raise WorktreeError(f"worktree name {name!r} has no usable characters")

    entries = _list_worktrees(cwd)
    if not entries or "worktree" not in entries[0]:
        raise WorktreeError(f"no Git worktrees found for {cwd}")
    if "bare" in entries[0]:
        raise WorktreeError(
            "repository is bare; run c-stack loop --worktree from a non-bare checkout"
        )
    # The first entry is always the main checkout, even when cwd is a linked
    # worktree, so loop worktrees never nest inside other worktrees.
    main_checkout = Path(entries[0]["worktree"])
    path = main_checkout / STATE_DIR_NAME / WORKTREES_DIR_NAME / slug
    branch = f"{BRANCH_PREFIX}{slug}"

    for entry in entries:
        if Path(entry.get("worktree", "")) != path:
            continue
        registered = entry.get("branch", "").removeprefix("refs/heads/")
        if registered != branch:
            shown = registered or "detached HEAD"
            raise WorktreeError(
                f"worktree {path} is on {shown}, expected {branch}; "
                "choose another --worktree-name"
            )
        if not path.is_dir():
            raise WorktreeError(
                f"worktree {path} is registered but missing; run `git worktree prune`"
            )
        return WorktreePlan(main_checkout, path, branch, base_ref, "reuse")

    if path.exists():
        raise WorktreeError(
            f"{path} exists but is not a registered worktree; remove it or "
            "choose another --worktree-name"
        )

    branch_exists = (
        _git(
            ["show-ref", "--verify", "--quiet", f"refs/heads/{branch}"],
            main_checkout,
            check=False,
        ).returncode
        == 0
    )
    if branch_exists:
        return WorktreePlan(main_checkout, path, branch, base_ref, "checkout")

    if _git(["rev-parse", "--verify", "--quiet", f"{base_ref}^{{commit}}"], cwd, check=False).returncode != 0:
        raise WorktreeError(f"base ref {base_ref!r} does not resolve to a commit")
    return WorktreePlan(main_checkout, path, branch, base_ref, "create")


def ensure_ignored(main_checkout: Path) -> None:
    """Ignore the c-stack state directory via the local exclude file if needed."""
    probe = f"{STATE_DIR_NAME}/{WORKTREES_DIR_NAME}/"
    if _git(["check-ignore", "-q", probe], main_checkout, check=False).returncode == 0:
        return
    exclude = Path(_git(["rev-parse", "--git-path", "info/exclude"], main_checkout).stdout.strip())
    if not exclude.is_absolute():
        exclude = main_checkout / exclude
    exclude.parent.mkdir(parents=True, exist_ok=True)
    existing = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
    prefix = "" if not existing or existing.endswith("\n") else "\n"
    with exclude.open("a", encoding="utf-8") as handle:
        handle.write(f"{prefix}{IGNORE_RULE}\n")


def create_worktree(
    plan: WorktreePlan,
    *,
    cwd: Path,
    run_setup: bool = False,
    env: Mapping[str, str] | None = None,
    out: TextIO | None = None,
) -> Path:
    """Create (or reuse) the planned worktree and return its path.

    With run_setup, a newly added worktree runs the `[worktree] setup_cmd` from
    its own `.c-stack.toml`, streaming output to out. If setup fails, the
    worktree is removed again (and the branch, when this call created it).
    """
    if plan.action == "reuse":
        return plan.path
    ensure_ignored(plan.main_checkout)
    plan.path.parent.mkdir(parents=True, exist_ok=True)
    if plan.action == "checkout":
        _git(["worktree", "add", str(plan.path), plan.branch], plan.main_checkout)
    else:
        # Resolve base_ref from cwd so `HEAD` means the caller's checkout.
        commit = _git(["rev-parse", "--verify", f"{plan.base_ref}^{{commit}}"], cwd).stdout.strip()
        _git(["worktree", "add", "-b", plan.branch, str(plan.path), commit], plan.main_checkout)
    if run_setup:
        try:
            _run_setup(plan, env=os.environ if env is None else env, out=out or sys.stderr)
        except RepoConfigError as exc:
            _remove_new_worktree(plan)
            raise WorktreeError(f"{exc}; removed new worktree {plan.path}") from exc
        except BaseException:  # includes Ctrl-C during setup
            _remove_new_worktree(plan)
            raise
    return plan.path


def _run_setup(plan: WorktreePlan, *, env: Mapping[str, str], out: TextIO) -> None:
    setup_cmd = load_repo_config(plan.path).setup_cmd
    if not setup_cmd:
        return
    out.write(f"[c-stack] worktree setup: {setup_cmd}\n")
    out.flush()
    returncode, _ = run_shell(setup_cmd, plan.path, env, out)
    if returncode != 0:
        raise WorktreeError(
            f"worktree setup command failed (exit {returncode}): {setup_cmd}; "
            f"removed new worktree {plan.path}"
        )


def _remove_new_worktree(plan: WorktreePlan) -> None:
    """Undo create_worktree for a worktree whose setup failed."""
    _git(["worktree", "remove", "--force", str(plan.path)], plan.main_checkout, check=False)
    if plan.action == "create":
        _git(["branch", "-D", plan.branch], plan.main_checkout, check=False)
