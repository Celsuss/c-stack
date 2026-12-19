"""Tests for c_stack.config."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from c_stack.config import (
    ConfigError,
    DEFAULT_AUTO,
    DEFAULT_HARNESS,
    DEFAULT_MAX_ITERATIONS,
    DEFAULT_SIGN_COMMITS,
    DEFAULT_STOP_TOKEN,
    default_config_path,
    load_config,
)


class ConfigTests(unittest.TestCase):
    def test_default_config_path_precedence(self) -> None:
        self.assertEqual(
            default_config_path({"C_STACK_CONFIG": "/tmp/custom.toml"}),
            Path("/tmp/custom.toml"),
        )
        self.assertEqual(
            default_config_path({"XDG_CONFIG_HOME": "/tmp/xdg"}),
            Path("/tmp/xdg/c-stack/config.toml"),
        )
        self.assertEqual(
            default_config_path({}),
            Path.home() / ".config" / "c-stack" / "config.toml",
        )

    def test_missing_config_returns_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "missing.toml"
            cfg = load_config(missing)
            self.assertIsNone(cfg.source_path)
            self.assertEqual(cfg.harness, DEFAULT_HARNESS)
            self.assertEqual(cfg.loop.max_iterations, DEFAULT_MAX_ITERATIONS)
            self.assertEqual(cfg.loop.stop_token, DEFAULT_STOP_TOKEN)
            self.assertEqual(cfg.loop.auto, DEFAULT_AUTO)
            self.assertEqual(cfg.loop.sign_commits, DEFAULT_SIGN_COMMITS)

            with self.assertRaises(ConfigError):
                load_config(missing, require_exists=True)

    def test_load_custom_config_and_custom_harness(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.toml"
            cfg_path.write_text(
                """
harness = "my-agent"

[loop]
max_iterations = 5
stop_token = "ALL_DONE"
auto = false
sign_commits = true
timeout_seconds = 120
model = "test-model"
harness_args = ["--verbose"]

[harnesses.my-agent]
command = ["my-agent", "exec"]
auto_args = ["--safe-auto"]
prompt_mode = "stdin"
model_flag = "-m"
extra_args = ["--quiet"]

[harnesses.agy]
extra_args = ["--effort", "high"]
""",
                encoding="utf-8",
            )
            cfg = load_config(cfg_path)
            self.assertEqual(cfg.source_path, cfg_path)
            self.assertEqual(cfg.harness, "my-agent")
            self.assertEqual(cfg.loop.max_iterations, 5)
            self.assertEqual(cfg.loop.stop_token, "ALL_DONE")
            self.assertFalse(cfg.loop.auto)
            self.assertTrue(cfg.loop.sign_commits)
            self.assertEqual(cfg.loop.timeout_seconds, 120)
            self.assertEqual(cfg.loop.model, "test-model")
            self.assertEqual(cfg.loop.harness_args, ("--verbose",))

            custom = cfg.harnesses["my-agent"]
            self.assertEqual(custom.command, ("my-agent", "exec"))
            self.assertEqual(custom.auto_args, ("--safe-auto",))
            self.assertEqual(custom.prompt_mode, "stdin")
            self.assertEqual(custom.model_flag, "-m")
            self.assertEqual(custom.extra_args, ("--quiet",))

            # Built-in harness override preserves inherited command/auto_args.
            agy = cfg.harnesses["agy"]
            self.assertEqual(agy.command, ("agy",))
            self.assertEqual(agy.auto_args, ("--mode", "auto"))
            self.assertEqual(agy.extra_args, ("--effort", "high"))

    def test_rejects_unknown_keys_and_invalid_values(self) -> None:
        bad_configs = [
            'unknown_key = "x"\n',
            'harness = "nonexistent"\n',
            "[loop]\nmax_iterations = 0\n",
            "[loop]\nauto = \"yes\"\n",
            "[loop]\nbogus = 1\n",
            '[harnesses.foo]\nauto_args = ["--a"]\n',
            '[harnesses.foo]\ncommand = ["foo"]\nprompt_mode = "invalid"\n',
        ]
        with tempfile.TemporaryDirectory() as tmp:
            for idx, body in enumerate(bad_configs):
                path = Path(tmp) / f"bad-{idx}.toml"
                path.write_text(body, encoding="utf-8")
                with self.subTest(body=body):
                    with self.assertRaises(ConfigError):
                        load_config(path)


if __name__ == "__main__":
    unittest.main()
