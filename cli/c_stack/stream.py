"""Live terminal rendering and final-response extraction for harness streams."""

from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Any, Mapping, TextIO

SUPPORTED_STREAM_FORMATS = frozenset({"text", "agy-stream-json", "claude-stream-json"})

_PARAM_SUMMARY_KEYS = (
    "CommandLine",
    "command",
    "cmd",
    "TargetFile",
    "AbsolutePath",
    "Path",
    "file_path",
    "path",
    "DirectoryPath",
    "Query",
    "query",
    "Pattern",
    "pattern",
    "Url",
    "url",
    "SearchPath",
)

_RUN_COMMAND_TOOLS = frozenset({"run_command", "Bash", "bash", "shell", "execute_command"})

_ANSI_RESET = "\033[0m"
_ANSI_DIM = "\033[2m"
_ANSI_CYAN = "\033[36m"
_ANSI_GREEN = "\033[32m"
_ANSI_RED = "\033[31m"


def _truncate(text: str, limit: int = 120) -> str:
    single = " ".join(text.split())
    if len(single) <= limit:
        return single
    return single[: limit - 1] + "…"


def _summarize_params(params: Any) -> str:
    if not isinstance(params, Mapping) or not params:
        return ""
    for key in _PARAM_SUMMARY_KEYS:
        value = params.get(key)
        if isinstance(value, str) and value.strip():
            return _truncate(value, 120)
    for key, value in params.items():
        if isinstance(value, str) and value.strip():
            return f"{key}={_truncate(value, 80)}"
    return ""


def _compact_command_output(raw_output: str, *, max_lines: int = 6) -> tuple[str | None, list[str]]:
    """Extract exit status line and a few meaningful output lines from tool output."""
    exit_line: str | None = None
    body_lines: list[str] = []
    in_output = False
    for raw in raw_output.splitlines():
        stripped = raw.strip()
        if not stripped:
            continue
        if stripped.startswith(("Created At:", "Completed At:")):
            continue
        if stripped.startswith("Command exited with code "):
            exit_line = stripped
            continue
        if stripped == "Command output:":
            in_output = True
            continue
        body_lines.append(_truncate(raw.rstrip(), 140))

    # If the output didn't use the structured wrapper, still show a few lines.
    if not in_output and exit_line is None and not body_lines:
        return None, []
    if len(body_lines) > max_lines:
        omitted = len(body_lines) - max_lines
        body_lines = body_lines[:max_lines] + [f"… ({omitted} more lines)"]
    return exit_line, body_lines


@dataclass
class _RendererIO:
    out: TextIO
    log: TextIO | None
    use_color: bool
    at_line_start: bool = True

    def _style(self, code: str, text: str) -> str:
        if not self.use_color:
            return text
        return f"{code}{text}{_ANSI_RESET}"

    def ensure_newline(self) -> None:
        if not self.at_line_start:
            self.out.write("\n")
            self.out.flush()
            if self.log is not None:
                self.log.write("\n")
                self.log.flush()
            self.at_line_start = True

    def write_text(self, text: str) -> None:
        if not text:
            return
        self.out.write(text)
        self.out.flush()
        if self.log is not None:
            self.log.write(text)
            self.log.flush()
        self.at_line_start = text.endswith("\n")

    def write_line(self, plain: str, *, color: str | None = None) -> None:
        self.ensure_newline()
        styled = self._style(color, plain) if color else plain
        self.out.write(styled + "\n")
        self.out.flush()
        if self.log is not None:
            self.log.write(plain + "\n")
            self.log.flush()
        self.at_line_start = True


class StreamProcessor:
    """Base line-by-line processor that renders progress and tracks final text."""

    def __init__(
        self,
        out: TextIO,
        *,
        log: TextIO | None = None,
        use_color: bool = False,
    ) -> None:
        self.io = _RendererIO(out=out, log=log, use_color=use_color)

    def feed_line(self, line: str) -> None:
        raise NotImplementedError

    def finish(self) -> str:
        """Finalize rendering and return the final assistant response text."""
        raise NotImplementedError


class PlainTextProcessor(StreamProcessor):
    """Pass raw text lines directly through to stdout and buffer them."""

    def __init__(
        self,
        out: TextIO,
        *,
        log: TextIO | None = None,
        use_color: bool = False,
    ) -> None:
        super().__init__(out, log=log, use_color=use_color)
        self._chunks: list[str] = []

    def feed_line(self, line: str) -> None:
        self._chunks.append(line)
        self.io.write_text(line)

    def finish(self) -> str:
        return "".join(self._chunks)


class AgyStreamJsonProcessor(StreamProcessor):
    """Render `agy --output-format stream-json` NDJSON events live."""

    def __init__(
        self,
        out: TextIO,
        *,
        log: TextIO | None = None,
        use_color: bool = False,
    ) -> None:
        super().__init__(out, log=log, use_color=use_color)
        self._deltas: list[str] = []
        self._final_response: str | None = None
        self._active_tools: dict[int, str] = {}

    def feed_line(self, line: str) -> None:
        stripped = line.strip()
        if not stripped:
            return
        try:
            payload = json.loads(stripped)
        except json.JSONDecodeError:
            self.io.write_line(stripped)
            return
        if not isinstance(payload, dict):
            self.io.write_line(stripped)
            return

        event = payload.get("event")
        if event == "init":
            self._handle_init(payload)
        elif event == "step_update":
            self._handle_step_update(payload.get("step_update"))
        elif event == "result":
            self._handle_result(payload.get("result"))

    def _handle_init(self, payload: dict[str, Any]) -> None:
        conv_id = str(payload.get("conversation_id") or "")
        short_id = conv_id[:8] if conv_id else "unknown"
        init_obj = payload.get("init") if isinstance(payload.get("init"), dict) else {}
        perm = init_obj.get("permission_mode")
        detail = f" (permission_mode={perm})" if perm else ""
        self.io.write_line(f"● agy session {short_id}{detail}", color=_ANSI_DIM)

    def _handle_step_update(self, update: Any) -> None:
        if not isinstance(update, dict):
            return
        step_type = update.get("step_type")
        state = update.get("state")

        if step_type == "agent_response":
            delta = update.get("text_delta")
            if isinstance(delta, str) and delta:
                self._deltas.append(delta)
                self.io.write_text(delta)
            return

        if step_type == "tool":
            step_index = update.get("step_index")
            tool_info = update.get("tool_info") if isinstance(update.get("tool_info"), dict) else {}
            tool_name = str(update.get("tool_name") or tool_info.get("name") or "tool")
            params = tool_info.get("parameters")

            if state == "ACTIVE":
                summary = _summarize_params(params)
                label = f"▸ {tool_name}: {summary}" if summary else f"▸ {tool_name}"
                if isinstance(step_index, int):
                    # Avoid printing duplicate ACTIVE lines if the same step updates.
                    if self._active_tools.get(step_index) == label:
                        return
                    self._active_tools[step_index] = label
                self.io.write_line(label, color=_ANSI_CYAN)
                return

            if state in ("DONE", "ERROR", "CANCELED"):
                if isinstance(step_index, int) and step_index not in self._active_tools:
                    summary = _summarize_params(params)
                    label = f"▸ {tool_name}: {summary}" if summary else f"▸ {tool_name}"
                    self.io.write_line(label, color=_ANSI_CYAN)
                duration = update.get("duration_seconds")
                dur_str = f" ({duration:.1f}s)" if isinstance(duration, (int, float)) else ""
                raw_output = tool_info.get("output")
                output_str = raw_output if isinstance(raw_output, str) else ""

                exit_line, preview_lines = (
                    _compact_command_output(output_str)
                    if tool_name in _RUN_COMMAND_TOOLS or state != "DONE"
                    else (None, [])
                )
                failed = state != "DONE" or (
                    exit_line is not None and "code 0." not in exit_line
                )
                mark = "✗" if failed else "✓"
                color = _ANSI_RED if failed else _ANSI_GREEN
                suffix = f" — {exit_line}" if exit_line else ""
                self.io.write_line(f"  {mark} {tool_name}{dur_str}{suffix}", color=color)
                for preview in preview_lines:
                    self.io.write_line(f"    {preview}", color=_ANSI_DIM)

    def _handle_result(self, result: Any) -> None:
        if not isinstance(result, dict):
            return
        response = result.get("response")
        if isinstance(response, str):
            self._final_response = response
            if not self._deltas and response:
                self.io.write_text(response)
        self.io.ensure_newline()
        status = result.get("status") or "DONE"
        duration = result.get("duration_seconds")
        usage = result.get("usage") if isinstance(result.get("usage"), dict) else {}
        parts = [f"status={status}"]
        if isinstance(duration, (int, float)):
            parts.append(f"{duration:.1f}s")
        total_tokens = usage.get("total_tokens")
        if isinstance(total_tokens, int):
            parts.append(f"tokens={total_tokens}")
        self.io.write_line(f"● agy finished ({', '.join(parts)})", color=_ANSI_DIM)

    def finish(self) -> str:
        self.io.ensure_newline()
        if self._final_response is not None:
            return self._final_response
        return "".join(self._deltas)


class ClaudeStreamJsonProcessor(StreamProcessor):
    """Render `claude -p --output-format stream-json --verbose` NDJSON events live."""

    def __init__(
        self,
        out: TextIO,
        *,
        log: TextIO | None = None,
        use_color: bool = False,
    ) -> None:
        super().__init__(out, log=log, use_color=use_color)
        self._deltas: list[str] = []
        self._saw_stream_deltas = False
        self._final_response: str | None = None

    def feed_line(self, line: str) -> None:
        stripped = line.strip()
        if not stripped:
            return
        try:
            payload = json.loads(stripped)
        except json.JSONDecodeError:
            self.io.write_line(stripped)
            return
        if not isinstance(payload, dict):
            self.io.write_line(stripped)
            return

        event_type = payload.get("type")
        if event_type == "system" and payload.get("subtype") == "init":
            session_id = str(payload.get("session_id") or "")
            short_id = session_id[:8] if session_id else "unknown"
            model = payload.get("model")
            detail = f" (model={model})" if model else ""
            self.io.write_line(f"● claude session {short_id}{detail}", color=_ANSI_DIM)
            return

        if event_type == "stream_event":
            inner = payload.get("event")
            if isinstance(inner, dict) and inner.get("type") == "content_block_delta":
                delta = inner.get("delta")
                if isinstance(delta, dict) and delta.get("type") == "text_delta":
                    text = delta.get("text")
                    if isinstance(text, str) and text:
                        self._saw_stream_deltas = True
                        self._deltas.append(text)
                        self.io.write_text(text)
            return

        if event_type == "assistant":
            message = payload.get("message")
            content = message.get("content") if isinstance(message, dict) else None
            if isinstance(content, list):
                for block in content:
                    if not isinstance(block, dict):
                        continue
                    btype = block.get("type")
                    if btype == "tool_use":
                        name = str(block.get("name") or "tool")
                        summary = _summarize_params(block.get("input"))
                        label = f"▸ {name}: {summary}" if summary else f"▸ {name}"
                        self.io.write_line(label, color=_ANSI_CYAN)
                    elif btype == "text" and not self._saw_stream_deltas:
                        text = block.get("text")
                        if isinstance(text, str) and text:
                            self._deltas.append(text)
                            self.io.write_text(text)
            return

        if event_type == "user":
            message = payload.get("message")
            content = message.get("content") if isinstance(message, dict) else None
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_result":
                        is_error = bool(block.get("is_error"))
                        mark = "✗" if is_error else "✓"
                        color = _ANSI_RED if is_error else _ANSI_GREEN
                        self.io.write_line(f"  {mark} tool_result", color=color)
                        if is_error and isinstance(block.get("content"), str):
                            for line_text in block["content"].splitlines()[:5]:
                                if line_text.strip():
                                    self.io.write_line(
                                        f"    {_truncate(line_text, 140)}",
                                        color=_ANSI_DIM,
                                    )
            return

        if event_type == "result":
            result_text = payload.get("result")
            if isinstance(result_text, str):
                self._final_response = result_text
                if not self._deltas and result_text:
                    self.io.write_text(result_text)
            self.io.ensure_newline()
            parts: list[str] = []
            subtype = payload.get("subtype")
            if subtype:
                parts.append(str(subtype))
            dur_ms = payload.get("duration_ms")
            if isinstance(dur_ms, (int, float)):
                parts.append(f"{dur_ms / 1000:.1f}s")
            cost = payload.get("total_cost_usd", payload.get("cost_usd"))
            if isinstance(cost, (int, float)):
                parts.append(f"${cost:.4f}")
            detail = f" ({', '.join(parts)})" if parts else ""
            self.io.write_line(f"● claude finished{detail}", color=_ANSI_DIM)

    def finish(self) -> str:
        self.io.ensure_newline()
        if self._final_response is not None:
            return self._final_response
        return "".join(self._deltas)


def create_stream_processor(
    stream_format: str,
    out: TextIO,
    *,
    log: TextIO | None = None,
    use_color: bool = False,
) -> StreamProcessor:
    """Instantiate the stream processor for a given harness stream format."""
    if stream_format == "text":
        return PlainTextProcessor(out, log=log, use_color=use_color)
    if stream_format == "agy-stream-json":
        return AgyStreamJsonProcessor(out, log=log, use_color=use_color)
    if stream_format == "claude-stream-json":
        return ClaudeStreamJsonProcessor(out, log=log, use_color=use_color)
    raise ValueError(f"unsupported stream_format: {stream_format!r}")
