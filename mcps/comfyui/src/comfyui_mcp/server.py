"""MCP server for generating game assets and running ComfyUI workflows behind llama-swap."""

from __future__ import annotations

import base64
from collections.abc import AsyncIterator, Awaitable
from contextlib import asynccontextmanager
import json
from pathlib import Path
import time
from typing import Any, Literal, TypeVar

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, ImageContent, TextContent, ToolAnnotations

from comfyui_mcp.client import (
    COMFYUI_SWAP_MODEL,
    ComfyUIClient,
    ComfyUIError,
    Settings,
)
from comfyui_mcp.workflows import (
    LoraSpec,
    build_flux2_workflow,
    build_remove_background_workflow,
    extract_output_images,
    normalize_loras,
)

T = TypeVar("T")

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=True)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=True)
IDEMPOTENT_WRITE = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=True
)

_client: ComfyUIClient | None = None
_settings: Settings | None = None


def set_client(client: ComfyUIClient | None) -> None:
    """Install the client used by tools (the lifespan does this; tests may too)."""
    global _client
    _client = client


def client() -> ComfyUIClient:
    if _client is None:
        raise ToolError("ComfyUI client is not configured")
    return _client


@asynccontextmanager
async def lifespan(_server: MCPServer) -> AsyncIterator[None]:
    if _client is not None or _settings is None:  # Pre-installed client (tests).
        yield
        return
    comfy = ComfyUIClient(_settings)
    set_client(comfy)
    try:
        yield
    finally:
        set_client(None)
        await comfy.aclose()


mcp = MCPServer(
    "comfyui",
    instructions=(
        "Generate game assets and run ComfyUI workflows against the homelab ComfyUI "
        "instance hosted behind llama-swap (scale-to-zero GPU group 'comfyui_auto'). "
        "Default image generation uses the installed split FLUX.2 [Klein] 4B models "
        "('distilled' fast 4-step or 'base' 20-step with negative prompts). "
        "For style-consistent or silhouette-guided assets, pass one or more local paths "
        "or uploaded filenames in generate_image(reference_images=[style_ref, shape_ref]) "
        "and refer to them in the prompt as 'image 1', 'image 2', etc. "
        "For transparent cutouts, set remove_background=true (works best when prompting "
        "for an isolated subject on a solid flat background) or call remove_background "
        "directly on an existing image without running diffusion. "
        "Call list_models(category='loras') or list_models(category='background_removal') "
        "to discover installed LoRAs and background-removal models. "
        "Prefer saving generated assets to disk via output_path/output_dir with "
        "return_image=false unless you need to visually inspect the result. "
        "Use get_status for wake-safe GPU checks and unload_comfyui when finished to "
        "free VRAM immediately."
    ),
    lifespan=lifespan,
)


async def _call(awaitable: Awaitable[T]) -> T:
    try:
        return await awaitable
    except ComfyUIError as exc:
        raise ToolError(str(exc)) from exc


def _uploaded_reference(result: dict[str, Any]) -> str:
    name = str(result["name"])
    subfolder = str(result.get("subfolder") or "")
    return f"{subfolder}/{name}" if subfolder else name


def _looks_like_local_path(raw: str) -> bool:
    candidate = Path(raw).expanduser()
    return (
        candidate.is_absolute()
        or raw.startswith(("~", "./", "../", ".\\", "..\\"))
    )


async def _resolve_reference_images(reference_images: list[str] | None) -> list[str]:
    """Auto-upload local reference files or pass through already-uploaded ComfyUI filenames."""
    if not reference_images:
        return []
    c = client()
    resolved: list[str] = []
    for idx, entry in enumerate(reference_images):
        if not isinstance(entry, str) or not entry.strip():
            raise ToolError(f"reference_images[{idx}] must be a non-empty path or filename")
        raw = entry.strip()
        candidate = Path(raw).expanduser()
        if candidate.is_dir():
            raise ToolError(
                f"reference_images[{idx}] is a directory, expected an image file: {candidate}"
            )
        if candidate.is_file():
            uploaded = await _call(c.upload_image(candidate, overwrite=True))
            resolved.append(_uploaded_reference(uploaded))
        elif _looks_like_local_path(raw):
            raise ToolError(f"Local reference image file not found: {candidate}")
        else:
            resolved.append(raw)
    return resolved


async def _resolve_loras(loras: list[dict[str, Any]] | None) -> tuple[LoraSpec, ...]:
    """Validate LoRA specs and verify each requested LoRA exists in models/loras/."""
    if not loras:
        return ()
    try:
        specs = normalize_loras(loras)
    except ValueError as exc:
        raise ToolError(str(exc)) from exc

    available = await _call(client().list_models("loras"))
    if not available:
        raise ToolError(
            "No LoRA models are installed in ComfyUI's models/loras/ directory. "
            "Install a FLUX.2 [Klein] 4B LoRA there and verify with list_models(category='loras')."
        )
    available_set = set(available)
    missing = [spec.name for spec in specs if spec.name not in available_set]
    if missing:
        raise ToolError(
            f"Unknown LoRA model(s): {', '.join(missing)}. "
            f"Available models in models/loras/: {', '.join(available)}"
        )
    return specs


async def _resolve_bg_removal_model(requested: str | None) -> str:
    """Resolve and validate a background removal model from models/background_removal/."""
    c = client()
    available = await _call(c.list_models("background_removal"))
    if not available:
        raise ToolError(
            "No background removal models are installed in ComfyUI's "
            "models/background_removal/ directory (for example birefnet.safetensors). "
            "Install a model there and verify with list_models(category='background_removal')."
        )
    explicit = requested.strip() if requested and requested.strip() else None
    selected = explicit or c.settings.bg_removal_model or available[0]
    if selected not in available:
        raise ToolError(
            f"Background removal model {selected!r} was not found in "
            f"models/background_removal/. Available models: {', '.join(available)}"
        )
    return selected


def _resolve_save_paths(
    descriptors: list[dict[str, Any]],
    *,
    output_path: str | None = None,
    output_dir: str | None = None,
    default_output_dir: Path | None = None,
) -> list[Path | None]:
    """Compute local destination paths for downloaded output images."""
    if not descriptors:
        return []

    if output_path is not None and output_path.strip():
        raw = output_path.strip()
        target = Path(raw).expanduser()
        is_dir_target = raw.endswith(("/", "\\")) or (target.exists() and target.is_dir())
        if is_dir_target:
            return [target / Path(item["filename"]).name for item in descriptors]
        if len(descriptors) == 1:
            return [target]
        suffix = target.suffix or ".png"
        stem = target.stem if target.suffix else target.name
        return [target.parent / f"{stem}_{idx}{suffix}" for idx in range(1, len(descriptors) + 1)]

    directory: Path | None = None
    if output_dir is not None and output_dir.strip():
        directory = Path(output_dir).expanduser()
    elif default_output_dir is not None:
        directory = default_output_dir

    if directory is None:
        return [None for _ in descriptors]

    paths: list[Path | None] = []
    used: set[Path] = set()
    for idx, item in enumerate(descriptors, start=1):
        name = Path(item["filename"]).name
        candidate = directory / name
        if candidate in used:
            stem = candidate.stem
            suffix = candidate.suffix or ".png"
            candidate = directory / f"{stem}_{idx}{suffix}"
        used.add(candidate)
        paths.append(candidate)
    return paths


async def _download_and_save_images(
    descriptors: list[dict[str, Any]],
    *,
    output_path: str | None = None,
    output_dir: str | None = None,
    return_image: bool = False,
) -> tuple[list[dict[str, Any]], list[str], list[ImageContent]]:
    """Download ComfyUI outputs via /view, optionally save to disk, and optionally build MCP images."""
    c = client()
    destinations = _resolve_save_paths(
        descriptors,
        output_path=output_path,
        output_dir=output_dir,
        default_output_dir=c.settings.default_output_dir,
    )

    records: list[dict[str, Any]] = []
    saved_paths: list[str] = []
    image_blocks: list[ImageContent] = []

    for descriptor, destination in zip(descriptors, destinations, strict=True):
        data, mime_type = await _call(
            c.download_image(
                descriptor["filename"],
                subfolder=descriptor["subfolder"],
                image_type=descriptor["type"],
            )
        )
        saved_str: str | None = None
        if destination is not None:
            try:
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(data)
            except OSError as exc:
                raise ToolError(f"Failed to save image to {destination}: {exc}") from exc
            saved_str = str(destination.resolve())
            saved_paths.append(saved_str)

        record: dict[str, Any] = {
            "node_id": descriptor["node_id"],
            "filename": descriptor["filename"],
            "subfolder": descriptor["subfolder"],
            "type": descriptor["type"],
            "mime_type": mime_type,
            "size_bytes": len(data),
        }
        if saved_str is not None:
            record["saved_path"] = saved_str
        records.append(record)

        if return_image:
            image_blocks.append(
                ImageContent(
                    type="image",
                    data=base64.b64encode(data).decode("ascii"),
                    mime_type=mime_type,
                )
            )

    return records, saved_paths, image_blocks


def _tool_result(
    metadata: dict[str, Any], image_blocks: list[ImageContent] | None = None
) -> CallToolResult:
    content: list[TextContent | ImageContent] = [
        TextContent(type="text", text=json.dumps(metadata, indent=2))
    ]
    if image_blocks:
        content.extend(image_blocks)
    return CallToolResult(content=content, structured_content=metadata)


def _mib(num_bytes: Any) -> float | None:
    if isinstance(num_bytes, (int, float)):
        return round(num_bytes / (1024 * 1024), 1)
    return None


@mcp.tool(annotations=WRITE)
async def generate_image(
    prompt: str,
    output_path: str | None = None,
    model: Literal["distilled", "base"] = "distilled",
    negative_prompt: str | None = None,
    width: int = 1024,
    height: int = 1024,
    steps: int | None = None,
    cfg: float | None = None,
    seed: int | None = None,
    batch_size: int = 1,
    return_image: bool = False,
    reference_images: list[str] | None = None,
    loras: list[dict[str, Any]] | None = None,
    remove_background: bool = False,
    background_removal_model: str | None = None,
) -> CallToolResult:
    """Generate image(s) with the homelab FLUX.2 [Klein] 4B ComfyUI workflow.

    Uses the fast 4-step distilled model by default (steps=4, cfg=1.0), or the
    non-distilled 'base' model (steps=20, cfg=5.0) when negative prompts or
    stronger CFG guidance are needed. Dimensions are snapped to multiples of 16.
    First call after idle triggers a ~20-60s llama-swap scale-up from zero.

    Optional game-asset parameters:
    - reference_images: local file paths (auto-uploaded) or already-uploaded
      ComfyUI input filenames chained via ReferenceLatent. Pass e.g.
      [style_ref, shape_ref] and refer to them in prompt as "image 1", "image 2".
    - loras: list of {"name": str, "strength": float = 1.0} applied in order
      via LoraLoaderModelOnly. Call list_models(category="loras") to see
      installed LoRAs.
    - remove_background: when true, appends native background removal after
      VAEDecode so the saved/returned PNG has a transparent alpha channel.
      Works best when prompting for an isolated subject on a solid flat background.
    - background_removal_model: optional model filename from
      models/background_removal/ (defaults to COMFYUI_BG_REMOVAL_MODEL or the
      first installed model; inspect via list_models(category="background_removal")).
    """
    # Validate basic parameters and LoRA structure before making any HTTP calls.
    try:
        validated_loras = normalize_loras(loras)
        build_flux2_workflow(
            prompt,
            model=model,
            negative_prompt=negative_prompt,
            width=width,
            height=height,
            steps=steps,
            cfg=cfg,
            seed=seed,
            batch_size=batch_size,
            loras=validated_loras,
        )
    except ValueError as exc:
        raise ToolError(str(exc)) from exc

    started = time.monotonic()
    resolved_refs = await _resolve_reference_images(reference_images)
    resolved_loras = await _resolve_loras(loras)
    resolved_bg_model = (
        await _resolve_bg_removal_model(background_removal_model)
        if remove_background
        else None
    )

    try:
        built = build_flux2_workflow(
            prompt,
            model=model,
            negative_prompt=negative_prompt,
            width=width,
            height=height,
            steps=steps,
            cfg=cfg,
            seed=seed,
            batch_size=batch_size,
            reference_images=resolved_refs or None,
            loras=resolved_loras or None,
            background_removal_model=resolved_bg_model,
        )
    except ValueError as exc:
        raise ToolError(str(exc)) from exc

    c = client()
    queued = await _call(c.queue_prompt(built.workflow))
    prompt_id = str(queued["prompt_id"])
    history = await _call(c.wait_for_prompt(prompt_id))
    descriptors = extract_output_images(history)
    if not descriptors:
        raise ToolError(f"ComfyUI prompt {prompt_id} completed but produced no output images")

    images, saved_paths, image_blocks = await _download_and_save_images(
        descriptors,
        output_path=output_path,
        return_image=return_image,
    )
    elapsed = round(time.monotonic() - started, 2)

    notes: list[str] = []
    if built.width_snapped or built.height_snapped:
        notes.append(
            f"Snapped dimensions from {width}x{height} to {built.width}x{built.height} "
            "(multiples of 16 required by EmptyFlux2LatentImage)."
        )
    if built.negative_prompt_ignored:
        notes.append(
            "negative_prompt was ignored because model='distilled' uses ConditioningZeroOut; "
            "use model='base' for negative prompt conditioning."
        )

    metadata: dict[str, Any] = {
        "prompt_id": prompt_id,
        "model": built.model,
        "unet_name": built.unet_name,
        "seed": built.seed,
        "width": built.width,
        "height": built.height,
        "steps": built.steps,
        "cfg": built.cfg,
        "batch_size": built.batch_size,
        "elapsed_seconds": elapsed,
        "saved_paths": saved_paths,
        "images": images,
    }
    if built.reference_images:
        metadata["reference_images"] = list(built.reference_images)
    if built.loras:
        metadata["loras"] = [spec.to_dict() for spec in built.loras]
    if built.background_removal_model is not None:
        metadata["remove_background"] = True
        metadata["background_removal_model"] = built.background_removal_model
    if notes:
        metadata["notes"] = notes

    return _tool_result(metadata, image_blocks)


@mcp.tool(annotations=WRITE)
async def remove_background(
    image_path: str,
    output_path: str | None = None,
    model: str | None = None,
    return_image: bool = False,
) -> CallToolResult:
    """Remove the background from an existing local image using ComfyUI's native cutout nodes.

    Uploads image_path and runs a lightweight LoadImage -> RemoveBackground ->
    InvertMask -> JoinImageWithAlpha -> SaveImage graph without loading any
    diffusion model, returning/saving a transparent RGBA PNG.
    Call list_models(category="background_removal") to see installed models.
    """
    if not image_path or not image_path.strip():
        raise ToolError("image_path must not be empty")
    source_path = Path(image_path.strip()).expanduser()
    if not source_path.is_file():
        raise ToolError(f"Local image file not found: {source_path}")

    started = time.monotonic()
    resolved_bg_model = await _resolve_bg_removal_model(model)
    c = client()
    uploaded = await _call(c.upload_image(source_path, overwrite=True))
    uploaded_ref = _uploaded_reference(uploaded)

    workflow = build_remove_background_workflow(
        uploaded_ref,
        background_removal_model=resolved_bg_model,
    )
    queued = await _call(c.queue_prompt(workflow))
    prompt_id = str(queued["prompt_id"])
    history = await _call(c.wait_for_prompt(prompt_id))
    descriptors = extract_output_images(history)
    if not descriptors:
        raise ToolError(f"ComfyUI prompt {prompt_id} completed but produced no output images")

    images, saved_paths, image_blocks = await _download_and_save_images(
        descriptors,
        output_path=output_path,
        return_image=return_image,
    )
    elapsed = round(time.monotonic() - started, 2)

    metadata: dict[str, Any] = {
        "prompt_id": prompt_id,
        "source_image": str(source_path.resolve()),
        "uploaded_reference": uploaded_ref,
        "background_removal_model": resolved_bg_model,
        "elapsed_seconds": elapsed,
        "saved_paths": saved_paths,
        "images": images,
    }
    return _tool_result(metadata, image_blocks)


@mcp.tool(annotations=WRITE)
async def run_workflow(
    workflow: dict[str, Any] | str,
    output_dir: str | None = None,
    return_image: bool = False,
    timeout_seconds: float | None = None,
) -> CallToolResult:
    """Run an arbitrary ComfyUI API-format workflow JSON (dict or local JSON file path).

    Polls GET /history/{prompt_id} until completion or node error, downloads all
    output images, and saves them to output_dir (or COMFYUI_DEFAULT_OUTPUT_DIR)
    when configured.
    """
    loaded: Any
    if isinstance(workflow, str):
        raw = workflow.strip()
        if not raw:
            raise ToolError("workflow path or JSON string must not be empty")
        candidate_path = Path(raw).expanduser()
        if candidate_path.is_file():
            try:
                loaded = json.loads(candidate_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise ToolError(f"Failed to load workflow JSON from {candidate_path}: {exc}") from exc
        elif raw.startswith("{"):
            try:
                loaded = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ToolError(f"Invalid workflow JSON string: {exc}") from exc
        else:
            raise ToolError(f"Workflow file not found: {candidate_path}")
    else:
        loaded = workflow

    if not isinstance(loaded, dict) or not loaded:
        raise ToolError("workflow must be a non-empty JSON object in ComfyUI API format")

    # Detect accidental ComfyUI UI-export format (which has top-level "nodes" list).
    if isinstance(loaded.get("nodes"), list) and "links" in loaded:
        raise ToolError(
            "workflow looks like ComfyUI UI format ('nodes'/'links'), not API prompt format "
            "({node_id: {'class_type': ..., 'inputs': ...}})."
        )

    if timeout_seconds is not None and timeout_seconds <= 0:
        raise ToolError(f"timeout_seconds must be > 0 (got {timeout_seconds})")

    c = client()
    started = time.monotonic()
    queued = await _call(c.queue_prompt(loaded, timeout_seconds=timeout_seconds))
    prompt_id = str(queued["prompt_id"])
    history = await _call(c.wait_for_prompt(prompt_id, timeout_seconds=timeout_seconds))
    descriptors = extract_output_images(history)
    images, saved_paths, image_blocks = await _download_and_save_images(
        descriptors,
        output_dir=output_dir,
        return_image=return_image,
    )
    elapsed = round(time.monotonic() - started, 2)

    metadata: dict[str, Any] = {
        "prompt_id": prompt_id,
        "elapsed_seconds": elapsed,
        "saved_paths": saved_paths,
        "images": images,
        "output_nodes": sorted((history.get("outputs") or {}).keys()),
    }
    return _tool_result(metadata, image_blocks)


@mcp.tool(annotations=WRITE)
async def upload_image(
    path: str,
    subfolder: str = "",
    overwrite: bool = True,
) -> dict[str, Any]:
    """Upload a local image file to ComfyUI's input directory for img2img, reference, or upscale workflows."""
    if not path or not path.strip():
        raise ToolError("path must not be empty")
    result = await _call(
        client().upload_image(
            Path(path.strip()),
            subfolder=subfolder.strip(),
            overwrite=overwrite,
        )
    )
    name = str(result["name"])
    returned_subfolder = str(result.get("subfolder") or "")
    reference = f"{returned_subfolder}/{name}" if returned_subfolder else name
    return {
        "name": name,
        "subfolder": returned_subfolder,
        "type": str(result.get("type") or "input"),
        "reference": reference,
    }


@mcp.tool(annotations=READ_ONLY)
async def list_models(category: str | None = None) -> dict[str, Any]:
    """List ComfyUI model categories (omit category) or model files inside a category.

    Common categories: diffusion_models, text_encoders, vae, loras,
    background_removal, controlnet, upscale_models, checkpoints. Note: calling
    this wakes ComfyUI if asleep.
    """
    items = await _call(client().list_models(category))
    if category is None or not category.strip():
        return {"categories": items, "count": len(items)}
    return {"category": category.strip(), "models": items, "count": len(items)}


@mcp.tool(annotations=READ_ONLY)
async def get_node_info(
    node_class: str | None = None,
    search: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Inspect a ComfyUI node's exact input/output schema (node_class) or search node names (search).

    Provide either node_class for full schema details or search to find matching
    node classes before authoring custom workflows. Note: wakes ComfyUI if asleep.
    """
    has_class = bool(node_class and node_class.strip())
    has_search = bool(search and search.strip())
    if not has_class and not has_search:
        raise ToolError("Provide node_class (exact ComfyUI node name) or search (substring filter)")

    if has_class:
        clean_class = node_class.strip()  # type: ignore[union-attr]
        info_map = await _call(client().get_object_info(clean_class))
        schema = info_map.get(clean_class)
        if not isinstance(schema, dict):
            raise ToolError(f"Unknown ComfyUI node class: {clean_class}")
        return {
            "name": schema.get("name", clean_class),
            "display_name": schema.get("display_name", clean_class),
            "category": schema.get("category", ""),
            "description": schema.get("description", ""),
            "input": schema.get("input", {}),
            "output": schema.get("output", []),
            "output_name": schema.get("output_name", []),
            "output_node": bool(schema.get("output_node", False)),
        }

    if not 1 <= limit <= 200:
        raise ToolError("limit must be between 1 and 200")

    query = search.strip().casefold()  # type: ignore[union-attr]
    all_nodes = await _call(client().get_object_info(None))
    matches: list[dict[str, Any]] = []
    for name, schema in sorted(all_nodes.items()):
        if not isinstance(schema, dict):
            continue
        display_name = str(schema.get("display_name") or name)
        category = str(schema.get("category") or "")
        if (
            query in name.casefold()
            or query in display_name.casefold()
            or query in category.casefold()
        ):
            matches.append(
                {
                    "name": name,
                    "display_name": display_name,
                    "category": category,
                    "output_node": bool(schema.get("output_node", False)),
                }
            )
    return {
        "query": search.strip(),  # type: ignore[union-attr]
        "total_matches": len(matches),
        "returned": min(len(matches), limit),
        "nodes": matches[:limit],
    }


@mcp.tool(annotations=READ_ONLY)
async def get_status() -> dict[str, Any]:
    """Wake-safe status check for llama-swap and ComfyUI.

    Queries GET {LLAMA_SWAP_URL}/running first and only calls ComfyUI's /queue
    and /system_stats if comfyui_auto is already running, so checking status
    never accidentally wakes the pod.
    """
    c = client()
    running = await _call(c.get_llama_swap_running())
    comfy_entry = next(
        (entry for entry in running if entry.get("model") == COMFYUI_SWAP_MODEL),
        None,
    )
    running_models = [entry.get("model") for entry in running if entry.get("model")]

    if comfy_entry is None:
        return {
            "comfyui_running": False,
            "state": "asleep",
            "vram_used_mib": 0.0,
            "llama_swap_running": running_models,
            "message": (
                "ComfyUI is asleep (scaled to 0 replicas, 0 MiB VRAM). "
                "Sending a generation request will wake it (~20-60s cold start)."
            ),
        }

    entry_state = str(comfy_entry.get("state") or "ready").lower()
    if entry_state in ("stopped", "unloaded"):
        return {
            "comfyui_running": False,
            "state": "asleep",
            "vram_used_mib": 0.0,
            "llama_swap_running": running_models,
            "message": "ComfyUI is asleep (0 MiB VRAM).",
        }
    if entry_state in ("starting", "loading", "stopping"):
        return {
            "comfyui_running": False,
            "state": entry_state,
            "llama_swap_running": running_models,
            "message": f"ComfyUI is currently {entry_state}.",
        }

    queue = await _call(c.get_queue())
    stats = await _call(c.get_system_stats())

    devices: list[dict[str, Any]] = []
    for dev in stats.get("devices") or []:
        if not isinstance(dev, dict):
            continue
        vram_total = dev.get("vram_total")
        vram_free = dev.get("vram_free")
        vram_used = (
            vram_total - vram_free
            if isinstance(vram_total, (int, float)) and isinstance(vram_free, (int, float))
            else None
        )
        devices.append(
            {
                "name": dev.get("name"),
                "type": dev.get("type"),
                "vram_total_mib": _mib(vram_total),
                "vram_free_mib": _mib(vram_free),
                "vram_used_mib": _mib(vram_used),
                "torch_vram_total_mib": _mib(dev.get("torch_vram_total")),
                "torch_vram_free_mib": _mib(dev.get("torch_vram_free")),
            }
        )

    system_info = stats.get("system") if isinstance(stats.get("system"), dict) else {}
    return {
        "comfyui_running": True,
        "state": entry_state,
        "llama_swap_running": running_models,
        "queue_running": len(queue.get("queue_running") or []),
        "queue_pending": len(queue.get("queue_pending") or []),
        "devices": devices,
        "system": {
            "comfyui_version": system_info.get("comfyui_version"),
            "pytorch_version": system_info.get("pytorch_version"),
            "python_version": system_info.get("python_version"),
        },
    }


@mcp.tool(annotations=IDEMPOTENT_WRITE)
async def unload_comfyui() -> dict[str, Any]:
    """Immediately unload comfyui_auto in llama-swap, scaling ComfyUI to 0 and freeing VRAM."""
    return await _call(client().unload_comfyui())


def main() -> None:
    global _settings
    try:
        _settings = Settings.from_env()
    except ComfyUIError as exc:
        raise SystemExit(f"comfyui-mcp: {exc}") from exc
    mcp.run("stdio")


if __name__ == "__main__":
    main()
