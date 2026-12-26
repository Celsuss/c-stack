"""Tests for optional Git worktree isolation in `c-stack loop`."""

from __future__ import annotations

from datetime import datetime
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from c_stack.loop import EXIT_OK, EXIT_USAGE
from c_stack.main import main
from c_stack.worktree import (
    WorktreeError,
    create_worktree,
    default_worktree_name,
    plan_worktree,
    slugify,
)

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
    ).stdout


def _init_repo(root: Path) -> Path:
    repo = root / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "README").write_text("hello\n", encoding="utf-8")
    _git(repo, "add", "README")
    _git(repo, "commit", "-q", "-m", "init")
    return repo.resolve()


class NamingTests(unittest.TestCase):
    def test_slugify(self) -> None:
        self.assertEqual(slugify("Beads Epic/Lunagrove_c2u"), "beads-epic-lunagrove-c2u")
        self.assertEqual(slugify("../.."), "")

    def test_default_name_from_template_and_vars(self) -> None:
        self.assertEqual(
            default_worktree_name("beads-epic", {"epic": "Lunagrove-c2u"}),
            "beads-epic-lunagrove-c2u",
        )
        self.assertEqual(
            default_worktree_name(None, {}, now=datetime(2026, 12, 26, 18, 5, 9)),
            "loop-20261226-180509",
        )


class WorktreeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.repo = _init_repo(self.root)
        self._saved_env = {key: os.environ.get(key) for key in _GIT_ENV}
        os.environ.update(_GIT_ENV)

    def tearDown(self) -> None:
        for key, value in self._saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmp.cleanup()

    def test_create_then_reuse_and_ignore(self) -> None:
        plan = plan_worktree("Beads Epic X", cwd=self.repo)
        expected = self.repo / ".c-stack" / "worktrees" / "beads-epic-x"
        self.assertEqual(plan.path, expected)
        self.assertEqual(plan.branch, "c-stack/beads-epic-x")
        self.assertEqual(plan.action, "create")
        self.assertFalse(expected.exists())

        create_worktree(plan, cwd=self.repo)
        self.assertTrue((expected / "README").is_file())
        self.assertIn(str(expected), _git(self.repo, "worktree", "list"))
        # The state directory is ignored locally, so the main checkout stays clean.
        self.assertEqual(_git(self.repo, "status", "--porcelain"), "")
        exclude = (self.repo / ".git" / "info" / "exclude").read_text(encoding="utf-8")
        self.assertEqual(exclude.count("/.c-stack/"), 1)

        # Planning from inside the linked worktree resolves to the main checkout.
        again = plan_worktree("beads-epic-x", cwd=expected)
        self.assertEqual(again.action, "reuse")
        self.assertEqual(again.path, expected)

        # A second worktree does not duplicate the ignore rule.
        create_worktree(plan_worktree("other", cwd=expected), cwd=expected)
        exclude = (self.repo / ".git" / "info" / "exclude").read_text(encoding="utf-8")
        self.assertEqual(exclude.count("/.c-stack/"), 1)

    def test_existing_branch_is_checked_out(self) -> None:
        _git(self.repo, "branch", "c-stack/resume")
        plan = plan_worktree("resume", cwd=self.repo)
        self.assertEqual(plan.action, "checkout")
        create_worktree(plan, cwd=self.repo)
        self.assertEqual(
            _git(plan.path, "branch", "--show-current").strip(), "c-stack/resume"
        )

    def test_collisions_and_bad_refs_fail(self) -> None:
        stray = self.repo / ".c-stack" / "worktrees" / "stray"
        stray.mkdir(parents=True)
        with self.assertRaisesRegex(WorktreeError, "not a registered worktree"):
            plan_worktree("stray", cwd=self.repo)
        with self.assertRaisesRegex(WorktreeError, "does not resolve"):
            plan_worktree("fresh", cwd=self.repo, base_ref="no-such-ref")
        with self.assertRaisesRegex(WorktreeError, "no usable characters"):
            plan_worktree("///", cwd=self.repo)
        with self.assertRaisesRegex(WorktreeError, "worktree list"):
            plan_worktree("x", cwd=self.root)

    def test_cli_dry_run_does_not_create(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        code = main(
            ["loop", "beads-epic", "-v", "epic=Lunagrove-c2u", "--worktree", "--dry-run"],
            env={},
            stdout_stream=out,
            stderr_stream=err,
            cwd=self.repo,
        )
        self.assertEqual(code, EXIT_OK, err.getvalue())
        path = self.repo / ".c-stack" / "worktrees" / "beads-epic-lunagrove-c2u"
        self.assertIn(
            f"worktree:       {path} (branch c-stack/beads-epic-lunagrove-c2u, "
            "create branch from HEAD)",
            out.getvalue(),
        )
        self.assertFalse((self.repo / ".c-stack").exists())

    def test_cli_runs_harness_inside_worktree(self) -> None:
        cfg = self.root / "config.toml"
        script = (
            "import os, pathlib; "
            "pathlib.Path(os.environ['CWD_OUT']).write_text(os.getcwd()); "
            "print('LOOP_DONE')"
        )
        cfg.write_text(
            "harness = \"fake\"\n"
            "[harnesses.fake]\n"
            f"command = [{sys.executable!r}, \"-c\", {script!r}]\n"
            "prompt_mode = \"stdin\"\n",
            encoding="utf-8",
        )
        cwd_out = self.root / "cwd.txt"
        out, err = io.StringIO(), io.StringIO()
        code = main(
            ["--config", str(cfg), "loop", "--prompt", "hi", "--worktree-name", "Fake Run"],
            env={**os.environ, "CWD_OUT": str(cwd_out)},
            stdout_stream=out,
            stderr_stream=err,
            cwd=self.repo,
        )
        self.assertEqual(code, EXIT_OK, err.getvalue())
        path = self.repo / ".c-stack" / "worktrees" / "fake-run"
        self.assertEqual(Path(cwd_out.read_text()).resolve(), path)
        self.assertIn(f"created worktree {path} on branch c-stack/fake-run", err.getvalue())

    def test_cli_reports_worktree_errors(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        code = main(
            ["loop", "--prompt", "hi", "--worktree", "--dry-run"],
            env={},
            stdout_stream=out,
            stderr_stream=err,
            cwd=self.root,
        )
        self.assertEqual(code, EXIT_USAGE)
        self.assertIn("c-stack: error: git worktree list", err.getvalue())


if __name__ == "__main__":
    unittest.main()
