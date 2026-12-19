"""Tests for c_stack.stream live progress rendering and response extraction."""

from __future__ import annotations

import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

from c_stack.harnesses import HarnessSpec
from c_stack.loop import EXIT_OK, matches_stop_token, run_loop
from c_stack.stream import (
    AgyStreamJsonProcessor,
    ClaudeStreamJsonProcessor,
)


class StreamTests(unittest.TestCase):
    def test_agy_stream_json_renders_tools_and_extracts_final_response(self) -> None:
        out = io.StringIO()
        log = io.StringIO()
        proc = AgyStreamJsonProcessor(out, log=log, use_color=False)

        events = [
            {
                "event": "init",
                "conversation_id": "8caa104f-c236-4a31-8482-bf630d3ca21b",
                "init": {"permission_mode": "request-review"},
            },
            {
                "event": "step_update",
                "step_update": {
                    "step_index": 2,
                    "state": "ACTIVE",
                    "step_type": "tool",
                    "tool_name": "run_command",
                    "tool_info": {
                        "name": "run_command",
                        "parameters": {"CommandLine": "bd ready"},
                    },
                },
            },
            {
                "event": "step_update",
                "step_update": {
                    "step_index": 2,
                    "state": "DONE",
                    "step_type": "tool",
                    "tool_name": "run_command",
                    "duration_seconds": 0.45,
                    "tool_info": {
                        "name": "run_command",
                        "parameters": {"CommandLine": "bd ready"},
                        "output": (
                            "Created At: 2026-12-19T14:09:04+01:00\n"
                            "Completed At: 2026-12-19T14:09:04+01:00\n"
                            "Command exited with code 0.\n\n"
                            "Command output:\nNo ready tasks\n"
                        ),
                    },
                },
            },
            {
                "event": "step_update",
                "step_update": {
                    "step_index": 3,
                    "state": "ACTIVE",
                    "step_type": "agent_response",
                    "text_delta": "Nothing left.\n\n",
                },
            },
            {
                "event": "step_update",
                "step_update": {
                    "step_index": 3,
                    "state": "DONE",
                    "step_type": "agent_response",
                    "text_delta": "EPIC_DONE\n",
                },
            },
            {
                "event": "result",
                "result": {
                    "status": "SUCCESS",
                    "response": "Nothing left.\n\nEPIC_DONE\n",
                    "duration_seconds": 3.2,
                    "usage": {"total_tokens": 1234},
                },
            },
        ]
        for ev in events:
            proc.feed_line(json.dumps(ev) + "\n")

        final = proc.finish()
        self.assertTrue(matches_stop_token(final, "EPIC_DONE"))

        rendered = out.getvalue()
        self.assertIn("● agy session 8caa104f (permission_mode=request-review)", rendered)
        self.assertIn("▸ run_command: bd ready", rendered)
        self.assertIn("✓ run_command (0.5s) — Command exited with code 0.", rendered)
        self.assertIn("No ready tasks", rendered)
        self.assertIn("Nothing left.", rendered)
        self.assertIn("● agy finished (status=SUCCESS, 3.2s, tokens=1234)", rendered)
        self.assertEqual(rendered, log.getvalue())

    def test_claude_stream_json_renders_tools_and_extracts_result(self) -> None:
        out = io.StringIO()
        proc = ClaudeStreamJsonProcessor(out, use_color=False)

        events = [
            {"type": "system", "subtype": "init", "session_id": "abcdef123456", "model": "claude-sonnet"},
            {
                "type": "assistant",
                "message": {
                    "content": [
                        {"type": "tool_use", "name": "Bash", "input": {"command": "pytest -q"}},
                    ]
                },
            },
            {
                "type": "user",
                "message": {
                    "content": [
                        {"type": "tool_result", "is_error": False, "content": "ok"},
                    ]
                },
            },
            {
                "type": "stream_event",
                "event": {
                    "type": "content_block_delta",
                    "delta": {"type": "text_delta", "text": "All passed.\nDONE\n"},
                },
            },
            {
                "type": "result",
                "subtype": "success",
                "result": "All passed.\nDONE\n",
                "duration_ms": 2500,
                "total_cost_usd": 0.0123,
            },
        ]
        for ev in events:
            proc.feed_line(json.dumps(ev) + "\n")

        final = proc.finish()
        self.assertTrue(matches_stop_token(final, "DONE"))
        rendered = out.getvalue()
        self.assertIn("● claude session abcdef12 (model=claude-sonnet)", rendered)
        self.assertIn("▸ Bash: pytest -q", rendered)
        self.assertIn("✓ tool_result", rendered)
        self.assertIn("All passed.", rendered)
        self.assertIn("● claude finished (success, 2.5s, $0.0123)", rendered)

    def test_run_loop_with_agy_stream_json_subprocess(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            log_dir = root / "logs"
            script = root / "mock_agy.py"
            script.write_text(
                """
import json
events = [
    {"event": "init", "conversation_id": "11112222-3333", "init": {}},
    {"event": "step_update", "step_update": {"step_index": 1, "state": "ACTIVE", "step_type": "tool", "tool_name": "view_file", "tool_info": {"name": "view_file", "parameters": {"AbsolutePath": "README.md"}}}},
    {"event": "step_update", "step_update": {"step_index": 1, "state": "DONE", "step_type": "tool", "tool_name": "view_file", "duration_seconds": 0.1, "tool_info": {"name": "view_file", "output": "big file contents"}}},
    {"event": "step_update", "step_update": {"step_index": 2, "state": "DONE", "step_type": "agent_response", "text_delta": "Finished.\\nEPIC_DONE\\n"}},
    {"event": "result", "result": {"status": "SUCCESS", "response": "Finished.\\nEPIC_DONE\\n", "duration_seconds": 1.0}},
]
for ev in events:
    print(json.dumps(ev), flush=True)
""",
                encoding="utf-8",
            )
            spec = HarnessSpec(
                name="agy-mock",
                command=(sys.executable, str(script)),
                stream_format="agy-stream-json",
            )
            out, err = io.StringIO(), io.StringIO()
            code = run_loop(
                harness=spec,
                prompt="check",
                stop_token="EPIC_DONE",
                max_iterations=3,
                log_dir=log_dir,
                stdout_stream=out,
                stderr_stream=err,
            )
            self.assertEqual(code, EXIT_OK, err.getvalue())
            self.assertIn("▸ view_file: README.md", out.getvalue())
            self.assertIn("✓ view_file (0.1s)", out.getvalue())
            self.assertNotIn("big file contents", out.getvalue())
            self.assertTrue((log_dir / "iteration-001.log").is_file())
            self.assertIn("▸ view_file: README.md", (log_dir / "iteration-001.log").read_text())


if __name__ == "__main__":
    unittest.main()
