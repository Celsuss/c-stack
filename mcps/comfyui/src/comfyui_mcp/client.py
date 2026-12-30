"""Async HTTP client for ComfyUI behind llama-swap's scale-to-zero proxy."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import mimetypes
import os
from pathlib import Path
import ssl
import time
from typing import Any

import httpx

from comfyui_mcp.workflows import extract_history_error, is_history_complete

DEFAULT_COMFYUI_BASE_URL = "https://llama-swap.homelab.local/comfyui"
DEFAULT_TIMEOUT_SECONDS = 300.0
DEFAULT_POLL_INTERVAL_SECONDS = 1.5
COMFYUI_SWAP_MODEL = "comfyui_auto"


class ComfyUIError(Exception):
    """A ComfyUI or llama-swap operation failed in a way worth reporting to the caller."""


def _parse_bool(raw: str, *, env_name: str) -> bool:
    normalized = raw.strip().lower()
    if normalized in ("1", "true", "yes", "on"):
        return True
    if normalized in ("0", "false", "no", "off"):
        return False
    raise ComfyUIError(f"{env_name} must be a boolean value (got {raw!r})")


def derive_llama_swap_url(comfyui_base_url: str) -> str:
    """Derive the llama-swap root URL by stripping a trailing /comfyui segment."""
    cleaned = comfyui_base_url.strip().rstrip("/")
    if cleaned.endswith("/comfyui"):
        cleaned = cleaned[: -len("/comfyui")]
    return cleaned.rstrip("/")


def build_ssl_verify(
    *,
    tls_verify: bool = True,
    ca_bundle: str | None = None,
) -> bool | ssl.SSLContext:
    """Build an httpx-compatible TLS verify setting respecting system and runtime CA env vars."""
    if not tls_verify:
        return False

    if ca_bundle:
        path = Path(ca_bundle).expanduser()
        if not path.exists():
            raise ComfyUIError(f"CA bundle path does not exist: {path}")
        try:
            if path.is_dir():
                return ssl.create_default_context(capath=str(path))
            return ssl.create_default_context(cafile=str(path))
        except (OSError, ssl.SSLError) as exc:
            raise ComfyUIError(f"Failed to load CA bundle {path}: {exc}") from exc

    # ssl.create_default_context() respects SSL_CERT_FILE, SSL_CERT_DIR, and the
    # OS trust store (where internal CAs like homelab-ca are typically installed).
    ctx = ssl.create_default_context()

    node_extra_ca = os.environ.get("NODE_EXTRA_CA_CERTS", "").strip()
    ssl_cert_file = os.environ.get("SSL_CERT_FILE", "").strip()
    if node_extra_ca and node_extra_ca != ssl_cert_file:
        extra_path = Path(node_extra_ca).expanduser()
        if extra_path.is_file():
            try:
                ctx.load_verify_locations(cafile=str(extra_path))
            except (OSError, ssl.SSLError) as exc:
                raise ComfyUIError(
                    f"Failed to load NODE_EXTRA_CA_CERTS ({extra_path}): {exc}"
                ) from exc

    if ctx.cert_store_stats().get("x509_ca", 0) == 0:
        try:
            import certifi

            ctx.load_verify_locations(cafile=certifi.where())
        except Exception:
            pass

    return ctx


@dataclass(frozen=True)
class Settings:
    base_url: str = DEFAULT_COMFYUI_BASE_URL
    llama_swap_url: str = ""
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    default_output_dir: Path | None = None
    bg_removal_model: str | None = None
    poll_interval_seconds: float = DEFAULT_POLL_INTERVAL_SECONDS
    ca_bundle: str | None = None
    tls_verify: bool = True

    def __post_init__(self) -> None:
        cleaned_base = self.base_url.strip().rstrip("/")
        if not cleaned_base:
            raise ComfyUIError("COMFYUI_BASE_URL must not be empty")
        cleaned_swap = (
            self.llama_swap_url.strip().rstrip("/")
            if self.llama_swap_url.strip()
            else derive_llama_swap_url(cleaned_base)
        )
        if self.timeout_seconds <= 0:
            raise ComfyUIError(
                f"COMFYUI_TIMEOUT_SECONDS must be > 0 (got {self.timeout_seconds})"
            )
        if self.poll_interval_seconds < 0:
            raise ComfyUIError(
                f"poll_interval_seconds must be >= 0 (got {self.poll_interval_seconds})"
            )
        cleaned_bg_model = self.bg_removal_model.strip() if self.bg_removal_model else None
        object.__setattr__(self, "base_url", cleaned_base)
        object.__setattr__(self, "llama_swap_url", cleaned_swap)
        object.__setattr__(self, "bg_removal_model", cleaned_bg_model or None)

    @classmethod
    def from_env(cls) -> Settings:
        base_url = os.environ.get("COMFYUI_BASE_URL", DEFAULT_COMFYUI_BASE_URL).strip()
        llama_swap_url = os.environ.get("LLAMA_SWAP_URL", "").strip()

        raw_timeout = os.environ.get("COMFYUI_TIMEOUT_SECONDS", "").strip()
        if raw_timeout:
            try:
                timeout_seconds = float(raw_timeout)
            except ValueError as exc:
                raise ComfyUIError(
                    f"COMFYUI_TIMEOUT_SECONDS must be a number (got {raw_timeout!r})"
                ) from exc
        else:
            timeout_seconds = DEFAULT_TIMEOUT_SECONDS

        raw_output_dir = os.environ.get("COMFYUI_DEFAULT_OUTPUT_DIR", "").strip()
        default_output_dir = Path(raw_output_dir).expanduser() if raw_output_dir else None

        bg_removal_model = os.environ.get("COMFYUI_BG_REMOVAL_MODEL", "").strip() or None
        ca_bundle = os.environ.get("COMFYUI_CA_BUNDLE", "").strip() or None
        raw_verify = os.environ.get("COMFYUI_TLS_VERIFY", "").strip()
        tls_verify = _parse_bool(raw_verify, env_name="COMFYUI_TLS_VERIFY") if raw_verify else True

        return cls(
            base_url=base_url or DEFAULT_COMFYUI_BASE_URL,
            llama_swap_url=llama_swap_url,
            timeout_seconds=timeout_seconds,
            default_output_dir=default_output_dir,
            bg_removal_model=bg_removal_model,
            ca_bundle=ca_bundle,
            tls_verify=tls_verify,
        )


def _format_error_response(method: str, url: str, response: httpx.Response) -> str:
    detail = ""
    try:
        payload = response.json()
    except ValueError:
        payload = None

    if isinstance(payload, dict):
        parts: list[str] = []
        err = payload.get("error")
        if isinstance(err, dict):
            msg = err.get("message") or err.get("type") or ""
            extra = err.get("details") or ""
            combined = f"{msg} ({extra})".strip() if extra else str(msg)
            if combined:
                parts.append(combined)
        elif err:
            parts.append(str(err))

        node_errors = payload.get("node_errors")
        if isinstance(node_errors, dict) and node_errors:
            node_parts: list[str] = []
            for node_id, info in node_errors.items():
                if isinstance(info, dict):
                    class_type = info.get("class_type", "unknown")
                    errs = info.get("errors") or []
                    err_texts = [
                        e.get("message") or e.get("details") or str(e)
                        if isinstance(e, dict)
                        else str(e)
                        for e in errs
                    ]
                    node_parts.append(f"node {node_id} ({class_type}): {'; '.join(err_texts)}")
                else:
                    node_parts.append(f"node {node_id}: {info}")
            parts.append("node errors: " + "; ".join(node_parts))

        if not parts and payload.get("message"):
            parts.append(str(payload["message"]))
        detail = "; ".join(parts) or response.text.strip()
    else:
        detail = response.text.strip()

    suffix = f": {detail}" if detail else ""
    if response.status_code == 409:
        return (
            f"{method} {url} returned 409 Conflict{suffix} "
            "(ComfyUI may be scaled to zero or unloaded by llama-swap)"
        )
    return f"{method} {url} returned {response.status_code}{suffix}"


def parse_running_models(payload: Any) -> list[dict[str, Any]]:
    """Normalize llama-swap GET /running output to a list of dicts with 'model' and optional 'state'."""
    if isinstance(payload, dict):
        raw_items = payload.get("running")
        if raw_items is None:
            # Handle alternate shapes if any.
            raw_items = payload.get("models") or []
    elif isinstance(payload, list):
        raw_items = payload
    else:
        raw_items = []

    normalized: list[dict[str, Any]] = []
    for item in raw_items:
        if isinstance(item, str):
            normalized.append({"model": item})
        elif isinstance(item, dict):
            model_name = item.get("model") or item.get("id") or item.get("name") or ""
            entry = dict(item)
            if model_name:
                entry["model"] = str(model_name)
            normalized.append(entry)
    return normalized


class ComfyUIClient:
    """HTTP-only client for ComfyUI and llama-swap (no WebSockets, no background polling)."""

    def __init__(
        self,
        settings: Settings,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings
        verify = build_ssl_verify(tls_verify=settings.tls_verify, ca_bundle=settings.ca_bundle)

        comfy_timeout = httpx.Timeout(
            connect=min(30.0, settings.timeout_seconds),
            read=settings.timeout_seconds,
            write=min(60.0, settings.timeout_seconds),
            pool=30.0,
        )
        swap_timeout = httpx.Timeout(
            connect=min(15.0, settings.timeout_seconds),
            read=min(60.0, settings.timeout_seconds),
            write=min(30.0, settings.timeout_seconds),
            pool=15.0,
        )

        self._comfy = httpx.AsyncClient(
            timeout=comfy_timeout,
            verify=verify,
            transport=transport,
        )
        self._swap = httpx.AsyncClient(
            timeout=swap_timeout,
            verify=verify,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._comfy.aclose()
        await self._swap.aclose()

    def _comfy_url(self, path: str) -> str:
        return f"{self.settings.base_url}{path}"

    def _swap_url(self, path: str) -> str:
        return f"{self.settings.llama_swap_url}{path}"

    async def _request(
        self,
        http: httpx.AsyncClient,
        method: str,
        url: str,
        *,
        expect_json: bool = True,
        **kwargs: Any,
    ) -> Any:
        try:
            response = await http.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            raise ComfyUIError(f"{method} {url} failed: {exc}") from exc

        if response.is_error:
            raise ComfyUIError(_format_error_response(method, url, response))

        if not expect_json:
            return response

        if response.status_code == 204 or not response.content:
            return None
        try:
            return response.json()
        except ValueError as exc:
            raise ComfyUIError(
                f"{method} {url} returned invalid JSON: {response.text[:200]}"
            ) from exc

    # --- llama-swap endpoints (wake-safe) ---

    async def get_llama_swap_running(self) -> list[dict[str, Any]]:
        """Query GET {LLAMA_SWAP_URL}/running without waking ComfyUI."""
        data = await self._request(self._swap, "GET", self._swap_url("/running"))
        return parse_running_models(data)

    async def unload_comfyui(self) -> dict[str, Any]:
        """Call POST {LLAMA_SWAP_URL}/api/models/unload/comfyui_auto to free the GPU immediately."""
        url = self._swap_url(f"/api/models/unload/{COMFYUI_SWAP_MODEL}")
        response: httpx.Response = await self._request(
            self._swap, "POST", url, expect_json=False
        )
        detail: Any
        if not response.content:
            detail = "OK"
        else:
            try:
                detail = response.json()
            except ValueError:
                detail = response.text.strip() or "OK"
        return {
            "unloaded": True,
            "model": COMFYUI_SWAP_MODEL,
            "status_code": response.status_code,
            "detail": detail,
        }

    # --- ComfyUI API endpoints ---

    async def queue_prompt(
        self,
        workflow: dict[str, Any],
        *,
        client_id: str | None = None,
        timeout_seconds: float | None = None,
    ) -> dict[str, Any]:
        """Submit a workflow to POST /prompt (may wake ComfyUI from scale-to-zero)."""
        payload: dict[str, Any] = {"prompt": workflow}
        if client_id:
            payload["client_id"] = client_id
        kwargs: dict[str, Any] = {"json": payload}
        if timeout_seconds is not None:
            kwargs["timeout"] = httpx.Timeout(
                connect=min(30.0, timeout_seconds),
                read=timeout_seconds,
                write=min(60.0, timeout_seconds),
                pool=30.0,
            )
        data = await self._request(self._comfy, "POST", self._comfy_url("/prompt"), **kwargs)
        if not isinstance(data, dict) or not data.get("prompt_id"):
            raise ComfyUIError(f"POST /prompt did not return a prompt_id: {data!r}")
        return data

    async def get_history(self, prompt_id: str) -> dict[str, Any] | None:
        """Query GET /history/{prompt_id} and return the prompt's history entry if present."""
        data = await self._request(
            self._comfy, "GET", self._comfy_url(f"/history/{prompt_id}")
        )
        if isinstance(data, dict):
            entry = data.get(prompt_id)
            if isinstance(entry, dict):
                return entry
        return None

    async def wait_for_prompt(
        self,
        prompt_id: str,
        *,
        timeout_seconds: float | None = None,
    ) -> dict[str, Any]:
        """Poll GET /history/{prompt_id} until completion, execution error, or timeout.

        Uses HTTP polling (never /ws) so llama-swap's idle TTL stays alive during
        active jobs and stops completely as soon as the job finishes.
        """
        timeout = self.settings.timeout_seconds if timeout_seconds is None else timeout_seconds
        if timeout <= 0:
            raise ComfyUIError(f"timeout_seconds must be > 0 (got {timeout})")
        deadline = time.monotonic() + timeout
        interval = self.settings.poll_interval_seconds

        while True:
            entry = await self.get_history(prompt_id)
            if entry is not None:
                error = extract_history_error(entry)
                if error is not None:
                    raise ComfyUIError(error)
                if is_history_complete(entry):
                    return entry

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ComfyUIError(
                    f"Timed out after {timeout:.1f}s waiting for ComfyUI prompt {prompt_id}"
                )
            await asyncio.sleep(min(interval, remaining))

    async def download_image(
        self,
        filename: str,
        *,
        subfolder: str = "",
        image_type: str = "output",
    ) -> tuple[bytes, str]:
        """Download a generated image from GET /view."""
        params = {
            "filename": filename,
            "subfolder": subfolder,
            "type": image_type,
        }
        response: httpx.Response = await self._request(
            self._comfy,
            "GET",
            self._comfy_url("/view"),
            params=params,
            expect_json=False,
        )
        content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if not content_type or content_type == "application/octet-stream":
            guessed, _ = mimetypes.guess_type(filename)
            content_type = guessed or "image/png"
        return response.content, content_type

    async def upload_image(
        self,
        file_path: Path,
        *,
        subfolder: str = "",
        overwrite: bool = True,
        image_type: str = "input",
    ) -> dict[str, Any]:
        """Upload a local image to ComfyUI via POST /upload/image."""
        resolved = file_path.expanduser()
        if not resolved.is_file():
            raise ComfyUIError(f"Local image file not found: {resolved}")
        try:
            content = resolved.read_bytes()
        except OSError as exc:
            raise ComfyUIError(f"Failed to read local image {resolved}: {exc}") from exc

        mime_type, _ = mimetypes.guess_type(resolved.name)
        mime_type = mime_type or "application/octet-stream"
        form_data: dict[str, str] = {
            "overwrite": "true" if overwrite else "false",
            "type": image_type,
        }
        if subfolder:
            form_data["subfolder"] = subfolder

        data = await self._request(
            self._comfy,
            "POST",
            self._comfy_url("/upload/image"),
            files={"image": (resolved.name, content, mime_type)},
            data=form_data,
        )
        if not isinstance(data, dict) or not data.get("name"):
            raise ComfyUIError(f"POST /upload/image returned unexpected response: {data!r}")
        return data

    async def list_models(self, category: str | None = None) -> list[str]:
        """List available model categories (GET /models) or files in a category (GET /models/{category})."""
        if category is None or not category.strip():
            data = await self._request(self._comfy, "GET", self._comfy_url("/models"))
        else:
            clean = category.strip()
            if "/" in clean or "\\" in clean or ".." in clean:
                raise ComfyUIError(f"Invalid model category: {category!r}")
            data = await self._request(self._comfy, "GET", self._comfy_url(f"/models/{clean}"))
        if not isinstance(data, list):
            raise ComfyUIError(f"Unexpected /models response: {data!r}")
        return [str(item) for item in data]

    async def get_object_info(self, node_class: str | None = None) -> dict[str, Any]:
        """Query GET /object_info or GET /object_info/{node_class}."""
        if node_class is None or not node_class.strip():
            data = await self._request(self._comfy, "GET", self._comfy_url("/object_info"))
        else:
            clean = node_class.strip()
            if "/" in clean or "\\" in clean or ".." in clean:
                raise ComfyUIError(f"Invalid node class: {node_class!r}")
            data = await self._request(
                self._comfy, "GET", self._comfy_url(f"/object_info/{clean}")
            )
        if not isinstance(data, dict):
            raise ComfyUIError(f"Unexpected /object_info response: {data!r}")
        return data

    async def get_queue(self) -> dict[str, Any]:
        """Query GET /queue."""
        data = await self._request(self._comfy, "GET", self._comfy_url("/queue"))
        if not isinstance(data, dict):
            raise ComfyUIError(f"Unexpected /queue response: {data!r}")
        return data

    async def get_system_stats(self) -> dict[str, Any]:
        """Query GET /system_stats."""
        data = await self._request(self._comfy, "GET", self._comfy_url("/system_stats"))
        if not isinstance(data, dict):
            raise ComfyUIError(f"Unexpected /system_stats response: {data!r}")
        return data
