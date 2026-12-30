"""FLUX.2 [Klein] 4B and background-removal workflow builders plus ComfyUI history helpers."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import secrets
from typing import Any, Literal

ModelVariant = Literal["distilled", "base"]

TEXT_ENCODER_MODEL = "qwen_3_4b.safetensors"
VAE_MODEL = "flux2-vae.safetensors"
SAMPLER_NAME = "euler"

REFERENCE_SCALE_METHOD = "lanczos"
REFERENCE_TARGET_MEGAPIXELS = 1.0
REFERENCE_RESOLUTION_STEPS = 16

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


@dataclass(frozen=True)
class LoraSpec:
    name: str
    strength: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "strength": self.strength}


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
    reference_images: tuple[str, ...] = ()
    loras: tuple[LoraSpec, ...] = ()
    background_removal_model: str | None = None


def normalize_loras(
    loras: Sequence[LoraSpec | Mapping[str, Any]] | None,
) -> tuple[LoraSpec, ...]:
    """Validate and normalize LoRA specifications into LoraSpec tuples."""
    if not loras:
        return ()
    normalized: list[LoraSpec] = []
    for idx, entry in enumerate(loras):
        if isinstance(entry, LoraSpec):
            name = entry.name.strip()
            strength = entry.strength
        elif isinstance(entry, Mapping):
            raw_name = entry.get("name")
            if not isinstance(raw_name, str) or not raw_name.strip():
                raise ValueError(f"loras[{idx}] must include a non-empty string 'name'")
            name = raw_name.strip()
            raw_strength = entry.get("strength", 1.0)
            if isinstance(raw_strength, bool) or not isinstance(raw_strength, (int, float)):
                raise ValueError(
                    f"loras[{idx}].strength must be a number (got {raw_strength!r})"
                )
            strength = float(raw_strength)
        else:
            raise ValueError(
                f"loras[{idx}] must be an object with 'name' and optional 'strength'"
            )
        if not name:
            raise ValueError(f"loras[{idx}].name must not be empty")
        normalized.append(LoraSpec(name=name, strength=strength))
    return tuple(normalized)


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
    reference_images: Sequence[str] | None = None,
    loras: Sequence[LoraSpec | Mapping[str, Any]] | None = None,
    background_removal_model: str | None = None,
) -> BuiltWorkflow:
    """Build a verified ComfyUI API workflow for the split FLUX.2 [Klein] 4B models.

    When reference_images, loras, and background_removal_model are omitted, this
    produces the exact 13-node plain text-to-image graph ("1".."13").
    """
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
    resolved_loras = normalize_loras(loras)
    resolved_refs = tuple(ref.strip() for ref in (reference_images or ()) if ref and ref.strip())
    if reference_images and len(resolved_refs) != len(reference_images):
        raise ValueError("reference_images entries must not be empty")
    resolved_bg_model = (
        background_removal_model.strip()
        if background_removal_model and background_removal_model.strip()
        else None
    )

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

    next_node_num = 14

    def alloc_id() -> str:
        nonlocal next_node_num
        node_id = str(next_node_num)
        next_node_num += 1
        return node_id

    extra_nodes: dict[str, dict[str, Any]] = {}

    # 1. Optional LoRA chain (LoraLoaderModelOnly — FLUX.2 Klein uses a Qwen text encoder).
    model_ref: list[Any] = ["1", 0]
    for lora in resolved_loras:
        lora_id = alloc_id()
        extra_nodes[lora_id] = {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {
                "model": model_ref,
                "lora_name": lora.name,
                "strength_model": lora.strength,
            },
        }
        model_ref = [lora_id, 0]

    # 2. Optional ReferenceLatent chain (official FLUX.2 [Klein] 4B Image Edit wiring:
    # LoadImage -> ImageScaleToTotalPixels -> VAEEncode -> ReferenceLatent on both
    # positive and negative conditioning streams).
    positive_ref: list[Any] = ["4", 0]
    negative_ref: list[Any] = ["5", 0]
    for ref_name in resolved_refs:
        load_id = alloc_id()
        scale_id = alloc_id()
        encode_id = alloc_id()
        pos_ref_id = alloc_id()
        neg_ref_id = alloc_id()
        extra_nodes[load_id] = {
            "class_type": "LoadImage",
            "inputs": {
                "image": ref_name,
            },
        }
        extra_nodes[scale_id] = {
            "class_type": "ImageScaleToTotalPixels",
            "inputs": {
                "image": [load_id, 0],
                "upscale_method": REFERENCE_SCALE_METHOD,
                "megapixels": REFERENCE_TARGET_MEGAPIXELS,
                "resolution_steps": REFERENCE_RESOLUTION_STEPS,
            },
        }
        extra_nodes[encode_id] = {
            "class_type": "VAEEncode",
            "inputs": {
                "pixels": [scale_id, 0],
                "vae": ["3", 0],
            },
        }
        extra_nodes[pos_ref_id] = {
            "class_type": "ReferenceLatent",
            "inputs": {
                "conditioning": positive_ref,
                "latent": [encode_id, 0],
            },
        }
        extra_nodes[neg_ref_id] = {
            "class_type": "ReferenceLatent",
            "inputs": {
                "conditioning": negative_ref,
                "latent": [encode_id, 0],
            },
        }
        positive_ref = [pos_ref_id, 0]
        negative_ref = [neg_ref_id, 0]

    # 3. Optional native background removal (LoadBackgroundRemovalModel -> RemoveBackground
    # -> InvertMask -> JoinImageWithAlpha -> SaveImage).
    save_images_ref: list[Any] = ["12", 0]
    if resolved_bg_model is not None:
        bg_loader_id = alloc_id()
        rembg_id = alloc_id()
        invert_id = alloc_id()
        join_id = alloc_id()
        extra_nodes[bg_loader_id] = {
            "class_type": "LoadBackgroundRemovalModel",
            "inputs": {
                "bg_removal_name": resolved_bg_model,
            },
        }
        extra_nodes[rembg_id] = {
            "class_type": "RemoveBackground",
            "inputs": {
                "bg_removal_model": [bg_loader_id, 0],
                "image": ["12", 0],
            },
        }
        extra_nodes[invert_id] = {
            "class_type": "InvertMask",
            "inputs": {
                "mask": [rembg_id, 0],
            },
        }
        extra_nodes[join_id] = {
            "class_type": "JoinImageWithAlpha",
            "inputs": {
                "image": ["12", 0],
                "alpha": [invert_id, 0],
            },
        }
        save_images_ref = [join_id, 0]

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
                "model": model_ref,
                "positive": positive_ref,
                "negative": negative_ref,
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
                "images": save_images_ref,
                "filename_prefix": filename_prefix,
            },
        },
    }
    workflow.update(extra_nodes)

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
        reference_images=resolved_refs,
        loras=resolved_loras,
        background_removal_model=resolved_bg_model,
    )


def build_remove_background_workflow(
    image_name: str,
    *,
    background_removal_model: str,
    filename_prefix: str = "comfyui_mcp_nobg",
) -> dict[str, Any]:
    """Build a minimal background-removal graph (no diffusion model loaded)."""
    clean_image = image_name.strip()
    clean_model = background_removal_model.strip()
    if not clean_image:
        raise ValueError("image_name must not be empty")
    if not clean_model:
        raise ValueError("background_removal_model must not be empty")

    return {
        "1": {
            "class_type": "LoadImage",
            "inputs": {
                "image": clean_image,
            },
        },
        "2": {
            "class_type": "LoadBackgroundRemovalModel",
            "inputs": {
                "bg_removal_name": clean_model,
            },
        },
        "3": {
            "class_type": "RemoveBackground",
            "inputs": {
                "bg_removal_model": ["2", 0],
                "image": ["1", 0],
            },
        },
        "4": {
            "class_type": "InvertMask",
            "inputs": {
                "mask": ["3", 0],
            },
        },
        "5": {
            "class_type": "JoinImageWithAlpha",
            "inputs": {
                "image": ["1", 0],
                "alpha": ["4", 0],
            },
        },
        "6": {
            "class_type": "SaveImage",
            "inputs": {
                "images": ["5", 0],
                "filename_prefix": filename_prefix,
            },
        },
    }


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
