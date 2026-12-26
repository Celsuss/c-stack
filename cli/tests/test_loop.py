"""Tests for c_stack.loop."""

from __future__ import annotations

import io
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

from c_stack.harnesses import HarnessSpec
from c_stack.loop import (
    EXIT_ERROR,
    EXIT_MAX_ITERATIONS,
    EXIT_OK,
    matches_stop_token,
    run_iteration,
    run_loop,
)


def _write_fake_harness(directory: Path, script_body: str) -> Path:
    script = directory / "fake_harness.py"
    script.write_text(script_body, encoding="utf-8")
    return script


class LoopTests(unittest.TestCase):
    def test_matches_stop_token_final_line_only(self) -> None:
        self.assertTrue(matches_stop_token("All done.\n\nEPIC_DONE\n\n", "EPIC_DONE"))
        self.assertTrue(matches_stop_token("All done.\n`EPIC_DONE`\n", "EPIC_DONE"))
        self.assertTrue(matches_stop_token("No tasks left.\n0\n", "0"))
        self.assertFalse(matches_stop_token("0 errors, 10 tests passed.\n", "0"))
        self.assertFalse(matches_stop_token("EPIC_DONE\nstill talking\n", "EPIC_DONE"))
        self.assertFalse(matches_stop_token("   \n\n", "0"))

    def test_loop_stops_when_token_matches_and_logs_iterations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            counter = root / "count.txt"
            log_dir = root / "logs"
            script = _write_fake_harness(
                root,
                f"""
import os, sys
from pathlib import Path
counter = Path({str(counter)!r})
n = int(counter.read_text()) + 1 if counter.exists() else 1
counter.write_text(str(n))
# Verify commit signing override is present in environment.
assert os.environ.get("GIT_TERMINAL_PROMPT") == "0"
assert os.environ.get("GIT_CONFIG_KEY_0") == "commit.gpgsign"
assert os.environ.get("GIT_CONFIG_VALUE_0") == "false"
print(f"iteration {{n}} prompt={{sys.argv[-1]}}")
if n == 3:
    print("0")
""",
            )
            spec = HarnessSpec(
                name="fake",
                command=(sys.executable, str(script)),
                prompt_mode="arg",
            )
            out = io.StringIO()
            err = io.StringIO()
            code = run_loop(
                harness=spec,
                prompt="do work",
                stop_token="0",
                max_iterations=5,
                log_dir=log_dir,
                base_env={"PATH": os.environ.get("PATH", "")},
                stdout_stream=out,
                stderr_stream=err,
            )
            self.assertEqual(code, EXIT_OK)
            self.assertEqual(counter.read_text(), "3")
            self.assertIn("iteration 3 prompt=do work", out.getvalue())
            self.assertTrue((log_dir / "iteration-001.log").is_file())
            self.assertTrue((log_dir / "iteration-003.log").is_file())
            self.assertFalse((log_dir / "iteration-004.log").exists())

    def test_loop_hits_max_iterations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = _write_fake_harness(root, 'print("still working")\n')
            spec = HarnessSpec(name="fake", command=(sys.executable, str(script)))
            out, err = io.StringIO(), io.StringIO()
            code = run_loop(
                harness=spec,
                prompt="go",
                stop_token="DONE",
                max_iterations=2,
                stdout_stream=out,
                stderr_stream=err,
            )
            self.assertEqual(code, EXIT_MAX_ITERATIONS)
            self.assertIn("reached max iterations (2)", err.getvalue())

    def test_loop_stops_on_nonzero_exit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = _write_fake_harness(root, "import sys; print('boom'); sys.exit(42)\n")
            spec = HarnessSpec(name="fake", command=(sys.executable, str(script)))
            out, err = io.StringIO(), io.StringIO()
            code = run_loop(
                harness=spec,
                prompt="go",
                stop_token="DONE",
                max_iterations=5,
                stdout_stream=out,
                stderr_stream=err,
            )
            self.assertEqual(code, EXIT_ERROR)
            self.assertIn("failed with exit code 42", err.getvalue())

    def test_loop_stops_on_timeout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = _write_fake_harness(root, "import time; time.sleep(10)\n")
            spec = HarnessSpec(name="fake", command=(sys.executable, str(script)))
            out, err = io.StringIO(), io.StringIO()
            code = run_loop(
                harness=spec,
                prompt="go",
                stop_token="DONE",
                max_iterations=3,
                timeout_seconds=1,
                stdout_stream=out,
                stderr_stream=err,
            )
            self.assertEqual(code, EXIT_ERROR)
            self.assertIn("timed out", err.getvalue())

    def test_harness_runs_detached_from_controlling_terminal(self) -> None:
        # Harnesses such as Claude Code switch /dev/tty to raw mode, which
        # breaks newline rendering, so the child must not share our session.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = _write_fake_harness(
                root,
                "import os\n"
                "print(os.getsid(0), os.getpgid(0), os.getpid())\n",
            )
            result = run_iteration(
                [sys.executable, str(script)],
                stdin_text=None,
                env=os.environ,
                stdout_stream=io.StringIO(),
                stderr_stream=io.StringIO(),
            )
            self.assertEqual(result.returncode, 0)
            sid, pgid, pid = (int(v) for v in result.output.split())
            self.assertNotEqual(sid, os.getsid(0))
            self.assertEqual(sid, pid)
            self.assertEqual(pgid, pid)

    def test_timeout_stops_harness_descendants(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pid_file = root / "grandchild.pid"
            script = _write_fake_harness(
                root,
                "import subprocess, sys, time\n"
                "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
                f"open({str(pid_file)!r}, 'w').write(str(child.pid))\n"
                "time.sleep(30)\n",
            )
            result = run_iteration(
                [sys.executable, str(script)],
                stdin_text=None,
                env=os.environ,
                timeout_seconds=1,
                stdout_stream=io.StringIO(),
                stderr_stream=io.StringIO(),
            )
            self.assertTrue(result.timed_out)
            grandchild = int(pid_file.read_text(encoding="utf-8"))
            # The grandchild is reparented away from us, so poll for its exit.
            for _ in range(50):
                try:
                    os.kill(grandchild, 0)
                except ProcessLookupError:
                    break
                time.sleep(0.1)
            else:
                os.kill(grandchild, 9)
                self.fail("grandchild process survived the harness timeout")

    def test_loop_until_cmd_short_circuits_before_running_harness(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            marker = root / "ran.txt"
            script = _write_fake_harness(
                root,
                f"from pathlib import Path; Path({str(marker)!r}).write_text('yes')\n",
            )
            spec = HarnessSpec(name="fake", command=(sys.executable, str(script)))
            out, err = io.StringIO(), io.StringIO()
            code = run_loop(
                harness=spec,
                prompt="go",
                stop_token="DONE",
                max_iterations=3,
                until_cmd="true",
                stdout_stream=out,
                stderr_stream=err,
            )
            self.assertEqual(code, EXIT_OK)
            self.assertFalse(marker.exists())
            self.assertIn("--until-cmd succeeded", err.getvalue())

    def test_loop_stdin_prompt_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = _write_fake_harness(
                root,
                "import sys; text = sys.stdin.read(); assert text == 'hello stdin'; print('DONE')\n",
            )
            spec = HarnessSpec(
                name="fake-stdin",
                command=(sys.executable, str(script)),
                prompt_mode="stdin",
            )
            out, err = io.StringIO(), io.StringIO()
            code = run_loop(
                harness=spec,
                prompt="hello stdin",
                stop_token="DONE",
                max_iterations=2,
                stdout_stream=out,
                stderr_stream=err,
            )
            self.assertEqual(code, EXIT_OK)

    def test_dry_run_prints_plan_without_executing(self) -> None:
        spec = HarnessSpec(
            name="agy",
            command=("definitely-not-a-real-binary",),
            auto_args=("--mode", "auto"),
            prompt_flag="--print",
        )
        out, err = io.StringIO(), io.StringIO()
        code = run_loop(
            harness=spec,
            prompt="Check things\n",
            stop_token="EPIC_DONE",
            max_iterations=10,
            dry_run=True,
            stdout_stream=out,
            stderr_stream=err,
        )
        self.assertEqual(code, EXIT_OK)
        text = out.getvalue()
        self.assertIn("harness:        agy", text)
        self.assertIn("stop_token:     EPIC_DONE", text)
        self.assertIn("commit.gpgsign=false", text)
        self.assertIn("Check things", text)


if __name__ == "__main__":
    unittest.main()
