"""MCP server exposing Forgejo issues ("tickets") and their labels ("tags")."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable
from contextlib import asynccontextmanager
from typing import Any, Literal, TypeVar

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from forgejo_mcp.client import ForgejoClient, ForgejoError, Settings

T = TypeVar("T")

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=True)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=True)
IDEMPOTENT_WRITE = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=True
)

_client: ForgejoClient | None = None
_settings: Settings | None = None


def set_client(client: ForgejoClient | None) -> None:
    """Install the client used by tools (the lifespan does this; tests may too)."""
    global _client
    _client = client


def client() -> ForgejoClient:
    if _client is None:
        raise ToolError("Forgejo client is not configured")
    return _client


@asynccontextmanager
async def lifespan(_server: MCPServer) -> AsyncIterator[None]:
    if _client is not None or _settings is None:  # Pre-installed client (tests).
        yield
        return
    forgejo = ForgejoClient(_settings)
    set_client(forgejo)
    try:
        yield
    finally:
        set_client(None)
        await forgejo.aclose()


mcp = MCPServer(
    "forgejo",
    instructions=(
        "Read and manage issues (tickets) in a self-hosted Forgejo instance. "
        "Repositories are addressed by owner and repo name; issues by number. "
        "Labels are the ticket tags and are referenced by name."
    ),
    lifespan=lifespan,
)


async def _call(awaitable: Awaitable[T]) -> T:
    try:
        return await awaitable
    except ForgejoError as exc:
        raise ToolError(str(exc)) from exc


def _label(label: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": label.get("id"),
        "name": label.get("name"),
        "color": label.get("color"),
        "description": label.get("description") or "",
    }


def _user(user: dict[str, Any] | None) -> str | None:
    return user.get("login") if user else None


def _issue(issue: dict[str, Any], *, include_body: bool = True) -> dict[str, Any]:
    result: dict[str, Any] = {
        "number": issue.get("number"),
        "title": issue.get("title"),
        "state": issue.get("state"),
        "labels": [label.get("name") for label in issue.get("labels") or []],
        "author": _user(issue.get("user")),
        "assignees": [_user(a) for a in issue.get("assignees") or []],
        "milestone": (issue.get("milestone") or {}).get("title"),
        "comments": issue.get("comments", 0),
        "created_at": issue.get("created_at"),
        "updated_at": issue.get("updated_at"),
        "closed_at": issue.get("closed_at"),
        "url": issue.get("html_url"),
    }
    if issue.get("pull_request"):
        result["is_pull_request"] = True
    if include_body:
        result["body"] = issue.get("body") or ""
    return result


async def _resolve_labels(owner: str, repo: str, names: list[str]) -> list[int]:
    """Map label names to IDs, matching exactly first and then case-insensitively."""
    available = await _call(client().available_labels(owner, repo))
    ids: list[int] = []
    unknown: list[str] = []
    for name in names:
        exact = [label for label in available if label["name"] == name]
        folded = [label for label in available if label["name"].casefold() == name.casefold()]
        matches = exact or folded
        if len(matches) != 1:
            unknown.append(name)
            continue
        if matches[0]["id"] not in ids:
            ids.append(matches[0]["id"])
    if unknown:
        known = ", ".join(sorted(label["name"] for label in available)) or "(none)"
        raise ToolError(
            f"Unknown or ambiguous label(s): {', '.join(unknown)}. Available labels: {known}"
        )
    return ids


@mcp.tool(annotations=READ_ONLY)
async def list_issues(
    owner: str,
    repo: str,
    state: Literal["open", "closed", "all"] = "open",
    labels: list[str] | None = None,
    query: str | None = None,
    page: int = 1,
    limit: int = 20,
) -> dict[str, Any]:
    """List issues (not pull requests) in a repository, newest first.

    Filter by state, by label names (issues must have all of them), or by a
    keyword query. Bodies are omitted; use get_issue for full details.
    """
    if page < 1 or not 1 <= limit <= 50:
        raise ToolError("page must be >= 1 and limit between 1 and 50")
    issues = await _call(
        client().list_issues(
            owner, repo, state=state, labels=labels, query=query, page=page, limit=limit
        )
    )
    return {
        "page": page,
        "has_more": len(issues) == limit,
        "issues": [_issue(i, include_body=False) for i in issues],
    }


@mcp.tool(annotations=READ_ONLY)
async def get_issue(
    owner: str, repo: str, number: int, include_comments: bool = True
) -> dict[str, Any]:
    """Get one issue with its full body and, optionally, its comments."""
    issue = _issue(await _call(client().get_issue(owner, repo, number)))
    if include_comments:
        comments = await _call(client().list_comments(owner, repo, number))
        issue["comment_list"] = [
            {
                "id": c.get("id"),
                "author": _user(c.get("user")),
                "created_at": c.get("created_at"),
                "updated_at": c.get("updated_at"),
                "body": c.get("body") or "",
            }
            for c in comments
        ]
    return issue


@mcp.tool(annotations=READ_ONLY)
async def list_labels(owner: str, repo: str) -> list[dict[str, Any]]:
    """List labels (tags) usable on issues in a repository, including org labels."""
    return [_label(label) for label in await _call(client().available_labels(owner, repo))]


@mcp.tool(annotations=WRITE)
async def create_issue(
    owner: str, repo: str, title: str, body: str = "", labels: list[str] | None = None
) -> dict[str, Any]:
    """Create an issue. Labels must already exist in the repository or its org."""
    if not title.strip():
        raise ToolError("title must not be empty")
    payload: dict[str, Any] = {"title": title, "body": body}
    if labels:
        payload["labels"] = await _resolve_labels(owner, repo, labels)
    return _issue(await _call(client().create_issue(owner, repo, payload)))


@mcp.tool(annotations=IDEMPOTENT_WRITE)
async def update_issue(
    owner: str, repo: str, number: int, title: str | None = None, body: str | None = None
) -> dict[str, Any]:
    """Change an issue's title and/or body. Omitted fields are left unchanged."""
    payload: dict[str, Any] = {}
    if title is not None:
        if not title.strip():
            raise ToolError("title must not be empty")
        payload["title"] = title
    if body is not None:
        payload["body"] = body
    if not payload:
        raise ToolError("Provide title and/or body to change")
    return _issue(await _call(client().edit_issue(owner, repo, number, payload)))


@mcp.tool(annotations=IDEMPOTENT_WRITE)
async def add_issue_labels(
    owner: str, repo: str, number: int, labels: list[str]
) -> dict[str, Any]:
    """Add labels to an issue, keeping its existing labels."""
    if not labels:
        raise ToolError("labels must not be empty")
    ids = await _resolve_labels(owner, repo, labels)
    current = await _call(client().add_issue_labels(owner, repo, number, ids))
    return {"number": number, "labels": [label["name"] for label in current or []]}


@mcp.tool(annotations=IDEMPOTENT_WRITE)
async def remove_issue_labels(
    owner: str, repo: str, number: int, labels: list[str]
) -> dict[str, Any]:
    """Remove labels from an issue. Labels the issue does not have are ignored."""
    if not labels:
        raise ToolError("labels must not be empty")
    wanted = {name.casefold() for name in labels}
    issue = await _call(client().get_issue(owner, repo, number))
    for label in issue.get("labels") or []:
        if label["name"].casefold() in wanted:
            await _call(client().remove_issue_label(owner, repo, number, label["id"]))
    remaining = await _call(client().get_issue(owner, repo, number))
    return {"number": number, "labels": [label["name"] for label in remaining.get("labels") or []]}


@mcp.tool(annotations=IDEMPOTENT_WRITE)
async def set_issue_labels(
    owner: str, repo: str, number: int, labels: list[str]
) -> dict[str, Any]:
    """Replace all labels on an issue with exactly these (empty list clears them)."""
    ids = await _resolve_labels(owner, repo, labels) if labels else []
    current = await _call(client().replace_issue_labels(owner, repo, number, ids))
    return {"number": number, "labels": [label["name"] for label in current or []]}


def main() -> None:
    global _settings
    try:
        _settings = Settings.from_env()
    except ForgejoError as exc:
        raise SystemExit(f"forgejo-mcp: {exc}") from exc
    mcp.run("stdio")


if __name__ == "__main__":
    main()
