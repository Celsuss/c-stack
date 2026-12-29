"""FLUX.2 [Klein] 4B workflow builder and ComfyUI history helpers."""

from __future__ import annotations

from dataclasses import dataclass
import secrets
from typing import Any, Literal

ModelVariant = Literal["distilled", "base"]

TEXT_ENCODER_MODEL = "qwen_3_4b.safetensors"
VAE_MODEL = "flux2-vae.safetensors"
SAMPLER_NAME = "euler"

MIN_DIMENSION = 16
MAX_DIMENSION = 4096
DIMENSION_STEP = 16
MAX_BATCH_SIZE = 16
MAX_SEED = 2**53  # Safe exact integer across JSON and JavaScript runtimes.


@dataclass(frozen=True)
class ModelPreset:
    name: ModelVariant
    unet_name: str
    default_steps: int
    default_cfg: float
    supports_negative_prompt: bool


MODEL_PRESETS: dict[ModelVariant, ModelPreset] = {
    "distilled": ModelPreset(
        name="distilled",
        unet_name="flux-2-klein-4b.safetensors",
        default_steps=4,
        default_cfg=1.0,
        supports_negative_prompt=False,
    ),
    "base": ModelPreset(
        name="base",
        unet_name="flux-2-klein-base-4b.safetensors",
        default_steps=20,
        default_cfg=5.0,
        supports_negative_prompt=True,
    ),
}


@dataclass(frozen=True)
class BuiltWorkflow:
    workflow: dict[str, Any]
    model: ModelVariant
    unet_name: str
    width: int
    height: int
    width_snapped: bool
    height_snapped: bool
    steps: int
    cfg: float
    seed: int
    batch_size: int
    negative_prompt_ignored: bool


def snap_dimension(value: int, *, label: str) -> tuple[int, bool]:
    """Validate a dimension and snap it to the nearest multiple of 16."""
    if value <= 0 or value > MAX_DIMENSION:
        raise ValueError(f"{label} must be between 1 and {MAX_DIMENSION} (got {value})")
    snapped = max(MIN_DIMENSION, ((value + DIMENSION_STEP // 2) // DIMENSION_STEP) * DIMENSION_STEP)
    snapped = min(MAX_DIMENSION, snapped)
    return snapped, snapped != value


def build_flux2_workflow(
    prompt: str,
    *,
    model: ModelVariant = "distilled",
    negative_prompt: str | None = None,
    width: int = 1024,
    height: int = 1024,
    steps: int | None = None,
    cfg: float | None = None,
    seed: int | None = None,
    batch_size: int = 1,
    filename_prefix: str = "comfyui_mcp",
) -> BuiltWorkflow:
    """Build a verified ComfyUI API workflow for the split FLUX.2 [Klein] 4B models."""
    if not prompt or not prompt.strip():
        raise ValueError("prompt must not be empty")
    if model not in MODEL_PRESETS:
        raise ValueError(f"Unsupported model {model!r}; expected 'distilled' or 'base'")
    if not 1 <= batch_size <= MAX_BATCH_SIZE:
        raise ValueError(f"batch_size must be between 1 and {MAX_BATCH_SIZE} (got {batch_size})")

    preset = MODEL_PRESETS[model]
    resolved_width, width_snapped = snap_dimension(width, label="width")
    resolved_height, height_snapped = snap_dimension(height, label="height")
    resolved_steps = preset.default_steps if steps is None else steps
    resolved_cfg = preset.default_cfg if cfg is None else cfg
    resolved_seed = secrets.randbelow(MAX_SEED) if seed is None else seed

    if resolved_steps < 1:
        raise ValueError(f"steps must be >= 1 (got {resolved_steps})")
    if resolved_cfg < 0:
        raise ValueError(f"cfg must be >= 0 (got {resolved_cfg})")
    if resolved_seed < 0:
        raise ValueError(f"seed must be >= 0 (got {resolved_seed})")

    negative_prompt_ignored = bool(negative_prompt and not preset.supports_negative_prompt)
    if preset.supports_negative_prompt:
        negative_node: dict[str, Any] = {
            "class_type": "CLIPTextEncode",
            "inputs": {
                "text": negative_prompt or "",
                "clip": ["2", 0],
            },
        }
    else:
        negative_node = {
            "class_type": "ConditioningZeroOut",
            "inputs": {
                "conditioning": ["4", 0],
            },
        }

    workflow: dict[str, Any] = {
        "1": {
            "class_type": "UNETLoader",
            "inputs": {
                "unet_name": preset.unet_name,
                "weight_dtype": "default",
            },
        },
        "2": {
            "class_type": "CLIPLoader",
            "inputs": {
                "clip_name": TEXT_ENCODER_MODEL,
                "type": "flux2",
            },
        },
        "3": {
            "class_type": "VAELoader",
            "inputs": {
                "vae_name": VAE_MODEL,
            },
        },
        "4": {
            "class_type": "CLIPTextEncode",
            "inputs": {
                "text": prompt,
                "clip": ["2", 0],
            },
        },
        "5": negative_node,
        "6": {
            "class_type": "EmptyFlux2LatentImage",
            "inputs": {
                "width": resolved_width,
                "height": resolved_height,
                "batch_size": batch_size,
            },
        },
        "7": {
            "class_type": "RandomNoise",
            "inputs": {
                "noise_seed": resolved_seed,
            },
        },
        "8": {
            "class_type": "KSamplerSelect",
            "inputs": {
                "sampler_name": SAMPLER_NAME,
            },
        },
        "9": {
            "class_type": "Flux2Scheduler",
            "inputs": {
                "steps": resolved_steps,
                "width": resolved_width,
                "height": resolved_height,
            },
        },
        "10": {
            "class_type": "CFGGuider",
            "inputs": {
                "model": ["1", 0],
                "positive": ["4", 0],
                "negative": ["5", 0],
                "cfg": resolved_cfg,
            },
        },
        "11": {
            "class_type": "SamplerCustomAdvanced",
            "inputs": {
                "noise": ["7", 0],
                "guider": ["10", 0],
                "sampler": ["8", 0],
                "sigmas": ["9", 0],
                "latent_image": ["6", 0],
            },
        },
        "12": {
            "class_type": "VAEDecode",
            "inputs": {
                "samples": ["11", 0],
                "vae": ["3", 0],
            },
        },
        "13": {
            "class_type": "SaveImage",
            "inputs": {
                "images": ["12", 0],
                "filename_prefix": filename_prefix,
            },
        },
    }

    return BuiltWorkflow(
        workflow=workflow,
        model=model,
        unet_name=preset.unet_name,
        width=resolved_width,
        height=resolved_height,
        width_snapped=width_snapped,
        height_snapped=height_snapped,
        steps=resolved_steps,
        cfg=resolved_cfg,
        seed=resolved_seed,
        batch_size=batch_size,
        negative_prompt_ignored=negative_prompt_ignored,
    )


def extract_history_error(entry: dict[str, Any]) -> str | None:
    """Return a human-readable error message if a ComfyUI history entry failed."""
    status = entry.get("status")
    if not isinstance(status, dict):
        return None
    status_str = status.get("status_str")
    messages = status.get("messages") or []

    for msg in messages:
        if not isinstance(msg, list) or not msg:
            continue
        event = msg[0]
        payload = msg[1] if len(msg) > 1 and isinstance(msg[1], dict) else {}
        if event == "execution_error":
            node_id = payload.get("node_id", "?")
            node_type = payload.get("node_type", "unknown")
            exc_type = payload.get("exception_type") or "Error"
            exc_message = str(payload.get("exception_message") or "").strip()
            detail = f"{exc_type}: {exc_message}" if exc_message else exc_type
            return f"ComfyUI execution error in node {node_id} ({node_type}): {detail}"
        if event == "execution_interrupted":
            node_id = payload.get("node_id", "?")
            node_type = payload.get("node_type", "unknown")
            return f"ComfyUI execution interrupted at node {node_id} ({node_type})"

    if status_str == "error":
        return f"ComfyUI execution failed (status=error, messages={messages!r})"
    return None


def is_history_complete(entry: dict[str, Any]) -> bool:
    """Return True when a ComfyUI history entry represents a completed execution."""
    status = entry.get("status")
    if isinstance(status, dict):
        if status.get("status_str") in ("success", "error"):
            return True
        if status.get("completed") is True:
            return True
    return bool(entry.get("outputs"))


def extract_output_images(entry: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract ordered image/animation descriptors from a ComfyUI history entry."""
    outputs = entry.get("outputs")
    if not isinstance(outputs, dict):
        return []
    images: list[dict[str, Any]] = []
    for node_id in sorted(outputs.keys(), key=lambda key: (len(str(key)), str(key))):
        node_out = outputs[node_id]
        if not isinstance(node_out, dict):
            continue
        for key in ("images", "gifs"):
            items = node_out.get(key)
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict) or not item.get("filename"):
                    continue
                images.append(
                    {
                        "node_id": str(node_id),
                        "filename": str(item["filename"]),
                        "subfolder": str(item.get("subfolder") or ""),
                        "type": str(item.get("type") or "output"),
                    }
                )
    return images
