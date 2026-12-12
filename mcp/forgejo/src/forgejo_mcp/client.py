"""Thin async client for the Forgejo REST API (issues and labels only)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

import httpx

DEFAULT_URL = "https://forgejo.homelab.local"
PAGE_SIZE = 50


class ForgejoError(Exception):
    """A Forgejo request failed in a way worth reporting to the caller."""


@dataclass(frozen=True)
class Settings:
    url: str
    token: str
    verify: bool | str = True
    timeout: float = 30.0

    @classmethod
    def from_env(cls) -> Settings:
        token = os.environ.get("FORGEJO_TOKEN", "").strip()
        if not token:
            raise ForgejoError("FORGEJO_TOKEN is not set")
        verify: bool | str = True
        if ca_bundle := os.environ.get("FORGEJO_CA_BUNDLE", "").strip():
            verify = ca_bundle
        return cls(
            url=os.environ.get("FORGEJO_URL", DEFAULT_URL).strip().rstrip("/"),
            token=token,
            verify=verify,
        )


class ForgejoClient:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self._http = httpx.AsyncClient(
            base_url=f"{settings.url}/api/v1",
            headers={
                "Authorization": f"token {settings.token}",
                "Accept": "application/json",
            },
            timeout=settings.timeout,
            verify=settings.verify,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = await self._http.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise ForgejoError(f"{method} {path} failed: {exc}") from exc
        if response.is_error:
            try:
                detail = response.json().get("message") or response.text
            except ValueError:
                detail = response.text
            raise ForgejoError(f"{method} {path} returned {response.status_code}: {detail}".strip())
        if response.status_code == 204 or not response.content:
            return None
        return response.json()

    async def _paginate(self, path: str, params: dict[str, Any] | None = None) -> list[Any]:
        items: list[Any] = []
        page = 1
        while True:
            batch = await self._request(
                "GET", path, params={**(params or {}), "page": page, "limit": PAGE_SIZE}
            )
            items.extend(batch or [])
            if not batch or len(batch) < PAGE_SIZE:
                return items
            page += 1

    # Issues

    async def list_issues(
        self,
        owner: str,
        repo: str,
        *,
        state: str,
        labels: list[str] | None,
        query: str | None,
        page: int,
        limit: int,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"type": "issues", "state": state, "page": page, "limit": limit}
        if labels:
            params["labels"] = ",".join(labels)
        if query:
            params["q"] = query
        return await self._request("GET", f"/repos/{owner}/{repo}/issues", params=params)

    async def get_issue(self, owner: str, repo: str, number: int) -> dict[str, Any]:
        return await self._request("GET", f"/repos/{owner}/{repo}/issues/{number}")

    async def list_comments(self, owner: str, repo: str, number: int) -> list[dict[str, Any]]:
        return await self._paginate(f"/repos/{owner}/{repo}/issues/{number}/comments")

    async def create_issue(self, owner: str, repo: str, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", f"/repos/{owner}/{repo}/issues", json=payload)

    async def edit_issue(
        self, owner: str, repo: str, number: int, payload: dict[str, Any]
    ) -> dict[str, Any]:
        return await self._request("PATCH", f"/repos/{owner}/{repo}/issues/{number}", json=payload)

    # Labels

    async def available_labels(self, owner: str, repo: str) -> list[dict[str, Any]]:
        """Repository labels plus organization labels when the owner is an org."""
        labels = await self._paginate(f"/repos/{owner}/{repo}/labels")
        try:
            labels += await self._paginate(f"/orgs/{owner}/labels")
        except ForgejoError:
            pass  # Owner is a user, or org labels are not visible to this token.
        return labels

    async def add_issue_labels(
        self, owner: str, repo: str, number: int, label_ids: list[int]
    ) -> list[dict[str, Any]]:
        return await self._request(
            "POST", f"/repos/{owner}/{repo}/issues/{number}/labels", json={"labels": label_ids}
        )

    async def replace_issue_labels(
        self, owner: str, repo: str, number: int, label_ids: list[int]
    ) -> list[dict[str, Any]]:
        return await self._request(
            "PUT", f"/repos/{owner}/{repo}/issues/{number}/labels", json={"labels": label_ids}
        )

    async def remove_issue_label(self, owner: str, repo: str, number: int, label_id: int) -> None:
        await self._request("DELETE", f"/repos/{owner}/{repo}/issues/{number}/labels/{label_id}")
