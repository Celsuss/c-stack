"""Tests for c_stack.harnesses."""

from __future__ import annotations

import unittest

from c_stack.harnesses import (
    BUILTIN_HARNESSES,
    HarnessError,
    HarnessSpec,
    build_harness_command,
    build_subprocess_env,
)


class HarnessesTests(unittest.TestCase):
    def test_builtin_harnesses_never_use_yolo_flags(self) -> None:
        forbidden = {
            "--yolo",
            "--dangerously-skip-permissions",
            "--dangerously-bypass-approvals-and-sandbox",
        }
        for spec in BUILTIN_HARNESSES.values():
            argv, _, _ = build_harness_command(spec, "hello", auto=True)
            self.assertTrue(forbidden.isdisjoint(argv), f"forbidden flag in {argv}")

    def test_agy_command_auto_and_no_auto(self) -> None:
        spec = BUILTIN_HARNESSES["agy"]
        argv, stdin, fmt = build_harness_command(
            spec, "do task", auto=True, model="gemini", extra_args=("--effort", "high")
        )
        self.assertEqual(
            argv,
            [
                "agy",
                "--mode",
                "auto",
                "--output-format",
                "stream-json",
                "--model",
                "gemini",
                "--effort",
                "high",
                "--print",
                "do task",
            ],
        )
        self.assertIsNone(stdin)
        self.assertEqual(fmt, "agy-stream-json")

        argv_no_auto, _, fmt_no_stream = build_harness_command(
            spec, "do task", auto=False, stream=False
        )
        self.assertEqual(argv_no_auto, ["agy", "--print", "do task"])
        self.assertEqual(fmt_no_stream, "text")

        # Explicit --output-format passthrough disables automatic stream-json injection.
        argv_override, _, fmt_override = build_harness_command(
            spec, "do task", auto=True, extra_args=("--output-format", "text")
        )
        self.assertEqual(
            argv_override,
            ["agy", "--mode", "auto", "--output-format", "text", "--print", "do task"],
        )
        self.assertEqual(fmt_override, "text")

    def test_claude_codex_opencode_commands(self) -> None:
        argv, _, fmt = build_harness_command(BUILTIN_HARNESSES["claude"], "hi", auto=True)
        self.assertEqual(
            argv,
            [
                "claude",
                "--permission-mode",
                "auto",
                "--output-format",
                "stream-json",
                "--verbose",
                "--include-partial-messages",
                "-p",
                "hi",
            ],
        )
        self.assertEqual(fmt, "claude-stream-json")

        argv, _, fmt = build_harness_command(BUILTIN_HARNESSES["codex"], "hi", auto=True)
        self.assertEqual(argv, ["codex", "exec", "--full-auto", "hi"])
        self.assertEqual(fmt, "text")

        argv, _, _ = build_harness_command(BUILTIN_HARNESSES["codex"], "-starts-with-dash", auto=True)
        self.assertEqual(argv, ["codex", "exec", "--full-auto", "--", "-starts-with-dash"])

        argv, _, fmt = build_harness_command(BUILTIN_HARNESSES["opencode"], "hi", auto=True)
        self.assertEqual(argv, ["opencode", "run", "hi"])
        self.assertEqual(fmt, "text")

    def test_stdin_prompt_mode(self) -> None:
        spec = HarnessSpec(name="custom", command=("my-cli",), prompt_mode="stdin")
        argv, stdin, fmt = build_harness_command(spec, "piped prompt", auto=True)
        self.assertEqual(argv, ["my-cli"])
        self.assertEqual(stdin, "piped prompt")
        self.assertEqual(fmt, "text")

    def test_build_subprocess_env_disables_signing_and_preserves_existing(self) -> None:
        base = {
            "PATH": "/usr/bin",
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "user.name",
            "GIT_CONFIG_VALUE_0": "Test User",
        }
        env = build_subprocess_env(base, sign_commits=False)
        self.assertEqual(env["GIT_TERMINAL_PROMPT"], "0")
        self.assertEqual(env["GIT_CONFIG_COUNT"], "3")
        self.assertEqual(env["GIT_CONFIG_KEY_0"], "user.name")
        self.assertEqual(env["GIT_CONFIG_VALUE_0"], "Test User")
        self.assertEqual(env["GIT_CONFIG_KEY_1"], "commit.gpgsign")
        self.assertEqual(env["GIT_CONFIG_VALUE_1"], "false")
        self.assertEqual(env["GIT_CONFIG_KEY_2"], "tag.gpgsign")
        self.assertEqual(env["GIT_CONFIG_VALUE_2"], "false")

        signed_env = build_subprocess_env(base, sign_commits=True)
        self.assertEqual(signed_env, base)

    def test_invalid_git_config_count_raises(self) -> None:
        with self.assertRaises(HarnessError):
            build_subprocess_env({"GIT_CONFIG_COUNT": "nope"}, sign_commits=False)


if __name__ == "__main__":
    unittest.main()
