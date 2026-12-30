"""Merge a finished loop branch into its target branch for `c-stack land`.

Landing runs entirely inside the loop's worktree while holding a repository-wide
lock: it builds a single `--no-ff` merge commit on top of the latest target,
runs the check command, pushes, fast-forwards the local target branch, and
removes the worktree and branch. Agents are started only to resolve merge
conflicts or fix a failing check. See ADR-0007.
"""

from __future__ import annotations

import collections
import contextlib
from dataclasses import dataclass
import fcntl
import json
from pathlib import Path
import subprocess
import tomllib
from typing import Callable, Iterator, Mapping, TextIO

from .loop import _stop_process_group
from .worktree import (
    WorktreeError,
    WorktreePlan,
    _git,
    _list_worktrees,
    create_worktree,
)

LOCK_NAME = "c-stack-land.lock"
RESOLVE_TEMPLATE = "land-resolve"
FIX_TEMPLATE = "land-fix"
PUSH_ATTEMPTS = 3
OUTPUT_TAIL_LINES = 200
REPO_CONFIG_NAME = ".c-stack.toml"
_REPO_LAND_KEYS = frozenset({"check_cmd"})
_JUSTFILE_NAMES = ("justfile", "Justfile", ".justfile")
EXIT_COMMAND_NOT_FOUND = 127

# (template name, template variables, working directory) -> agent reported success
AgentRunner = Callable[[str, dict[str, str], Path], bool]


class LandError(RuntimeError):
    """Raised when a branch cannot be landed; the branch itself is left intact."""


@dataclass(frozen=True)
class LandSettings:
    target: str | None = None
    remote: str = "origin"
    push: bool = True
    check: bool = True  # False: --no-check
    check_cmd: str | None = None  # --check; None: from the repository
    cleanup: bool = True
    fix_attempts: int = 2


def land_env(env: Mapping[str, str]) -> dict[str, str]:
    """Return env for unattended Git and agents: never open an editor."""
    result = dict(env)
    result["GIT_EDITOR"] = "true"
    result["GIT_MERGE_AUTOEDIT"] = "no"
    return result


def resolve_target(main_checkout: Path, settings: LandSettings) -> str:
    """Return the branch to land into: explicit, remote HEAD, or `main`."""
    if settings.target:
        return settings.target
    if settings.push:
        result = _git(
            ["symbolic-ref", "--quiet", "--short", f"refs/remotes/{settings.remote}/HEAD"],
            main_checkout,
            check=False,
        )
        prefix = f"{settings.remote}/"
        name = result.stdout.strip()
        if result.returncode == 0 and name.startswith(prefix):
            return name[len(prefix) :]
    return "main"


def _repo_check_cmd(root: Path) -> tuple[bool, str | None]:
    """Return (found, check_cmd) from the repository's `.c-stack.toml`."""
    path = root / REPO_CONFIG_NAME
    if not path.is_file():
        return False, None
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise LandError(f"failed to read {path}: {exc}") from exc
    land = data.get("land", {})
    if not isinstance(land, dict):
        raise LandError(f"{path}: [land] must be a table")
    unknown = set(land) - _REPO_LAND_KEYS
    if unknown:
        raise LandError(f"{path}: unknown keys in [land]: {', '.join(sorted(unknown))}")
    if "check_cmd" not in land:
        return False, None
    value = land["check_cmd"]
    if not isinstance(value, str):
        raise LandError(f"{path}: land.check_cmd must be a string")
    return True, value.strip() or None


def render_repo_config(check_cmd: str | None) -> str:
    """Return starter `.c-stack.toml` text; check_cmd None leaves it commented."""
    if check_cmd is None:
        check_line = (
            "# check_cmd = \"just test\"   # unset: `just test` if the justfile has a\n"
            "#                             # test recipe, else land without a check"
        )
    else:
        # A JSON string is a valid TOML basic string.
        check_line = f"check_cmd = {json.dumps(check_cmd)}"
    return (
        "# c-stack repository configuration (commit this file)\n"
        "#\n"
        "# Per-user defaults belong in ~/.config/c-stack/config.toml instead.\n"
        "\n"
        "[land]\n"
        "# Shell command run in the worktree after merging, before pushing.\n"
        "# An empty string disables the check for this repository.\n"
        f"{check_line}\n"
    )


def init_repo_config(
    cwd: Path, *, check_cmd: str | None = None, force: bool = False
) -> tuple[Path, str | None]:
    """Write a starter `.c-stack.toml` at the repository root of cwd.

    Without check_cmd, uses `just test` when the root justfile has a `test`
    recipe. Returns (path written, check command written or None).
    """
    root = Path(_git(["rev-parse", "--show-toplevel"], cwd).stdout.strip())
    path = root / REPO_CONFIG_NAME
    if path.exists() and not force:
        raise LandError(f"{path} already exists (pass --force to overwrite)")
    if check_cmd is None and _has_just_test(root):
        check_cmd = "just test"
    path.write_text(render_repo_config(check_cmd), encoding="utf-8")
    return path, check_cmd


def _has_just_test(root: Path) -> bool:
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


def resolve_check(root: Path, settings: LandSettings) -> tuple[str | None, str]:
    """Return (check command or None, where it came from) for the tree at root.

    Precedence: --no-check, --check, `.c-stack.toml` `[land] check_cmd`, a
    `test` recipe in root's own justfile, else no check.
    """
    if not settings.check:
        return None, "--no-check"
    if settings.check_cmd:
        return settings.check_cmd, "--check"
    found, check_cmd = _repo_check_cmd(root)
    if found:
        return check_cmd, REPO_CONFIG_NAME
    if _has_just_test(root):
        return "just test", "justfile test recipe"
    return None, f"no {REPO_CONFIG_NAME} check_cmd or justfile test recipe"


def describe_land(plan: WorktreePlan, settings: LandSettings, target: str) -> str:
    where = f"{settings.remote}/{target} (push)" if settings.push else f"{target} (local only)"
    root = plan.path if plan.path.is_dir() else plan.main_checkout
    try:
        check_cmd, source = resolve_check(root, settings)
        check = f"{check_cmd} ({source})" if check_cmd else f"none ({source})"
    except LandError as exc:
        check = f"error: {exc}"
    cleanup = "remove worktree and branch" if settings.cleanup else "keep worktree and branch"
    return (
        f"{plan.branch} -> {where}, check: {check}, "
        f"fix attempts: {settings.fix_attempts}, then {cleanup}"
    )


def _log(err: TextIO, message: str) -> None:
    err.write(f"[c-stack land] {message}\n")
    err.flush()


def _rev(ref: str, cwd: Path) -> str | None:
    result = _git(["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], cwd, check=False)
    return result.stdout.strip() if result.returncode == 0 else None


def _is_ancestor(ancestor: str, descendant: str, cwd: Path) -> bool:
    return (
        _git(["merge-base", "--is-ancestor", ancestor, descendant], cwd, check=False).returncode
        == 0
    )


def _tracked_changes(worktree: Path) -> str:
    return _git(["status", "--porcelain", "--untracked-files=no"], worktree).stdout.strip()


def _merge_in_progress(worktree: Path) -> bool:
    return _rev("MERGE_HEAD", worktree) is not None


@contextlib.contextmanager
def _land_lock(main_checkout: Path, err: TextIO) -> Iterator[None]:
    """Serialize landings across all loops sharing this repository."""
    common = Path(_git(["rev-parse", "--git-common-dir"], main_checkout).stdout.strip())
    if not common.is_absolute():
        common = main_checkout / common
    with (common / LOCK_NAME).open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            _log(err, "another landing is in progress; waiting for it to finish")
            fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _run_check(
    check_cmd: str,
    worktree: Path,
    env: Mapping[str, str],
    out: TextIO,
) -> tuple[int, str]:
    """Run the check command, streaming its output and keeping the tail."""
    proc = subprocess.Popen(
        check_cmd,
        shell=True,
        cwd=str(worktree),
        env=dict(env),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        start_new_session=True,
    )
    tail: collections.deque[str] = collections.deque(maxlen=OUTPUT_TAIL_LINES)
    assert proc.stdout is not None
    try:
        with proc.stdout:
            for line in proc.stdout:
                out.write(line)
                out.flush()
                tail.append(line)
        returncode = proc.wait()
    except KeyboardInterrupt:
        _stop_process_group(proc)
        raise
    return returncode, "".join(tail)


class _Lander:
    def __init__(
        self,
        plan: WorktreePlan,
        settings: LandSettings,
        target: str,
        *,
        run_agent: AgentRunner,
        env: Mapping[str, str],
        out: TextIO,
        err: TextIO,
    ) -> None:
        self.plan = plan
        self.settings = settings
        self.target = target
        self.run_agent = run_agent
        self.env = land_env(env)
        self.out = out
        self.err = err
        self.worktree = plan.path
        self.main = plan.main_checkout

    def git(
        self, args: list[str], *, cwd: Path | None = None, check: bool = True
    ) -> subprocess.CompletedProcess[str]:
        return _git(args, cwd or self.worktree, check=check, env=self.env)

    # --- steps ---

    def fetch_base(self) -> str:
        ref = f"refs/heads/{self.target}"
        if not self.settings.push:
            base = _rev(ref, self.main)
            if base is None:
                raise LandError(f"local branch {self.target!r} does not exist")
            return base
        tracking = f"refs/remotes/{self.settings.remote}/{self.target}"
        result = self.git(["fetch", "--quiet", self.settings.remote, f"+{ref}:{tracking}"], check=False)
        if result.returncode != 0:
            detail = result.stderr.strip() or f"exit {result.returncode}"
            raise LandError(f"could not fetch {self.settings.remote}/{self.target}: {detail}")
        base = _rev(tracking, self.main)
        assert base is not None
        return base

    def check_cmd(self) -> str | None:
        """Resolve the check from the worktree's current (merged) tree."""
        check_cmd, _ = resolve_check(self.worktree, self.settings)
        return check_cmd

    def variables(self, check_cmd: str | None, **extra: str) -> dict[str, str]:
        return {
            "branch": self.plan.branch,
            "target": self.target,
            "check": check_cmd or "(no check command is configured)",
            **extra,
        }

    def build_merge(self, base: str, branch_tip: str) -> str:
        """Create the merge commit on a detached HEAD at base; return the final commit."""
        self.git(["checkout", "--quiet", "--detach", base])
        message = f"Merge branch '{self.plan.branch}' into {self.target}"
        merge = self.git(["merge", "--no-ff", "--no-edit", "-m", message, self.plan.branch], check=False)
        if merge.returncode != 0:
            if not _merge_in_progress(self.worktree):
                detail = merge.stderr.strip() or merge.stdout.strip()
                raise LandError(f"git merge failed: {detail}")
            _log(self.err, f"merge conflicts with {self.target}; starting an agent to resolve them")
            try:
                check_cmd = self.check_cmd()
            except LandError:
                check_cmd = None  # e.g. .c-stack.toml itself is conflicted
            if not self.run_agent(RESOLVE_TEMPLATE, self.variables(check_cmd), self.worktree):
                raise LandError("the agent did not resolve the merge conflicts")
            self.verify_merge(base, branch_tip)
        merged = self.head()
        if self.git(["rev-parse", f"{merged}^1"]).stdout.strip() != base or (
            self.git(["rev-parse", f"{merged}^2"], check=False).stdout.strip() != branch_tip
        ):
            raise LandError("merge commit does not have the expected parents")
        self.run_checks(base, branch_tip)
        return self.head()

    def head(self) -> str:
        return self.git(["rev-parse", "HEAD"]).stdout.strip()

    def verify_merge(self, base: str, branch_tip: str) -> None:
        if _merge_in_progress(self.worktree):
            raise LandError("the agent left the merge unfinished")
        if _tracked_changes(self.worktree):
            raise LandError("the agent left uncommitted changes")
        head = self.head()
        if not (_is_ancestor(base, head, self.main) and _is_ancestor(branch_tip, head, self.main)):
            raise LandError(f"the result no longer contains both {self.target} and {self.plan.branch}")

    def run_checks(self, base: str, branch_tip: str) -> None:
        check_cmd, source = resolve_check(self.worktree, self.settings)
        if not check_cmd:
            _log(self.err, f"no check command ({source}); landing without verification")
            return
        for attempt in range(self.settings.fix_attempts + 1):
            _log(self.err, f"running check: {check_cmd} (from {source})")
            returncode, output = _run_check(check_cmd, self.worktree, self.env, self.out)
            if returncode == 0:
                return
            if returncode == EXIT_COMMAND_NOT_FOUND:
                # Not a code problem: an agent cannot fix a missing tool.
                raise LandError(
                    f"check `{check_cmd}` could not run (exit 127: command not found); "
                    f"fix the check in {REPO_CONFIG_NAME} or pass --check/--no-check"
                )
            if attempt == self.settings.fix_attempts:
                raise LandError(f"check `{check_cmd}` still fails after {attempt} fix attempt(s)")
            _log(
                self.err,
                f"check failed; starting an agent to fix it "
                f"(attempt {attempt + 1}/{self.settings.fix_attempts})",
            )
            if not self.run_agent(FIX_TEMPLATE, self.variables(check_cmd, output=output), self.worktree):
                raise LandError("the agent could not fix the failing check")
            self.verify_merge(base, branch_tip)

    def push(self, commit: str) -> bool:
        """Push commit to the remote target; False when the remote moved meanwhile."""
        result = self.git(
            ["push", "--quiet", self.settings.remote, f"{commit}:refs/heads/{self.target}"],
            check=False,
        )
        if result.returncode == 0:
            return True
        detail = result.stderr.strip()
        if "[rejected]" in detail or "non-fast-forward" in detail or "fetch first" in detail:
            return False
        raise LandError(f"git push failed: {detail or f'exit {result.returncode}'}")

    def update_local_target(self, commit: str) -> None:
        ref = f"refs/heads/{self.target}"
        old = _rev(ref, self.main)
        if old is None:
            _log(self.err, f"no local {self.target} branch; nothing to update locally")
            return
        if old == commit:
            return
        if not _is_ancestor(old, commit, self.main):
            message = (
                f"local {self.target} has commits that are not on "
                f"{self.settings.remote}/{self.target}; left it unchanged"
            )
            if not self.settings.push:
                raise LandError(message)
            _log(self.err, f"warning: {message}")
            return
        checked_out = [
            Path(entry["worktree"])
            for entry in _list_worktrees(self.main)
            if entry.get("branch") == ref and "worktree" in entry
        ]
        if not checked_out:
            # Nobody has the branch checked out, so moving the ref is safe.
            self.git(["update-ref", ref, commit, old], cwd=self.main)
            _log(self.err, f"updated local {self.target}")
            return
        where = checked_out[0]
        result = self.git(["merge", "--ff-only", "--quiet", commit], cwd=where, check=False)
        if result.returncode == 0:
            _log(self.err, f"fast-forwarded {self.target} in {where}")
            return
        detail = result.stderr.strip() or result.stdout.strip()
        message = f"could not fast-forward {self.target} in {where}: {detail}"
        if not self.settings.push:
            raise LandError(message)
        _log(self.err, f"warning: {message}; run `git pull` there when ready")

    def restore_branch(self, *, discarded: bool = True) -> None:
        """Put the worktree back on the loop branch after a failed or kept landing."""
        attempt = _git(["rev-parse", "--verify", "--quiet", "HEAD"], self.worktree, check=False)
        candidate = attempt.stdout.strip()
        if _merge_in_progress(self.worktree):
            _git(["merge", "--abort"], self.worktree, check=False, env=self.env)
        current = _git(["symbolic-ref", "--quiet", "HEAD"], self.worktree, check=False).stdout.strip()
        if current == f"refs/heads/{self.plan.branch}":
            return
        result = _git(
            ["checkout", "--quiet", "--force", self.plan.branch], self.worktree, check=False, env=self.env
        )
        if result.returncode != 0:
            _log(self.err, f"warning: could not switch {self.worktree} back to {self.plan.branch}")
        elif candidate and discarded:
            _log(self.err, f"discarded landing attempt {candidate[:12]} (recoverable via `git reflog`)")

    def cleanup(self, commit: str) -> None:
        tip = _rev(f"refs/heads/{self.plan.branch}", self.main)
        if tip is not None and not _is_ancestor(tip, commit, self.main):
            _log(self.err, f"warning: {self.plan.branch} moved during landing; kept it and its worktree")
            self.restore_branch(discarded=False)
            return
        removed = _git(["worktree", "remove", str(self.worktree)], self.main, check=False)
        if removed.returncode == 0:
            _log(self.err, f"removed worktree {self.worktree}")
        else:
            detail = removed.stderr.strip()
            _log(
                self.err,
                f"warning: kept worktree {self.worktree}: {detail} "
                "(inspect it, then `git worktree remove --force` it)",
            )
        if tip is not None:
            _git(["branch", "-D", self.plan.branch], self.main)
            _log(self.err, f"deleted branch {self.plan.branch}")

    def run(self) -> str:
        if self.plan.action == "create":
            raise LandError(f"branch {self.plan.branch} does not exist; nothing to land")
        if self.settings.push and _git(
            ["remote", "get-url", self.settings.remote], self.main, check=False
        ).returncode != 0:
            raise LandError(f"remote {self.settings.remote!r} does not exist (use --no-push to land locally)")

        with _land_lock(self.main, self.err):
            create_worktree(self.plan, cwd=self.main)
            if _merge_in_progress(self.worktree):
                raise LandError(f"{self.worktree} has a merge in progress; finish or abort it first")
            current = _git(["symbolic-ref", "--quiet", "HEAD"], self.worktree, check=False).stdout.strip()
            if current != f"refs/heads/{self.plan.branch}":
                raise LandError(f"{self.worktree} is not on {self.plan.branch}")
            if _tracked_changes(self.worktree):
                raise LandError(f"{self.worktree} has uncommitted changes; commit or discard them first")
            branch_tip = self.head()

            result: str | None = None
            for attempt in range(1, PUSH_ATTEMPTS + 1):
                base = self.fetch_base()
                if _is_ancestor(branch_tip, base, self.main):
                    _log(self.err, f"{self.plan.branch} is already in {self.target}")
                    result = base
                    break
                _log(self.err, f"merging {self.plan.branch} into {self.target} ({base[:12]})")
                try:
                    candidate = self.build_merge(base, branch_tip)
                    if not self.settings.push or self.push(candidate):
                        result = candidate
                        break
                except BaseException:
                    self.restore_branch()
                    raise
                _log(self.err, f"{self.settings.remote}/{self.target} moved during landing; retrying")
                self.restore_branch()
            if result is None:
                raise LandError(
                    f"{self.settings.remote}/{self.target} kept moving; "
                    f"gave up after {PUSH_ATTEMPTS} attempts"
                )
            if self.settings.push:
                _log(self.err, f"pushed {result[:12]} to {self.settings.remote}/{self.target}")

            try:
                self.update_local_target(result)
            except BaseException:
                self.restore_branch()
                raise
            if self.settings.cleanup:
                self.cleanup(result)
            else:
                self.restore_branch(discarded=False)
            return result


def land_branch(
    plan: WorktreePlan,
    settings: LandSettings,
    target: str,
    *,
    run_agent: AgentRunner,
    env: Mapping[str, str],
    out: TextIO,
    err: TextIO,
) -> str:
    """Land the worktree plan's branch into target and return the landed commit."""
    lander = _Lander(plan, settings, target, run_agent=run_agent, env=env, out=out, err=err)
    try:
        return lander.run()
    except WorktreeError as exc:
        raise LandError(str(exc)) from exc
