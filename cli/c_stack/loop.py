"""Fresh-context agent loop runner for `c-stack loop`."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import os
import shlex
import signal
import subprocess
import sys
import threading
from typing import Mapping, TextIO

from .harnesses import HarnessSpec, build_harness_command, build_subprocess_env
from .stream import create_stream_processor

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_MAX_ITERATIONS = 3
EXIT_LAND_FAILED = 4
EXIT_INTERRUPTED = 130


@dataclass(frozen=True)
class IterationResult:
    returncode: int | None
    output: str
    timed_out: bool = False


def matches_stop_token(output: str, stop_token: str) -> bool:
    """Return True when the last non-empty line equals stop_token."""
    last_line = ""
    for line in reversed(output.splitlines()):
        stripped = line.strip()
        if stripped:
            last_line = stripped
            break
    if not last_line:
        return False

    candidate = last_line
    if len(candidate) >= 2 and candidate[0] == "`" and candidate[-1] == "`":
        candidate = candidate[1:-1].strip()
    return candidate == stop_token


def _signal_process_group(proc: subprocess.Popen[str], sig: int) -> None:
    try:
        os.killpg(proc.pid, sig)
    except ProcessLookupError:
        pass


def _stop_process_group(proc: subprocess.Popen[str]) -> None:
    """Terminate the harness and its descendants, escalating to SIGKILL."""
    _signal_process_group(proc, signal.SIGTERM)
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        _signal_process_group(proc, signal.SIGKILL)
        proc.wait()


def run_iteration(
    argv: list[str],
    *,
    stdin_text: str | None,
    env: Mapping[str, str],
    cwd: Path | None = None,
    timeout_seconds: int = 0,
    stream_format: str = "text",
    stdout_stream: TextIO | None = None,
    stderr_stream: TextIO | None = None,
    log_path: Path | None = None,
) -> IterationResult:
    """Execute one non-interactive harness process while streaming and capturing stdout.

    The harness runs in its own session, so it has no controlling terminal.
    Some harnesses (Claude Code) open ``/dev/tty`` and switch it to raw mode
    even in non-interactive runs, which disables output post-processing and
    turns every rendered newline into a line feed without a carriage return.
    Interrupts and timeouts are forwarded to the whole process group.
    """
    out = sys.stdout if stdout_stream is None else stdout_stream
    err = sys.stderr if stderr_stream is None else stderr_stream

    pipe_stderr = err is not sys.stderr
    proc = subprocess.Popen(
        argv,
        stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE if pipe_stderr else None,
        env=dict(env),
        cwd=str(cwd) if cwd is not None else None,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        start_new_session=True,
    )

    log_handle = log_path.open("w", encoding="utf-8") if log_path is not None else None
    use_color = bool(getattr(out, "isatty", lambda: False)()) and not env.get("NO_COLOR")
    processor = create_stream_processor(
        stream_format,
        out,
        log=log_handle,
        use_color=use_color,
    )

    def _drain_stdout() -> None:
        assert proc.stdout is not None
        try:
            for line in proc.stdout:
                processor.feed_line(line)
        finally:
            proc.stdout.close()

    def _drain_stderr() -> None:
        assert proc.stderr is not None
        try:
            for line in proc.stderr:
                err.write(line)
                err.flush()
        finally:
            proc.stderr.close()

    stdout_reader = threading.Thread(target=_drain_stdout, daemon=True)
    stdout_reader.start()
    stderr_reader: threading.Thread | None = None
    if pipe_stderr:
        stderr_reader = threading.Thread(target=_drain_stderr, daemon=True)
        stderr_reader.start()

    def _join_readers() -> None:
        stdout_reader.join(timeout=5)
        if stderr_reader is not None:
            stderr_reader.join(timeout=5)

    try:
        if stdin_text is not None:
            assert proc.stdin is not None
            try:
                proc.stdin.write(stdin_text)
            except BrokenPipeError:
                pass
            finally:
                proc.stdin.close()

        timeout = timeout_seconds if timeout_seconds > 0 else None
        try:
            returncode = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            _stop_process_group(proc)
            _join_readers()
            return IterationResult(returncode=None, output=processor.finish(), timed_out=True)
        _join_readers()
        final_output = processor.finish()
        return IterationResult(returncode=returncode, output=final_output, timed_out=False)
    except KeyboardInterrupt:
        _stop_process_group(proc)
        _join_readers()
        raise
    finally:
        _join_readers()
        if log_handle is not None:
            log_handle.close()


def format_dry_run(
    *,
    harness: HarnessSpec,
    argv: list[str],
    stdin_text: str | None,
    stream_format: str,
    prompt: str,
    stop_token: str,
    max_iterations: int,
    auto: bool,
    sign_commits: bool,
    timeout_seconds: int,
    until_cmd: str | None,
    log_dir: Path | None,
    worktree_note: str | None = None,
    land_note: str | None = None,
) -> str:
    """Format a human-readable summary of a planned loop without running it."""
    # Replace the rendered prompt argument in the command preview so long
    # prompts stay readable; the full prompt is shown below.
    display_argv = [
        "<prompt>" if stdin_text is None and arg == prompt else arg
        for arg in argv
    ]
    lines = [
        f"harness:        {harness.name}",
        f"auto:           {str(auto).lower()}",
        f"sign_commits:   {str(sign_commits).lower()}",
        f"max_iterations: {max_iterations}",
        f"stop_token:     {stop_token}",
        f"timeout:        {timeout_seconds}s" if timeout_seconds else "timeout:        none",
        f"prompt_mode:    {harness.prompt_mode}",
        f"stream_format:  {stream_format}",
        f"command:        {shlex.join(display_argv)}",
    ]
    if until_cmd:
        lines.append(f"until_cmd:      {until_cmd}")
    if log_dir is not None:
        lines.append(f"log_dir:        {log_dir}")
    if worktree_note is not None:
        lines.append(f"worktree:       {worktree_note}")
    if land_note is not None:
        lines.append(f"land:           {land_note}")
    if not sign_commits:
        lines.append(
            "git_env:        commit.gpgsign=false, tag.gpgsign=false, GIT_TERMINAL_PROMPT=0"
        )
    lines.append("")
    lines.append("--- rendered prompt ---")
    lines.append(prompt.rstrip("\n"))
    return "\n".join(lines) + "\n"


def run_loop(
    *,
    harness: HarnessSpec,
    prompt: str,
    stop_token: str,
    max_iterations: int,
    auto: bool = True,
    sign_commits: bool = False,
    model: str | None = None,
    extra_args: tuple[str, ...] = (),
    timeout_seconds: int = 0,
    until_cmd: str | None = None,
    log_dir: Path | None = None,
    stream: bool = True,
    dry_run: bool = False,
    cwd: Path | None = None,
    worktree_note: str | None = None,
    land_note: str | None = None,
    base_env: Mapping[str, str] | None = None,
    stdout_stream: TextIO | None = None,
    stderr_stream: TextIO | None = None,
) -> int:
    """Run prompt iterations until stop_token matches, until_cmd succeeds, or cap is hit."""
    out = sys.stdout if stdout_stream is None else stdout_stream
    err = sys.stderr if stderr_stream is None else stderr_stream

    argv, stdin_text, effective_stream_format = build_harness_command(
        harness,
        prompt,
        auto=auto,
        model=model,
        extra_args=extra_args,
        stream=stream,
    )

    if dry_run:
        out.write(
            format_dry_run(
                harness=harness,
                argv=argv,
                stdin_text=stdin_text,
                stream_format=effective_stream_format,
                prompt=prompt,
                stop_token=stop_token,
                max_iterations=max_iterations,
                auto=auto,
                sign_commits=sign_commits,
                timeout_seconds=timeout_seconds,
                until_cmd=until_cmd,
                log_dir=log_dir,
                worktree_note=worktree_note,
                land_note=land_note,
            )
        )
        out.flush()
        return EXIT_OK

    env = build_subprocess_env(base_env, sign_commits=sign_commits)
    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)

    try:
        for iteration in range(1, max_iterations + 1):
            if until_cmd is not None:
                check = subprocess.run(
                    until_cmd,
                    shell=True,
                    env=env,
                    cwd=str(cwd) if cwd is not None else None,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                if check.returncode == 0:
                    err.write(
                        f"[c-stack loop] --until-cmd succeeded before iteration "
                        f"{iteration}; stopping.\n"
                    )
                    err.flush()
                    return EXIT_OK

            err.write(
                f"[c-stack loop] iteration {iteration}/{max_iterations} "
                f"(harness={harness.name}, stop_token={stop_token})\n"
            )
            err.flush()

            log_path = (
                log_dir / f"iteration-{iteration:03d}.log"
                if log_dir is not None
                else None
            )
            try:
                result = run_iteration(
                    argv,
                    stdin_text=stdin_text,
                    env=env,
                    cwd=cwd,
                    timeout_seconds=timeout_seconds,
                    stream_format=effective_stream_format,
                    stdout_stream=out,
                    stderr_stream=err,
                    log_path=log_path,
                )
            except FileNotFoundError:
                err.write(
                    f"[c-stack loop] error: harness command not found: {argv[0]!r}\n"
                )
                err.flush()
                return EXIT_ERROR

            if effective_stream_format == "text" and result.output and not result.output.endswith("\n"):
                out.write("\n")
                out.flush()

            if result.timed_out:
                err.write(
                    f"[c-stack loop] iteration {iteration} timed out after "
                    f"{timeout_seconds}s; stopping.\n"
                )
                err.flush()
                return EXIT_ERROR

            if result.returncode != 0:
                err.write(
                    f"[c-stack loop] iteration {iteration} failed with exit code "
                    f"{result.returncode}; stopping.\n"
                )
                err.flush()
                return EXIT_ERROR

            if matches_stop_token(result.output, stop_token):
                err.write(
                    f"[c-stack loop] stop token {stop_token!r} matched on "
                    f"iteration {iteration}; done.\n"
                )
                err.flush()
                return EXIT_OK

        err.write(
            f"[c-stack loop] reached max iterations ({max_iterations}) "
            f"without matching stop token {stop_token!r}.\n"
        )
        err.flush()
        return EXIT_MAX_ITERATIONS
    except KeyboardInterrupt:
        err.write("\n[c-stack loop] interrupted.\n")
        err.flush()
        return EXIT_INTERRUPTED
