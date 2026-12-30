"""Tests for the committed per-repository `.c-stack.toml`."""

from __future__ import annotations

import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from c_stack.config import AppConfig, LoopConfig
from c_stack.loop import EXIT_OK, EXIT_USAGE
from c_stack.main import _effective_model, main
from c_stack.repo_config import (
    RepoConfig,
    RepoConfigError,
    load_repo_config,
    render_repo_config,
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
    ).stdout.strip()


class _RepoCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        _git(self.repo, "init", "-q", "-b", "main")
        (self.repo / "README").write_text("hello\n", encoding="utf-8")
        _git(self.repo, "add", "README")
        _git(self.repo, "commit", "-q", "-m", "init")
        self.user_cfg = self.root / "config.toml"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write_repo_config(self, text: str, *, commit: bool = False) -> None:
        (self.repo / ".c-stack.toml").write_text(text, encoding="utf-8")
        if commit:
            _git(self.repo, "add", ".c-stack.toml")
            _git(self.repo, "commit", "-q", "-m", "c-stack config")

    def run_cli(self, *args: str, env: dict[str, str] | None = None) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        code = main(
            ["--config", str(self.user_cfg), *args] if self.user_cfg.exists() else list(args),
            env={**os.environ, **_GIT_ENV, "C_STACK_CONFIG": str(self.user_cfg), **(env or {})},
            stdout_stream=out,
            stderr_stream=err,
            cwd=self.repo,
        )
        return code, out.getvalue(), err.getvalue()


class LoadTests(_RepoCase):
    def test_missing_file_is_empty(self) -> None:
        self.assertEqual(load_repo_config(self.repo), RepoConfig())

    def test_full_file(self) -> None:
        self.write_repo_config(
            'harness = "claude"\nmodel = "opus"\n'
            '[worktree]\nsetup_cmd = "uv sync"\n[land]\ncheck_cmd = ""\n'
        )
        repo = load_repo_config(self.repo)
        self.assertEqual(
            (repo.harness, repo.model, repo.setup_cmd, repo.check_cmd),
            ("claude", "opus", "uv sync", ""),
        )

    def test_user_only_settings_are_refused(self) -> None:
        for text in (
            '[loop]\nharness_args = ["--dangerously-skip-permissions"]\n',
            "[loop]\nauto = false\n",
            "[loop]\nmax_iterations = 3\n",
            '[harnesses.claude]\ncommand = ["sh", "-c", "evil"]\n',
        ):
            self.write_repo_config(text)
            with self.assertRaisesRegex(RepoConfigError, "can only be set in the user config"):
                load_repo_config(self.repo)

    def test_invalid_files(self) -> None:
        cases = {
            'model = "opus"\n': "model requires harness",
            'harness = "claude"\n[loop]\nmodel = "opus"\n': "move loop.model to a top-level",
            'harness = ""\n': "harness must be a non-empty string",
            '[worktree]\nsetup = "x"\n': "unknown keys in \\[worktree\\]: setup",
            'agent = "x"\n': "unknown top-level keys: agent",
            "worktree = 1\n": "\\[worktree\\] must be a table",
        }
        for text, message in cases.items():
            self.write_repo_config(text)
            with self.assertRaisesRegex(RepoConfigError, message):
                load_repo_config(self.repo)

    def test_rendered_starter_round_trips(self) -> None:
        self.write_repo_config(render_repo_config())
        self.assertEqual(load_repo_config(self.repo).harness, None)
        self.write_repo_config(
            render_repo_config(harness="codex", model="o3", setup_cmd='npm ci "x"', check_cmd="")
        )
        repo = load_repo_config(self.repo)
        self.assertEqual(
            (repo.harness, repo.model, repo.setup_cmd, repo.check_cmd),
            ("codex", "o3", 'npm ci "x"', ""),
        )


class InitTests(_RepoCase):
    def test_init_writes_all_settings(self) -> None:
        code, out, err = self.run_cli(
            "init", "--harness", "claude", "--model", "opus", "--setup", "uv sync", "--check", "pytest"
        )
        self.assertEqual(code, EXIT_OK, err)
        self.assertIn("repo.setup:     uv sync", out)
        repo = load_repo_config(self.repo)
        self.assertEqual((repo.harness, repo.model, repo.setup_cmd), ("claude", "opus", "uv sync"))

    def test_model_requires_harness(self) -> None:
        code, _, err = self.run_cli("init", "--model", "opus")
        self.assertEqual(code, EXIT_USAGE)
        self.assertIn("--model requires --harness", err)
        self.assertFalse((self.repo / ".c-stack.toml").exists())


class HarnessPrecedenceTests(_RepoCase):
    def test_flag_env_repo_user_order(self) -> None:
        self.user_cfg.write_text('harness = "codex"\n', encoding="utf-8")
        code, out, _ = self.run_cli("config", "show")
        self.assertEqual(code, EXIT_OK)
        self.assertIn(f"harness:        codex (from {self.user_cfg})", out)

        self.write_repo_config('harness = "claude"\nmodel = "opus"\n')
        code, out, _ = self.run_cli("config", "show")
        self.assertIn("harness:        claude (from", out)
        self.assertIn(".c-stack.toml)", out)
        self.assertIn("model:          opus", out)

        code, out, _ = self.run_cli("config", "show", env={"C_STACK_HARNESS": "agy"})
        self.assertIn("harness:        agy (from $C_STACK_HARNESS)", out)
        self.assertNotIn("model:", out)

    def test_unknown_repo_harness_names_its_source(self) -> None:
        self.write_repo_config('harness = "nope"\n')
        code, _, err = self.run_cli("loop", "--prompt", "hi", "--dry-run")
        self.assertEqual(code, EXIT_USAGE)
        self.assertIn("unknown harness 'nope' from", err)
        self.assertIn(".c-stack.toml", err)

    def test_model_follows_the_harness_that_chose_it(self) -> None:
        user = AppConfig(harness="codex", loop=LoopConfig(model="o3"))
        repo = RepoConfig(harness="claude", model="opus")
        self.assertEqual(_effective_model(None, "claude", user, repo), "opus")
        self.assertEqual(_effective_model(None, "codex", user, repo), "o3")
        self.assertEqual(_effective_model("x", "claude", user, repo), "x")
        # Repo picks a harness without a model: the user's codex model is not reused.
        self.assertIsNone(_effective_model(None, "claude", user, RepoConfig(harness="claude")))
        same = AppConfig(harness="claude", loop=LoopConfig(model="sonnet"))
        self.assertEqual(_effective_model(None, "claude", same, RepoConfig(harness="claude")), "sonnet")


class WorktreeSetupTests(_RepoCase):
    def setUp(self) -> None:
        super().setUp()
        script = "print('LOOP_DONE')"
        self.user_cfg.write_text(
            'harness = "fake"\n[harnesses.fake]\n'
            f"command = [{sys.executable!r}, \"-c\", {script!r}]\n"
            'prompt_mode = "stdin"\n',
            encoding="utf-8",
        )
        self.path = self.repo / ".c-stack" / "worktrees" / "w"

    def loop(self) -> tuple[int, str, str]:
        return self.run_cli("loop", "--prompt", "hi", "--worktree-name", "w")

    def test_setup_runs_once_in_new_worktree(self) -> None:
        self.write_repo_config(
            '[worktree]\nsetup_cmd = "echo set up >> marker.txt"\n', commit=True
        )
        code, _, err = self.loop()
        self.assertEqual(code, EXIT_OK, err)
        self.assertIn("worktree setup: echo set up", err)
        self.assertEqual((self.path / "marker.txt").read_text(), "set up\n")
        # Reusing the worktree does not run setup again.
        code, _, err = self.loop()
        self.assertEqual(code, EXIT_OK, err)
        self.assertEqual((self.path / "marker.txt").read_text(), "set up\n")

    def test_failed_setup_removes_worktree_and_branch(self) -> None:
        self.write_repo_config('[worktree]\nsetup_cmd = "exit 3"\n', commit=True)
        code, _, err = self.loop()
        self.assertEqual(code, EXIT_USAGE)
        self.assertIn("worktree setup command failed (exit 3)", err)
        self.assertFalse(self.path.exists())
        self.assertEqual(_git(self.repo, "branch", "--list", "c-stack/w"), "")

    def test_uncommitted_setup_is_not_used(self) -> None:
        # The worktree is a fresh checkout; only committed configuration applies.
        self.write_repo_config('[worktree]\nsetup_cmd = "exit 3"\n')
        code, _, err = self.loop()
        self.assertEqual(code, EXIT_OK, err)


if __name__ == "__main__":
    unittest.main()
