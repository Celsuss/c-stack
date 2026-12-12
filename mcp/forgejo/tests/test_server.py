import asyncio
import json
from typing import Any

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from forgejo_mcp import server
from forgejo_mcp.client import ForgejoClient, Settings

LABELS = [
    {"id": 1, "name": "bug", "color": "ee0701", "description": "Broken"},
    {"id": 2, "name": "Feature", "color": "84b6eb", "description": ""},
]
ORG_LABELS = [{"id": 10, "name": "infra", "color": "000000", "description": ""}]


class FakeForgejo:
    """Minimal in-memory stand-in for the Forgejo issues and labels API."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.issues: dict[int, dict[str, Any]] = {
            1: self._issue(1, "First", "Body one", [LABELS[0]]),
        }

    @staticmethod
    def _issue(number: int, title: str, body: str, labels: list[dict]) -> dict[str, Any]:
        return {
            "number": number,
            "title": title,
            "body": body,
            "state": "open",
            "labels": list(labels),
            "user": {"login": "alice"},
            "assignees": None,
            "milestone": None,
            "comments": 0,
            "html_url": f"https://forgejo.test/me/proj/issues/{number}",
            "pull_request": None,
        }

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path.removeprefix("/api/v1")
        method = request.method
        all_labels = {label["id"]: label for label in LABELS + ORG_LABELS}

        if path == "/repos/me/proj/labels":
            return httpx.Response(200, json=LABELS)
        if path == "/orgs/me/labels":
            return httpx.Response(200, json=ORG_LABELS)
        if path == "/repos/me/proj/issues" and method == "GET":
            return httpx.Response(200, json=list(self.issues.values()))
        if path == "/repos/me/proj/issues" and method == "POST":
            data = json.loads(request.content)
            number = max(self.issues) + 1
            labels = [all_labels[i] for i in data.get("labels", [])]
            self.issues[number] = self._issue(number, data["title"], data["body"], labels)
            return httpx.Response(201, json=self.issues[number])

        parts = path.split("/")
        if len(parts) >= 6 and parts[4] == "issues":
            number = int(parts[5])
            if number not in self.issues:
                return httpx.Response(404, json={"message": "issue does not exist"})
            issue = self.issues[number]
            rest = parts[6:]
            if not rest and method == "GET":
                return httpx.Response(200, json=issue)
            if not rest and method == "PATCH":
                issue.update(json.loads(request.content))
                return httpx.Response(201, json=issue)
            if rest == ["comments"]:
                return httpx.Response(
                    200, json=[{"id": 7, "user": {"login": "bob"}, "body": "Hi"}]
                )
            if rest == ["labels"] and method in ("POST", "PUT"):
                ids = json.loads(request.content)["labels"]
                new = [all_labels[i] for i in ids]
                if method == "POST":
                    have = {label["id"] for label in issue["labels"]}
                    new = issue["labels"] + [label for label in new if label["id"] not in have]
                issue["labels"] = new
                return httpx.Response(200, json=new)
            if len(rest) == 2 and rest[0] == "labels" and method == "DELETE":
                issue["labels"] = [l for l in issue["labels"] if l["id"] != int(rest[1])]
                return httpx.Response(204)
        return httpx.Response(404, json={"message": "not found"})


@pytest.fixture
def fake():
    forgejo = FakeForgejo()
    settings = Settings(url="https://forgejo.test", token="secret")
    client = ForgejoClient(settings, transport=httpx.MockTransport(forgejo.handler))
    server.set_client(client)
    yield forgejo
    server.set_client(None)
    asyncio.run(client.aclose())


def call(name: str, **arguments: Any) -> Any:
    result = asyncio.run(server.mcp.call_tool(name, arguments))
    if result.is_error:
        raise ToolError(result.content[0].text)
    structured = result.structured_content
    return structured.get("result", structured)


def test_tools_are_registered():
    names = {tool.name for tool in asyncio.run(server.mcp.list_tools())}
    assert names == {
        "list_issues",
        "get_issue",
        "list_labels",
        "create_issue",
        "update_issue",
        "add_issue_labels",
        "remove_issue_labels",
        "set_issue_labels",
    }


def test_list_issues_excludes_prs_and_sends_token(fake):
    result = call("list_issues", owner="me", repo="proj", labels=["bug"], query="First")
    assert result["issues"][0]["title"] == "First"
    assert "body" not in result["issues"][0]
    request = fake.requests[0]
    assert request.headers["Authorization"] == "token secret"
    assert request.url.params["type"] == "issues"
    assert request.url.params["labels"] == "bug"
    assert request.url.params["q"] == "First"


def test_get_issue_with_comments(fake):
    issue = call("get_issue", owner="me", repo="proj", number=1)
    assert issue["body"] == "Body one"
    assert issue["labels"] == ["bug"]
    assert issue["comment_list"][0]["author"] == "bob"


def test_list_labels_includes_org_labels(fake):
    names = [label["name"] for label in call("list_labels", owner="me", repo="proj")]
    assert names == ["bug", "Feature", "infra"]


def test_create_issue_resolves_label_names(fake):
    issue = call(
        "create_issue", owner="me", repo="proj", title="New", body="Text", labels=["feature", "infra"]
    )
    assert issue["number"] == 2
    assert issue["labels"] == ["Feature", "infra"]
    assert json.loads(fake.requests[-1].content)["labels"] == [2, 10]


def test_create_issue_rejects_unknown_label(fake):
    with pytest.raises(ToolError, match="Unknown or ambiguous label.*nope"):
        call("create_issue", owner="me", repo="proj", title="New", labels=["nope"])
    assert all(r.method == "GET" for r in fake.requests)


def test_update_issue_text(fake):
    issue = call("update_issue", owner="me", repo="proj", number=1, body="Edited")
    assert issue["body"] == "Edited"
    assert issue["title"] == "First"
    assert json.loads(fake.requests[-1].content) == {"body": "Edited"}


def test_update_issue_requires_a_field(fake):
    with pytest.raises(ToolError, match="Provide title and/or body"):
        call("update_issue", owner="me", repo="proj", number=1)


def test_label_add_remove_set(fake):
    assert call("add_issue_labels", owner="me", repo="proj", number=1, labels=["Feature"])[
        "labels"
    ] == ["bug", "Feature"]
    assert call("remove_issue_labels", owner="me", repo="proj", number=1, labels=["BUG"])[
        "labels"
    ] == ["Feature"]
    assert call("set_issue_labels", owner="me", repo="proj", number=1, labels=["infra"])[
        "labels"
    ] == ["infra"]
    assert call("set_issue_labels", owner="me", repo="proj", number=1, labels=[])["labels"] == []


def test_api_errors_become_tool_errors(fake):
    with pytest.raises(ToolError, match="404: issue does not exist"):
        call("get_issue", owner="me", repo="proj", number=99)
