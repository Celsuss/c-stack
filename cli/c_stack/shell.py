"""Running project-defined shell commands (worktree setup, landing checks)."""

from __future__ import annotations

import collections
from pathlib import Path
import subprocess
from typing import Mapping, TextIO

from .loop import _stop_process_group

OUTPUT_TAIL_LINES = 200
EXIT_COMMAND_NOT_FOUND = 127


def run_shell(
    command: str,
    cwd: Path,
    env: Mapping[str, str],
    out: TextIO,
) -> tuple[int, str]:
    """Run command with the shell in cwd, streaming its output and keeping the tail."""
    proc = subprocess.Popen(
        command,
        shell=True,
        cwd=str(cwd),
        env=dict(env),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        start_new_session=True,
    )
    tail: collections.deque[str] = collections.deque(maxlen=OUTPUT_TAIL_LINES)
    assert proc.stdout is not None
    try:
        with proc.stdout:
            for line in proc.stdout:
                out.write(line)
                out.flush()
                tail.append(line)
        returncode = proc.wait()
    except KeyboardInterrupt:
        _stop_process_group(proc)
        raise
    return returncode, "".join(tail)
