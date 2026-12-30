"""Tests for landing loop worktree branches with `c-stack land` and `loop --land`."""

from __future__ import annotations

import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from c_stack.land import (
    FIX_TEMPLATE,
    RESOLVE_TEMPLATE,
    LandError,
    LandSettings,
    land_branch,
    resolve_check,
    resolve_target,
)
from c_stack.loop import EXIT_LAND_FAILED, EXIT_MAX_ITERATIONS, EXIT_OK, EXIT_USAGE
from c_stack.main import main
from c_stack.worktree import create_worktree, plan_worktree

_GIT_ENV = {
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.invalid",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.invalid",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
}


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(cwd), *args],
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, **_GIT_ENV},
    ).stdout.strip()


def _commit(cwd: Path, name: str, content: str, message: str) -> str:
    (cwd / name).write_text(content, encoding="utf-8")
    _git(cwd, "add", name)
    _git(cwd, "commit", "-q", "-m", message)
    return _git(cwd, "rev-parse", "HEAD")


class _LandCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        self._saved_env = {key: os.environ.get(key) for key in _GIT_ENV}
        os.environ.update(_GIT_ENV)

        self.origin = self.root / "origin.git"
        _git(self.root, "init", "-q", "--bare", "-b", "main", str(self.origin))
        seed = self.root / "seed"
        _git(self.root, "clone", "-q", str(self.origin), str(seed))
        _git(seed, "checkout", "-q", "-b", "main")
        _commit(seed, "README", "hello\n", "init")
        _git(seed, "push", "-q", "origin", "main")
        self.seed = seed

        self.repo = self.root / "repo"
        _git(self.root, "clone", "-q", str(self.origin), str(self.repo))
        self.out = io.StringIO()
        self.err = io.StringIO()

    def tearDown(self) -> None:
        for key, value in self._saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmp.cleanup()

    def make_loop_branch(self, name: str = "epic", files: dict[str, str] | None = None):
        plan = plan_worktree(name, cwd=self.repo)
        create_worktree(plan, cwd=self.repo)
        for filename, content in (files or {"feature.txt": "feature\n"}).items():
            _commit(plan.path, filename, content, f"add {filename}")
        return plan_worktree(name, cwd=self.repo)

    def push_from_elsewhere(self, name: str, content: str) -> str:
        _git(self.seed, "pull", "-q", "origin", "main")
        sha = _commit(self.seed, name, content, f"elsewhere {name}")
        _git(self.seed, "push", "-q", "origin", "main")
        return sha

    def land(self, plan, settings: LandSettings, agent=None) -> str:
        calls: list[str] = []

        def run_agent(template: str, variables: dict[str, str], cwd: Path) -> bool:
            calls.append(template)
            if agent is None:
                self.fail(f"unexpected agent call: {template}")
            return agent(template, variables, cwd)

        self.agent_calls = calls
        return land_branch(
            plan,
            settings,
            resolve_target(plan.main_checkout, settings),
            run_agent=run_agent,
            env=os.environ,
            out=self.out,
            err=self.err,
        )

    def origin_main(self) -> str:
        return _git(self.origin, "rev-parse", "main")


class LandTests(_LandCase):
    def test_clean_land_merges_pushes_updates_and_cleans_up(self) -> None:
        plan = self.make_loop_branch()
        tip = _git(plan.path, "rev-parse", "HEAD")
        elsewhere = self.push_from_elsewhere("other.txt", "other\n")
        marker = self.root / "check-cwd"

        result = self.land(
            plan,
            LandSettings(check_cmd=f"pwd > {marker}"),
        )

        self.assertEqual(self.origin_main(), result)
        parents = _git(self.repo, "rev-list", "--parents", "-n1", result).split()[1:]
        self.assertEqual(parents, [elsewhere, tip])
        self.assertIn("Merge branch 'c-stack/epic' into main", _git(self.repo, "log", "-1", "--format=%s", result))
        # The check ran inside the worktree, and the root checkout fast-forwarded.
        self.assertEqual(Path(marker.read_text().strip()), plan.path)
        self.assertEqual(_git(self.repo, "rev-parse", "HEAD"), result)
        self.assertTrue((self.repo / "feature.txt").is_file())
        self.assertTrue((self.repo / "other.txt").is_file())
        self.assertFalse(plan.path.exists())
        self.assertEqual(_git(self.repo, "branch", "--list", "c-stack/epic"), "")
        self.assertEqual(self.agent_calls, [])

    def test_conflict_is_resolved_by_agent(self) -> None:
        plan = self.make_loop_branch(files={"README": "from branch\n"})
        tip = _git(plan.path, "rev-parse", "HEAD")
        elsewhere = self.push_from_elsewhere("README", "from main\n")

        def resolve(template: str, variables: dict[str, str], cwd: Path) -> bool:
            self.assertEqual(template, RESOLVE_TEMPLATE)
            self.assertEqual(variables["branch"], "c-stack/epic")
            self.assertEqual(variables["target"], "main")
            (cwd / "README").write_text("from both\n", encoding="utf-8")
            _git(cwd, "add", "README")
            _git(cwd, "commit", "-q", "--no-edit")
            return True

        result = self.land(plan, LandSettings(), agent=resolve)
        parents = _git(self.repo, "rev-list", "--parents", "-n1", result).split()[1:]
        self.assertEqual(parents, [elsewhere, tip])
        self.assertEqual(_git(self.origin, "show", "main:README"), "from both")
        self.assertIn("landing without verification", self.err.getvalue())

    def test_failing_check_is_fixed_by_agent(self) -> None:
        plan = self.make_loop_branch()

        def fix(template: str, variables: dict[str, str], cwd: Path) -> bool:
            self.assertEqual(template, FIX_TEMPLATE)
            self.assertIn("missing fixed.txt", variables["output"])
            _commit(cwd, "fixed.txt", "ok\n", "fix: make check pass")
            return True

        check = "test -f fixed.txt || { echo 'missing fixed.txt'; exit 1; }"
        result = self.land(plan, LandSettings(check_cmd=check), agent=fix)
        self.assertEqual(self.agent_calls, [FIX_TEMPLATE])
        self.assertEqual(self.origin_main(), result)
        self.assertEqual(_git(self.repo, "log", "-1", "--format=%s", result), "fix: make check pass")
        self.assertIn("missing fixed.txt", self.out.getvalue())

    def test_failure_leaves_branch_remote_and_worktree_intact(self) -> None:
        plan = self.make_loop_branch()
        tip = _git(plan.path, "rev-parse", "HEAD")
        before = self.origin_main()

        with self.assertRaisesRegex(LandError, "still fails after 1 fix"):
            self.land(
                plan,
                LandSettings(check_cmd="exit 1", fix_attempts=1),
                agent=lambda *_: True,
            )
        self.assertEqual(self.origin_main(), before)
        self.assertEqual(_git(plan.path, "branch", "--show-current"), "c-stack/epic")
        self.assertEqual(_git(plan.path, "rev-parse", "HEAD"), tip)
        self.assertIn("discarded landing attempt", self.err.getvalue())

        # The unresolved conflict case also restores the branch.
        plan2 = self.make_loop_branch("epic2", files={"README": "branch\n"})
        self.push_from_elsewhere("README", "main\n")
        with self.assertRaisesRegex(LandError, "did not resolve"):
            self.land(plan2, LandSettings(), agent=lambda *_: False)
        self.assertEqual(_git(plan2.path, "branch", "--show-current"), "c-stack/epic2")
        self.assertEqual(_git(plan2.path, "status", "--porcelain"), "")

    def test_local_unpushed_commits_are_left_alone(self) -> None:
        plan = self.make_loop_branch()
        local = _commit(self.repo, "local.txt", "wip\n", "local work")

        result = self.land(plan, LandSettings())
        self.assertEqual(self.origin_main(), result)
        self.assertEqual(_git(self.repo, "rev-parse", "HEAD"), local)
        self.assertIn("has commits that are not on origin/main", self.err.getvalue())
        self.assertFalse(plan.path.exists())

    def test_target_not_checked_out_is_moved_with_update_ref(self) -> None:
        _git(self.repo, "checkout", "-q", "-b", "elsewhere")
        (self.repo / "scratch.txt").write_text("untouched\n", encoding="utf-8")
        plan = self.make_loop_branch()

        result = self.land(plan, LandSettings(push=False))
        self.assertEqual(_git(self.repo, "rev-parse", "main"), result)
        self.assertEqual(_git(self.repo, "branch", "--show-current"), "elsewhere")
        self.assertFalse((self.repo / "feature.txt").exists())
        self.assertEqual(self.origin_main(), _git(self.repo, "rev-parse", "origin/main"))
        self.assertNotEqual(self.origin_main(), result)

    def test_already_merged_branch_just_cleans_up(self) -> None:
        plan = self.make_loop_branch()
        tip = _git(plan.path, "rev-parse", "HEAD")
        _git(plan.path, "push", "-q", "origin", f"{tip}:refs/heads/main")

        result = self.land(plan, LandSettings())
        self.assertEqual(result, tip)
        self.assertIn("already in main", self.err.getvalue())
        self.assertFalse(plan.path.exists())

    def test_missing_branch_and_dirty_worktree_are_refused(self) -> None:
        with self.assertRaisesRegex(LandError, "does not exist"):
            self.land(plan_worktree("nope", cwd=self.repo), LandSettings())
        plan = self.make_loop_branch()
        (plan.path / "feature.txt").write_text("uncommitted\n", encoding="utf-8")
        with self.assertRaisesRegex(LandError, "uncommitted changes"):
            self.land(plan, LandSettings())
        with self.assertRaisesRegex(LandError, "remote 'upstream' does not exist"):
            self.land(plan, LandSettings(remote="upstream"))


class CheckResolutionTests(_LandCase):
    def test_precedence(self) -> None:
        root = self.repo
        self.assertEqual(
            resolve_check(root, LandSettings()),
            (None, "no .c-stack.toml check_cmd or justfile test recipe"),
        )
        (root / ".c-stack.toml").write_text('[land]\ncheck_cmd = "make check"\n', encoding="utf-8")
        self.assertEqual(resolve_check(root, LandSettings()), ("make check", ".c-stack.toml"))
        self.assertEqual(
            resolve_check(root, LandSettings(check_cmd="pytest")), ("pytest", "--check")
        )
        self.assertEqual(
            resolve_check(root, LandSettings(check=False, check_cmd="pytest")),
            (None, "--no-check"),
        )
        # An empty check_cmd in the repository explicitly disables the check.
        (root / ".c-stack.toml").write_text('[land]\ncheck_cmd = ""\n', encoding="utf-8")
        self.assertEqual(resolve_check(root, LandSettings()), (None, ".c-stack.toml"))

    def test_invalid_repo_config_is_an_error(self) -> None:
        (self.repo / ".c-stack.toml").write_text('[land]\ncheck = "x"\n', encoding="utf-8")
        with self.assertRaisesRegex(LandError, "unknown keys in \\[land\\]: check"):
            resolve_check(self.repo, LandSettings())
        (self.repo / ".c-stack.toml").write_text("not toml [", encoding="utf-8")
        with self.assertRaisesRegex(LandError, "failed to read"):
            resolve_check(self.repo, LandSettings())

    @unittest.skipUnless(shutil.which("just"), "just is not on PATH")
    def test_justfile_test_recipe_is_detected_only_at_the_root(self) -> None:
        (self.repo / "justfile").write_text("build:\n    true\n", encoding="utf-8")
        self.assertIsNone(resolve_check(self.repo, LandSettings())[0])
        (self.repo / "justfile").write_text("test:\n    true\n", encoding="utf-8")
        self.assertEqual(
            resolve_check(self.repo, LandSettings()), ("just test", "justfile test recipe")
        )
        # A worktree nested in the main checkout must not pick up its justfile.
        nested = self.repo / ".c-stack" / "worktrees" / "x"
        nested.mkdir(parents=True)
        self.assertIsNone(resolve_check(nested, LandSettings())[0])

    def test_missing_check_tool_fails_without_starting_an_agent(self) -> None:
        plan = self.make_loop_branch()
        before = self.origin_main()
        with self.assertRaisesRegex(LandError, "exit 127"):
            self.land(plan, LandSettings(check_cmd="c-stack-no-such-tool"))
        self.assertEqual(self.agent_calls, [])
        self.assertEqual(self.origin_main(), before)


class RepoInitTests(_LandCase):
    def init(self, *args: str, cwd: Path | None = None) -> int:
        self.out, self.err = io.StringIO(), io.StringIO()
        return main(
            ["--config", str(self.root / "missing.toml"), "init", *args],
            env={},
            stdout_stream=self.out,
            stderr_stream=self.err,
            cwd=cwd or self.repo,
        )

    def test_writes_at_repo_root_and_round_trips(self) -> None:
        sub = self.repo / "src" / "pkg"
        sub.mkdir(parents=True)
        self.assertEqual(self.init("--check", 'uv run pytest -k "not slow"', cwd=sub), EXIT_OK)
        path = self.repo / ".c-stack.toml"
        self.assertTrue(path.is_file())
        self.assertIn(f"created {path}", self.out.getvalue())
        self.assertEqual(
            resolve_check(self.repo, LandSettings()),
            ('uv run pytest -k "not slow"', ".c-stack.toml"),
        )

    def test_without_check_leaves_it_unset(self) -> None:
        self.assertEqual(self.init(), EXIT_OK)
        self.assertIn("not set", self.out.getvalue())
        self.assertEqual(
            resolve_check(self.repo, LandSettings())[1],
            "no .c-stack.toml check_cmd or justfile test recipe",
        )

    def test_empty_check_disables_it(self) -> None:
        self.assertEqual(self.init("--check", ""), EXIT_OK)
        self.assertEqual(resolve_check(self.repo, LandSettings()), (None, ".c-stack.toml"))

    @unittest.skipUnless(shutil.which("just"), "just is not on PATH")
    def test_detects_justfile_test_recipe(self) -> None:
        (self.repo / "justfile").write_text("test:\n    true\n", encoding="utf-8")
        self.assertEqual(self.init(), EXIT_OK)
        self.assertIn('check_cmd = "just test"', (self.repo / ".c-stack.toml").read_text())

    def test_refuses_to_overwrite_without_force(self) -> None:
        self.assertEqual(self.init("--check", "a"), EXIT_OK)
        self.assertEqual(self.init("--check", "b"), EXIT_USAGE)
        self.assertIn("already exists", self.err.getvalue())
        self.assertEqual(self.init("--check", "b", "--force"), EXIT_OK)
        self.assertEqual(resolve_check(self.repo, LandSettings())[0], "b")

    def test_outside_a_repository_fails(self) -> None:
        outside = self.root / "plain"
        outside.mkdir()
        self.assertEqual(self.init(cwd=outside), EXIT_USAGE)
        self.assertFalse((outside / ".c-stack.toml").exists())


class LandCliTests(_LandCase):
    def write_config(self, agent_script: str, extra: str = "") -> Path:
        cfg = self.root / "config.toml"
        cfg.write_text(
            'harness = "fake"\n'
            "[harnesses.fake]\n"
            f"command = [{sys.executable!r}, \"-c\", {agent_script!r}]\n"
            'prompt_mode = "stdin"\n'
            f"{extra}",
            encoding="utf-8",
        )
        return cfg

    def test_loop_land_runs_loop_then_lands(self) -> None:
        script = (
            "import pathlib, subprocess, sys; "
            "pathlib.Path('feature.txt').write_text('x\\n'); "
            "subprocess.run(['git', 'add', 'feature.txt'], check=True); "
            "subprocess.run(['git', 'commit', '-q', '-m', 'feat'], check=True); "
            "print('EPIC_DONE')"
        )
        # The check comes from the repository's own .c-stack.toml.
        self.push_from_elsewhere(".c-stack.toml", '[land]\ncheck_cmd = "test -f feature.txt"\n')
        _git(self.repo, "pull", "-q", "origin", "main")
        cfg = self.write_config(script)
        code = main(
            ["--config", str(cfg), "loop", "beads-epic", "-v", "epic=Lunagrove-9bn", "--merge"],
            env=dict(os.environ),
            stdout_stream=self.out,
            stderr_stream=self.err,
            cwd=self.repo,
        )
        self.assertEqual(code, EXIT_OK, self.err.getvalue())
        self.assertIn("landed c-stack/beads-epic-lunagrove-9bn into main", self.err.getvalue())
        self.assertEqual(_git(self.origin, "show", "main:feature.txt"), "x")
        self.assertIn("running check: test -f feature.txt (from .c-stack.toml)", self.err.getvalue())
        self.assertTrue((self.repo / "feature.txt").is_file())
        self.assertFalse((self.repo / ".c-stack" / "worktrees" / "beads-epic-lunagrove-9bn").exists())

    def test_loop_land_skips_unfinished_loop(self) -> None:
        cfg = self.write_config("print('still working')")
        before = self.origin_main()
        code = main(
            ["--config", str(cfg), "loop", "beads-epic", "-v", "epic=X", "--land", "-n", "1"],
            env=dict(os.environ),
            stdout_stream=self.out,
            stderr_stream=self.err,
            cwd=self.repo,
        )
        self.assertEqual(code, EXIT_MAX_ITERATIONS)
        self.assertIn("not landing c-stack/beads-epic-x", self.err.getvalue())
        self.assertEqual(self.origin_main(), before)
        self.assertTrue((self.repo / ".c-stack" / "worktrees" / "beads-epic-x").is_dir())

    def test_land_command_dry_run_and_failure_exit_code(self) -> None:
        self.make_loop_branch("beads-epic-x")
        cfg = self.write_config("print('nope')")
        code = main(
            ["--config", str(cfg), "land", "beads-epic", "-v", "epic=X", "--check", "just test", "--dry-run"],
            env=dict(os.environ),
            stdout_stream=self.out,
            stderr_stream=self.err,
            cwd=self.repo,
        )
        self.assertEqual(code, EXIT_OK, self.err.getvalue())
        self.assertIn(
            "c-stack/beads-epic-x -> origin/main (push), check: just test",
            self.out.getvalue(),
        )

        code = main(
            ["--config", str(cfg), "land", "c-stack/beads-epic-x", "--check", "exit 1", "--fix-attempts", "1"],
            env=dict(os.environ),
            stdout_stream=self.out,
            stderr_stream=self.err,
            cwd=self.repo,
        )
        self.assertEqual(code, EXIT_LAND_FAILED)
        self.assertIn("the agent could not fix the failing check", self.err.getvalue())
        self.assertIn("run `c-stack land beads-epic-x`", self.err.getvalue())


if __name__ == "__main__":
    unittest.main()
