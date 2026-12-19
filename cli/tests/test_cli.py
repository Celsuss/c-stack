"""End-to-end CLI tests for c_stack.main and the executable entrypoint."""

from __future__ import annotations

import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from c_stack import repo_root
from c_stack.loop import EXIT_OK, EXIT_USAGE
from c_stack.main import main


class CliTests(unittest.TestCase):
    def test_loop_template_default_and_config_harness_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = root / "config.toml"
            cfg.write_text('harness = "codex"\n[loop]\nmax_iterations = 4\n', encoding="utf-8")

            # Uses config harness (codex) and template stop token (EPIC_DONE).
            out, err = io.StringIO(), io.StringIO()
            code = main(
                ["--config", str(cfg), "loop", "beads-epic", "-v", "epic=Skycarve-82m", "--dry-run"],
                env={},
                stdout_stream=out,
                stderr_stream=err,
            )
            self.assertEqual(code, EXIT_OK, err.getvalue())
            text = out.getvalue()
            self.assertIn("harness:        codex", text)
            self.assertIn("max_iterations: 4", text)
            self.assertIn("stop_token:     EPIC_DONE", text)
            self.assertIn("codex exec --full-auto '<prompt>'", text)
            self.assertIn("Skycarve-82m", text)

            # CLI --harness overrides config; -- passthrough forwards extra flags.
            out2, err2 = io.StringIO(), io.StringIO()
            code2 = main(
                [
                    "--config",
                    str(cfg),
                    "loop",
                    "beads-epic",
                    "-v",
                    "epic=Skycarve-82m",
                    "--harness",
                    "agy",
                    "--dry-run",
                    "--",
                    "--effort",
                    "high",
                ],
                env={},
                stdout_stream=out2,
                stderr_stream=err2,
            )
            self.assertEqual(code2, EXIT_OK, err2.getvalue())
            self.assertIn(
                "agy --mode auto --output-format stream-json --effort high --print '<prompt>'",
                out2.getvalue(),
            )

    def test_adhoc_prompt_modes_and_mutual_exclusion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            prompt_file = Path(tmp) / "p.txt"
            prompt_file.write_text("From file. Output 0.\n", encoding="utf-8")

            # Inline --prompt
            out, err = io.StringIO(), io.StringIO()
            code = main(
                ["loop", "--prompt", "Inline prompt", "--stop-token", "0", "--dry-run"],
                env={},
                stdout_stream=out,
                stderr_stream=err,
            )
            self.assertEqual(code, EXIT_OK, err.getvalue())
            self.assertIn("stop_token:     0", out.getvalue())
            self.assertIn("Inline prompt", out.getvalue())

            # --prompt-file
            out, err = io.StringIO(), io.StringIO()
            code = main(
                ["loop", "--prompt-file", str(prompt_file), "--dry-run"],
                env={},
                stdout_stream=out,
                stderr_stream=err,
            )
            self.assertEqual(code, EXIT_OK, err.getvalue())
            self.assertIn("From file. Output 0.", out.getvalue())

            # --prompt-stdin
            out, err = io.StringIO(), io.StringIO()
            code = main(
                ["loop", "--prompt-stdin", "--dry-run"],
                env={},
                stdin_stream=io.StringIO("From stdin\n"),
                stdout_stream=out,
                stderr_stream=err,
            )
            self.assertEqual(code, EXIT_OK, err.getvalue())
            self.assertIn("From stdin", out.getvalue())

            # Cannot mix template and --prompt
            out, err = io.StringIO(), io.StringIO()
            code = main(
                ["loop", "beads-epic", "--prompt", "nope"],
                env={},
                stdout_stream=out,
                stderr_stream=err,
            )
            self.assertEqual(code, EXIT_USAGE)

            # Missing both template and --prompt*
            out, err = io.StringIO(), io.StringIO()
            code = main(["loop"], env={}, stdout_stream=out, stderr_stream=err)
            self.assertEqual(code, EXIT_USAGE)

    def test_prompts_and_config_subcommands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "c-stack" / "config.toml"

            out, err = io.StringIO(), io.StringIO()
            self.assertEqual(
                main(["prompts"], env={}, stdout_stream=out, stderr_stream=err),
                EXIT_OK,
            )
            self.assertIn("beads-epic", out.getvalue())

            out, err = io.StringIO(), io.StringIO()
            self.assertEqual(
                main(
                    ["prompts", "show", "beads-epic", "-v", "epic=Demo-1"],
                    env={},
                    stdout_stream=out,
                    stderr_stream=err,
                ),
                EXIT_OK,
            )
            self.assertIn("Demo-1", out.getvalue())

            # config init + show + path
            out, err = io.StringIO(), io.StringIO()
            self.assertEqual(
                main(["--config", str(cfg), "config", "init"], env={}, stdout_stream=out, stderr_stream=err),
                EXIT_OK,
            )
            self.assertTrue(cfg.is_file())

            # Second init without --force fails
            out, err = io.StringIO(), io.StringIO()
            self.assertEqual(
                main(["--config", str(cfg), "config", "init"], env={}, stdout_stream=out, stderr_stream=err),
                EXIT_USAGE,
            )

            out, err = io.StringIO(), io.StringIO()
            self.assertEqual(
                main(["--config", str(cfg), "config", "show"], env={}, stdout_stream=out, stderr_stream=err),
                EXIT_OK,
            )
            self.assertIn("harness:        agy", out.getvalue())
            self.assertIn("(loaded)", out.getvalue())

    def test_symlinked_executable_works_from_another_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp) / "bin"
            work_dir = Path(tmp) / "other-project"
            bin_dir.mkdir()
            work_dir.mkdir()
            link = bin_dir / "c-stack"
            link.symlink_to(repo_root() / "cli" / "c-stack")

            proc = subprocess.run(
                [
                    str(link),
                    "loop",
                    "beads-epic",
                    "-v",
                    "epic=Test-99",
                    "--dry-run",
                ],
                cwd=work_dir,
                env={
                    "PATH": os.environ.get("PATH", ""),
                    "HOME": tmp,
                },
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("Test-99", proc.stdout)
            self.assertIn("harness:        agy", proc.stdout)


if __name__ == "__main__":
    unittest.main()
