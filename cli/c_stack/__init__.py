"""c-stack command-line toolkit."""

from pathlib import Path


def repo_root() -> Path:
    """Return the resolved c-stack repository root."""
    return Path(__file__).resolve().parent.parent.parent
