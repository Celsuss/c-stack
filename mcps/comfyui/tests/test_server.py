import asyncio
import base64
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from comfyui_mcp import server
from comfyui_mcp.client import (
    ComfyUIClient,
    ComfyUIError,
    Settings,
    build_ssl_verify,
    derive_llama_swap_url,
)
from comfyui_mcp.workflows import build_flux2_workflow

FAKE_PNG = b"\x89PNG\r\n\x1a\nfake-png-payload"
FAKE_PNG_2 = b"\x89PNG\r\n\x1a\nfake-png-payload-2"


class FakeHomelab:
    """In-memory mock for llama-swap + ComfyUI behind /comfyui."""

    def __init__(self, *, comfyui_running: bool = False) -> None:
        self.requests: list[httpx.Request] = []
        self.comfyui_running = comfyui_running
        self.comfyui_state = "ready" if comfyui_running else "stopped"
        self.other_running_models: list[dict[str, Any]] = []
        self.poll_empties_before_ready = 2
        self.next_prompt_error: dict[str, Any] | None = None
        self.history_error_entry: dict[str, Any] | None = None
        self.history_override_status: int | None = None
        self.prompts: dict[str, dict[str, Any]] = {}
        self.poll_counts: dict[str, int] = {}
        self.images: dict[str, bytes] = {}
        self.uploaded: list[dict[str, Any]] = []
        self.models: dict[str, list[str]] = {
            "diffusion_models": [
                "flux-2-klein-4b.safetensors",
                "flux-2-klein-base-4b.safetensors",
            ],
            "text_encoders": ["qwen_3_4b.safetensors"],
            "vae": ["flux2-vae.safetensors"],
            "checkpoints": [],
        }
        self.object_info: dict[str, dict[str, Any]] = {
            "Flux2Scheduler": {
                "name": "Flux2Scheduler",
                "display_name": "Flux2 Scheduler",
                "category": "sampling/custom_sampling/schedulers",
                "description": "Compute sigmas for FLUX.2.",
                "input": {
                    "required": {
                        "steps": ["INT", {"default": 20, "min": 1}],
                        "width": ["INT", {"default": 1024, "step": 16}],
                        "height": ["INT", {"default": 1024, "step": 16}],
                    }
                },
                "output": ["SIGMAS"],
                "output_name": ["SIGMAS"],
                "output_node": False,
            },
            "EmptyFlux2LatentImage": {
                "name": "EmptyFlux2LatentImage",
                "display_name": "Empty Flux 2 Latent Image",
                "category": "latent",
                "description": "",
                "input": {"required": {"width": ["INT"], "height": ["INT"], "batch_size": ["INT"]}},
                "output": ["LATENT"],
                "output_name": ["LATENT"],
                "output_node": False,
            },
            "SaveImage": {
                "name": "SaveImage",
                "display_name": "Save Image",
                "category": "image",
                "description": "",
                "input": {"required": {"images": ["IMAGE"], "filename_prefix": ["STRING"]}},
                "output": [],
                "output_name": [],
                "output_node": True,
            },
        }
        self._counter = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        method = request.method

        # --- llama-swap root endpoints ---
        if path == "/running" and method == "GET":
            running = list(self.other_running_models)
            if self.comfyui_running:
                running.append({"model": "comfyui_auto", "state": self.comfyui_state})
            return httpx.Response(200, json={"running": running})

        if path == "/api/models/unload/comfyui_auto" and method == "POST":
            self.comfyui_running = False
            self.comfyui_state = "stopped"
            return httpx.Response(200, text="OK")

        # --- ComfyUI proxy endpoints under /comfyui ---
        if not path.startswith("/comfyui/"):
            return httpx.Response(404, json={"message": f"Unexpected path {path}"})
        subpath = path.removeprefix("/comfyui")

        # Enforce proxy constraint: WebSockets must never be used.
        if subpath == "/ws":
            return httpx.Response(409, text="WebSocket ignored by llama-swap")

        if subpath == "/prompt" and method == "POST":
            # Cold-start wake-up: waking request starts ComfyUI and evicts LLMs.
            self.comfyui_running = True
            self.comfyui_state = "ready"
            self.other_running_models = []

            if self.next_prompt_error is not None:
                err = self.next_prompt_error
                self.next_prompt_error = None
                return httpx.Response(400, json=err)

            body = json.loads(request.content)
            workflow = body["prompt"]
            self._counter += 1
            prompt_id = f"prompt-{self._counter}"
            self.prompts[prompt_id] = workflow
            self.poll_counts[prompt_id] = 0

            # Determine batch size from EmptyFlux2LatentImage if present.
            batch_size = 1
            for node in workflow.values():
                if isinstance(node, dict) and node.get("class_type") == "EmptyFlux2LatentImage":
                    batch_size = int(node.get("inputs", {}).get("batch_size", 1))
            for idx in range(batch_size):
                fname = f"comfy_{prompt_id}_{idx + 1:04d}.png"
                self.images[fname] = FAKE_PNG if idx == 0 else FAKE_PNG_2

            return httpx.Response(200, json={"prompt_id": prompt_id, "number": self._counter})

        if subpath.startswith("/history/") and method == "GET":
            if self.history_override_status is not None:
                return httpx.Response(self.history_override_status, text="ComfyUI stopped")
            prompt_id = subpath.removeprefix("/history/")
            count = self.poll_counts.get(prompt_id, 0) + 1
            self.poll_counts[prompt_id] = count

            if count <= self.poll_empties_before_ready:
                return httpx.Response(200, json={})

            if self.history_error_entry is not None:
                return httpx.Response(200, json={prompt_id: self.history_error_entry})

            matching_files = sorted(
                fname for fname in self.images if fname.startswith(f"comfy_{prompt_id}_")
            )
            return httpx.Response(
                200,
                json={
                    prompt_id: {
                        "outputs": {
                            "13": {
                                "images": [
                                    {"filename": fname, "subfolder": "", "type": "output"}
                                    for fname in matching_files
                                ]
                            }
                        },
                        "status": {
                            "status_str": "success",
                            "completed": True,
                            "messages": [
                                ["execution_start", {"prompt_id": prompt_id}],
                                ["execution_success", {"prompt_id": prompt_id}],
                            ],
                        },
                    }
                },
            )

        if subpath == "/view" and method == "GET":
            fname = request.url.params.get("filename", "")
            if fname not in self.images:
                return httpx.Response(404, text="not found")
            return httpx.Response(
                200, content=self.images[fname], headers={"content-type": "image/png"}
            )

        if subpath == "/upload/image" and method == "POST":
            raw_body = request.content.decode("latin1")
            self.uploaded.append({"body": raw_body, "headers": dict(request.headers)})
            # Extract filename from multipart Content-Disposition header.
            marker = 'filename="'
            idx = raw_body.find(marker)
            fname = raw_body[idx + len(marker) :].split('"', 1)[0] if idx >= 0 else "upload.png"
            subfolder = ""
            if 'name="subfolder"' in raw_body:
                after = raw_body.split('name="subfolder"', 1)[1]
                subfolder = after.split("\r\n\r\n", 1)[1].split("\r\n", 1)[0]
            return httpx.Response(
                200, json={"name": fname, "subfolder": subfolder, "type": "input"}
            )

        if subpath == "/models" and method == "GET":
            self.comfyui_running = True
            return httpx.Response(200, json=sorted(self.models.keys()))

        if subpath.startswith("/models/") and method == "GET":
            self.comfyui_running = True
            category = subpath.removeprefix("/models/")
            if category not in self.models:
                return httpx.Response(404, json={"message": f"Unknown category {category}"})
            return httpx.Response(200, json=self.models[category])

        if subpath == "/object_info" and method == "GET":
            self.comfyui_running = True
            return httpx.Response(200, json=self.object_info)

        if subpath.startswith("/object_info/") and method == "GET":
            self.comfyui_running = True
            node_class = subpath.removeprefix("/object_info/")
            if node_class in self.object_info:
                return httpx.Response(200, json={node_class: self.object_info[node_class]})
            return httpx.Response(200, json={})

        if subpath == "/queue" and method == "GET":
            if not self.comfyui_running:
                return httpx.Response(409, text="stopped")
            return httpx.Response(
                200,
                json={"queue_running": [["job-1"]], "queue_pending": [["job-2"], ["job-3"]]},
            )

        if subpath == "/system_stats" and method == "GET":
            self.comfyui_running = True
            return httpx.Response(
                200,
                json={
                    "system": {
                        "comfyui_version": "0.3.26",
                        "pytorch_version": "2.6.0+cu124",
                        "python_version": "3.12.9",
                    },
                    "devices": [
                        {
                            "name": "cuda:0 NVIDIA GeForce RTX 4070 Ti SUPER",
                            "type": "cuda",
                            "vram_total": 16 * 1024 * 1024 * 1024,
                            "vram_free": 6 * 1024 * 1024 * 1024,
                            "torch_vram_total": 10 * 1024 * 1024 * 1024,
                            "torch_vram_free": 1 * 1024 * 1024 * 1024,
                        }
                    ],
                },
            )

        return httpx.Response(404, json={"message": f"Unhandled {method} {path}"})


def make_client(
    fake: FakeHomelab,
    *,
    default_output_dir: Path | None = None,
    timeout_seconds: float = 30.0,
    poll_interval_seconds: float = 0.0,
) -> ComfyUIClient:
    settings = Settings(
        base_url="https://llama-swap.homelab.local/comfyui/",
        timeout_seconds=timeout_seconds,
        default_output_dir=default_output_dir,
        poll_interval_seconds=poll_interval_seconds,
    )
    return ComfyUIClient(settings, transport=httpx.MockTransport(fake.handler))


@pytest.fixture
def fake():
    homelab = FakeHomelab(comfyui_running=False)
    client = make_client(homelab)
    server.set_client(client)
    yield homelab
    server.set_client(None)
    asyncio.run(client.aclose())


def call_raw(name: str, **arguments: Any):
    result = asyncio.run(server.mcp.call_tool(name, arguments))
    if result.is_error:
        raise ToolError(result.content[0].text)
    return result


def call(name: str, **arguments: Any) -> Any:
    result = call_raw(name, **arguments)
    structured = result.structured_content
    if structured is not None:
        return structured.get("result", structured)
    return json.loads(result.content[0].text)


# --- Registration & configuration tests ---


def test_tools_are_registered():
    names = {tool.name for tool in asyncio.run(server.mcp.list_tools())}
    assert names == {
        "generate_image",
        "run_workflow",
        "upload_image",
        "list_models",
        "get_node_info",
        "get_status",
        "unload_comfyui",
    }


def test_settings_url_derivation_and_env(monkeypatch, tmp_path):
    assert (
        derive_llama_swap_url("https://llama-swap.homelab.local/comfyui/")
        == "https://llama-swap.homelab.local"
    )
    assert (
        derive_llama_swap_url("https://llama-swap.tail5517c5.ts.net/comfyui")
        == "https://llama-swap.tail5517c5.ts.net"
    )
    assert (
        derive_llama_swap_url("http://llama-swap.ai-workloads.svc.cluster.local:8080/comfyui")
        == "http://llama-swap.ai-workloads.svc.cluster.local:8080"
    )

    monkeypatch.setenv("COMFYUI_BASE_URL", "https://llama-swap.tail5517c5.ts.net/comfyui///")
    monkeypatch.delenv("LLAMA_SWAP_URL", raising=False)
    monkeypatch.setenv("COMFYUI_TIMEOUT_SECONDS", "240")
    monkeypatch.setenv("COMFYUI_DEFAULT_OUTPUT_DIR", str(tmp_path))
    monkeypatch.setenv("COMFYUI_TLS_VERIFY", "false")
    monkeypatch.delenv("COMFYUI_CA_BUNDLE", raising=False)

    settings = Settings.from_env()
    assert settings.base_url == "https://llama-swap.tail5517c5.ts.net/comfyui"
    assert settings.llama_swap_url == "https://llama-swap.tail5517c5.ts.net"
    assert settings.timeout_seconds == 240.0
    assert settings.default_output_dir == tmp_path
    assert settings.tls_verify is False
    assert build_ssl_verify(tls_verify=False) is False


def test_settings_validation_errors(monkeypatch, tmp_path):
    monkeypatch.setenv("COMFYUI_TIMEOUT_SECONDS", "not-a-number")
    with pytest.raises(ComfyUIError, match="COMFYUI_TIMEOUT_SECONDS"):
        Settings.from_env()

    monkeypatch.setenv("COMFYUI_TIMEOUT_SECONDS", "0")
    with pytest.raises(ComfyUIError, match="COMFYUI_TIMEOUT_SECONDS"):
        Settings.from_env()

    monkeypatch.setenv("COMFYUI_TIMEOUT_SECONDS", "120")
    monkeypatch.setenv("COMFYUI_TLS_VERIFY", "maybe")
    with pytest.raises(ComfyUIError, match="COMFYUI_TLS_VERIFY"):
        Settings.from_env()

    with pytest.raises(ComfyUIError, match="CA bundle path does not exist"):
        build_ssl_verify(tls_verify=True, ca_bundle=str(tmp_path / "missing.pem"))


# --- Workflow generation tests ---


def test_flux2_distilled_workflow_structure():
    built = build_flux2_workflow("pixel art knight sprite", seed=42)
    wf = built.workflow

    assert built.model == "distilled"
    assert built.unet_name == "flux-2-klein-4b.safetensors"
    assert built.steps == 4
    assert built.cfg == 1.0
    assert built.seed == 42
    assert built.width == 1024
    assert built.height == 1024

    class_types = {node["class_type"] for node in wf.values()}
    assert "CheckpointLoaderSimple" not in class_types
    assert wf["1"]["class_type"] == "UNETLoader"
    assert wf["1"]["inputs"] == {
        "unet_name": "flux-2-klein-4b.safetensors",
        "weight_dtype": "default",
    }
    assert wf["2"]["class_type"] == "CLIPLoader"
    assert wf["2"]["inputs"] == {"clip_name": "qwen_3_4b.safetensors", "type": "flux2"}
    assert wf["3"]["class_type"] == "VAELoader"
    assert wf["3"]["inputs"] == {"vae_name": "flux2-vae.safetensors"}
    assert wf["4"]["class_type"] == "CLIPTextEncode"
    assert wf["4"]["inputs"] == {"text": "pixel art knight sprite", "clip": ["2", 0]}
    assert wf["5"]["class_type"] == "ConditioningZeroOut"
    assert wf["5"]["inputs"] == {"conditioning": ["4", 0]}
    assert wf["6"]["class_type"] == "EmptyFlux2LatentImage"
    assert wf["6"]["inputs"] == {"width": 1024, "height": 1024, "batch_size": 1}
    assert wf["7"]["class_type"] == "RandomNoise"
    assert wf["7"]["inputs"] == {"noise_seed": 42}
    assert wf["8"]["class_type"] == "KSamplerSelect"
    assert wf["8"]["inputs"] == {"sampler_name": "euler"}
    assert wf["9"]["class_type"] == "Flux2Scheduler"
    assert wf["9"]["inputs"] == {"steps": 4, "width": 1024, "height": 1024}
    assert wf["10"]["class_type"] == "CFGGuider"
    assert wf["10"]["inputs"] == {
        "model": ["1", 0],
        "positive": ["4", 0],
        "negative": ["5", 0],
        "cfg": 1.0,
    }
    assert wf["11"]["class_type"] == "SamplerCustomAdvanced"
    assert wf["12"]["class_type"] == "VAEDecode"
    assert wf["13"]["class_type"] == "SaveImage"


def test_flux2_base_workflow_and_dimension_snapping():
    built = build_flux2_workflow(
        "isometric tavern",
        model="base",
        negative_prompt="blurry, watermark",
        width=500,
        height=777,
    )
    wf = built.workflow
    assert built.unet_name == "flux-2-klein-base-4b.safetensors"
    assert built.steps == 20
    assert built.cfg == 5.0
    assert built.width == 496
    assert built.height == 784
    assert built.width_snapped is True
    assert built.height_snapped is True
    assert built.negative_prompt_ignored is False
    assert wf["5"]["class_type"] == "CLIPTextEncode"
    assert wf["5"]["inputs"] == {"text": "blurry, watermark", "clip": ["2", 0]}
    assert wf["6"]["inputs"]["width"] == 496
    assert wf["6"]["inputs"]["height"] == 784
    assert wf["9"]["inputs"] == {"steps": 20, "width": 496, "height": 784}


# --- Tool tests ---


def test_wake_safe_get_status_when_asleep(fake):
    fake.other_running_models = [{"model": "qwen4", "state": "ready"}]

    status = call("get_status")

    assert status["comfyui_running"] is False
    assert status["state"] == "asleep"
    assert status["vram_used_mib"] == 0.0
    assert status["llama_swap_running"] == ["qwen4"]
    # Must NEVER touch any /comfyui/* endpoint when asleep!
    assert [(r.method, str(r.url)) for r in fake.requests] == [
        ("GET", "https://llama-swap.homelab.local/running")
    ]
    assert fake.comfyui_running is False


def test_wake_safe_get_status_when_starting(fake):
    fake.comfyui_running = True
    fake.comfyui_state = "starting"

    status = call("get_status")
    assert status["comfyui_running"] is False
    assert status["state"] == "starting"
    assert len(fake.requests) == 1


def test_get_status_when_running_reports_queue_and_vram(fake):
    fake.comfyui_running = True
    fake.comfyui_state = "ready"

    status = call("get_status")

    assert status["comfyui_running"] is True
    assert status["queue_running"] == 1
    assert status["queue_pending"] == 2
    assert status["devices"][0]["vram_total_mib"] == 16384.0
    assert status["devices"][0]["vram_free_mib"] == 6144.0
    assert status["devices"][0]["vram_used_mib"] == 10240.0
    assert [r.url.path for r in fake.requests] == [
        "/running",
        "/comfyui/queue",
        "/comfyui/system_stats",
    ]


def test_generate_image_cold_start_polls_and_saves_to_disk(fake, tmp_path):
    assert fake.comfyui_running is False
    out_file = tmp_path / "assets" / "sprites" / "hero.png"

    result = call_raw(
        "generate_image",
        prompt="isometric dungeon chest",
        output_path=str(out_file),
        seed=12345,
        width=512,
        height=512,
    )

    # Default return_image=False: only text block, no ImageContent.
    assert [block.type for block in result.content] == ["text"]
    meta = result.structured_content
    assert meta["prompt_id"] == "prompt-1"
    assert meta["model"] == "distilled"
    assert meta["seed"] == 12345
    assert meta["steps"] == 4
    assert meta["cfg"] == 1.0
    assert meta["saved_paths"] == [str(out_file.resolve())]
    assert out_file.read_bytes() == FAKE_PNG

    # Verify HTTP-only flow under /comfyui prefix (no /ws) and polling occurred.
    paths = [(r.method, r.url.path) for r in fake.requests]
    assert paths == [
        ("POST", "/comfyui/prompt"),
        ("GET", "/comfyui/history/prompt-1"),
        ("GET", "/comfyui/history/prompt-1"),
        ("GET", "/comfyui/history/prompt-1"),
        ("GET", "/comfyui/view"),
    ]
    assert fake.comfyui_running is True


def test_generate_image_return_image_and_batch(fake, tmp_path):
    out_file = tmp_path / "tile.png"

    result = call_raw(
        "generate_image",
        prompt="stone floor tile",
        model="base",
        negative_prompt="text",
        output_path=str(out_file),
        batch_size=2,
        return_image=True,
    )

    assert [block.type for block in result.content] == ["text", "image", "image"]
    assert base64.b64decode(result.content[1].data) == FAKE_PNG
    assert base64.b64decode(result.content[2].data) == FAKE_PNG_2
    assert result.content[1].mime_type == "image/png"

    meta = result.structured_content
    assert len(meta["saved_paths"]) == 2
    assert Path(meta["saved_paths"][0]).name == "tile_1.png"
    assert Path(meta["saved_paths"][1]).name == "tile_2.png"
    assert Path(meta["saved_paths"][0]).read_bytes() == FAKE_PNG
    assert Path(meta["saved_paths"][1]).read_bytes() == FAKE_PNG_2


def test_generate_image_uses_default_output_dir(tmp_path):
    fake = FakeHomelab(comfyui_running=True)
    client = make_client(fake, default_output_dir=tmp_path / "default_out")
    server.set_client(client)
    try:
        meta = call("generate_image", prompt="forest clearing", seed=7, negative_prompt="fog")
        assert len(meta["saved_paths"]) == 1
        saved = Path(meta["saved_paths"][0])
        assert saved.parent == (tmp_path / "default_out").resolve()
        assert saved.read_bytes() == FAKE_PNG
        assert any("negative_prompt was ignored" in note for note in meta["notes"])
    finally:
        server.set_client(None)
        asyncio.run(client.aclose())


def test_run_workflow_from_file_and_dict(fake, tmp_path):
    workflow = build_flux2_workflow("potion icon", seed=9).workflow
    wf_path = tmp_path / "potion.json"
    wf_path.write_text(json.dumps(workflow), encoding="utf-8")
    out_dir = tmp_path / "out"

    meta = call("run_workflow", workflow=str(wf_path), output_dir=str(out_dir))
    assert meta["prompt_id"] == "prompt-1"
    assert len(meta["saved_paths"]) == 1
    assert Path(meta["saved_paths"][0]).read_bytes() == FAKE_PNG

    meta2 = call("run_workflow", workflow=workflow)
    assert meta2["prompt_id"] == "prompt-2"
    assert meta2["saved_paths"] == []


def test_run_workflow_rejects_ui_format(fake):
    with pytest.raises(ToolError, match="UI format"):
        call("run_workflow", workflow={"nodes": [{"id": 1}], "links": []})


def test_history_execution_error_fails_fast(fake):
    fake.poll_empties_before_ready = 1
    fake.history_error_entry = {
        "outputs": {},
        "status": {
            "status_str": "error",
            "completed": False,
            "messages": [
                ["execution_start", {"prompt_id": "prompt-1"}],
                [
                    "execution_error",
                    {
                        "node_id": "1",
                        "node_type": "UNETLoader",
                        "exception_type": "FileNotFoundError",
                        "exception_message": "Model missing: flux-2-klein-4b.safetensors",
                    },
                ],
            ],
        },
    }

    with pytest.raises(
        ToolError, match=r"node 1 \(UNETLoader\): FileNotFoundError: Model missing"
    ):
        call("generate_image", prompt="sword", seed=1)

    # Stopped immediately after seeing the error on poll #2.
    assert fake.poll_counts["prompt-1"] == 2


def test_prompt_validation_error_surfaces_node_errors(fake):
    fake.next_prompt_error = {
        "error": {"type": "prompt_outputs_failed_validation", "message": "Prompt failed"},
        "node_errors": {
            "1": {
                "class_type": "UNETLoader",
                "errors": [{"message": "Value not in list: bad.safetensors"}],
            }
        },
    }

    with pytest.raises(
        ToolError, match=r"Prompt failed.*node 1 \(UNETLoader\): Value not in list"
    ):
        call("generate_image", prompt="shield", seed=1)


def test_history_conflict_409_surfaces_clear_error(fake):
    fake.history_override_status = 409
    with pytest.raises(ToolError, match="409 Conflict.*scaled to zero or unloaded"):
        call("generate_image", prompt="helmet", seed=1)


def test_polling_timeout_raises_tool_error():
    fake = FakeHomelab(comfyui_running=True)
    fake.poll_empties_before_ready = 10_000
    client = make_client(fake, timeout_seconds=0.05, poll_interval_seconds=0.01)
    server.set_client(client)
    try:
        with pytest.raises(ToolError, match="Timed out"):
            call("generate_image", prompt="never finishes", seed=1)
    finally:
        server.set_client(None)
        asyncio.run(client.aclose())


def test_upload_image(fake, tmp_path):
    img = tmp_path / "ref_sprite.png"
    img.write_bytes(FAKE_PNG)

    uploaded = call("upload_image", path=str(img), subfolder="refs", overwrite=True)
    assert uploaded == {
        "name": "ref_sprite.png",
        "subfolder": "refs",
        "type": "input",
        "reference": "refs/ref_sprite.png",
    }
    assert fake.requests[-1].url.path == "/comfyui/upload/image"
    assert len(fake.uploaded) == 1

    with pytest.raises(ToolError, match="Local image file not found"):
        call("upload_image", path=str(tmp_path / "missing.png"))


def test_list_models(fake):
    cats = call("list_models")
    assert cats["categories"] == ["checkpoints", "diffusion_models", "text_encoders", "vae"]

    diff = call("list_models", category="diffusion_models")
    assert diff["category"] == "diffusion_models"
    assert diff["models"] == [
        "flux-2-klein-4b.safetensors",
        "flux-2-klein-base-4b.safetensors",
    ]

    ckpts = call("list_models", category="checkpoints")
    assert ckpts["models"] == []

    with pytest.raises(ToolError, match="Invalid model category"):
        call("list_models", category="../etc")


def test_get_node_info_exact_and_search(fake):
    schema = call("get_node_info", node_class="Flux2Scheduler")
    assert schema["name"] == "Flux2Scheduler"
    assert schema["output"] == ["SIGMAS"]
    assert "steps" in schema["input"]["required"]

    found = call("get_node_info", search="flux2")
    assert found["total_matches"] == 2
    assert [n["name"] for n in found["nodes"]] == ["EmptyFlux2LatentImage", "Flux2Scheduler"]

    with pytest.raises(ToolError, match="Unknown ComfyUI node class"):
        call("get_node_info", node_class="DoesNotExist")

    with pytest.raises(ToolError, match="Provide node_class.*or search"):
        call("get_node_info")


def test_unload_comfyui_and_subsequent_wake_safe_status(fake):
    fake.comfyui_running = True
    fake.comfyui_state = "ready"

    unloaded = call("unload_comfyui")
    assert unloaded == {
        "unloaded": True,
        "model": "comfyui_auto",
        "status_code": 200,
        "detail": "OK",
    }
    assert fake.requests[-1].method == "POST"
    assert str(fake.requests[-1].url) == (
        "https://llama-swap.homelab.local/api/models/unload/comfyui_auto"
    )

    fake.requests.clear()
    status = call("get_status")
    assert status["comfyui_running"] is False
    assert status["state"] == "asleep"
    assert len(fake.requests) == 1
