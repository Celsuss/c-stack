# ADR-0005: ComfyUI MCP designed for `llama-swap` scale-to-zero and FLUX.2 [Klein] 4B

- Date: 2026-12-29
- Status: Proposed

## Context and decision drivers

Agents across local coding harnesses need to generate game assets and execute
custom ComfyUI workflows against the homelab ComfyUI deployment hosted behind
`llama-swap` (`/comfyui`). ComfyUI shares a single 16 GiB RTX 4070 Ti SUPER GPU
with local LLMs in an exclusive `llama-swap` group (`comfyui_auto`, idle TTL
600s) that scales ComfyUI down to `0` replicas when idle or evicted.

Drivers:

- Follow the repository's custom MCP server architecture
  ([ADR-0002](0002-custom-mcp-servers-as-uv-python-projects.md)): standalone
  uv-managed Python project under `mcps/comfyui/`, official `mcp` 2.x SDK over
  stdio, `httpx`, pytest unit tests, and registration through `mcps/servers.json`.
- Never fight `llama-swap`'s scale-to-zero behavior:
  - Cold starts take ~20–60s before returning HTTP 200.
  - `llama-swap` ignores `GET /ws`, `GET /api/jobs`, and static asset `GET`s
    (returning `409 Conflict` when stopped), and WebSocket traffic does not
    refresh the idle TTL.
  - Background polling would prevent ComfyUI from ever scaling back to zero.
  - Status checks must not accidentally wake ComfyUI.
- The instance has an empty `/models/checkpoints` directory and instead hosts
  split FLUX.2 [Klein] 4B weights (`diffusion_models`, `text_encoders`, `vae`).
- Game-dev workflows prefer writing PNG assets directly into the project tree
  rather than flooding model context windows with base64 images.

## Decision

- Place the server at `mcps/comfyui/` (`comfyui-mcp`) and register it in
  `mcps/servers.json` and `mcp.just` (`comfyui-setup`, `comfyui`, `comfyui-test`).
- Use HTTP-only polling on `GET /history/{prompt_id}` while a prompt is actively
  executing; never connect to `/ws` and never run background heartbeats or idle
  pollers. Use a generous default timeout (`COMFYUI_TIMEOUT_SECONDS=300`) so
  cold-start wake-ups succeed cleanly.
- Make `get_status` wake-safe by querying `GET {LLAMA_SWAP_URL}/running` first
  and only querying ComfyUI's `/queue` and `/system_stats` when `comfyui_auto`
  is already loaded and ready. Expose `unload_comfyui`
  (`POST {LLAMA_SWAP_URL}/api/models/unload/comfyui_auto`) so harnesses can free
  VRAM immediately after generating assets.
- Build `generate_image` around the verified split FLUX.2 [Klein] 4B ComfyUI
  graph (`UNETLoader`, `CLIPLoader(type="flux2")`, `VAELoader`,
  `EmptyFlux2LatentImage`, `RandomNoise`, `KSamplerSelect`, `Flux2Scheduler`,
  `CFGGuider`, `SamplerCustomAdvanced`, `VAEDecode`, `SaveImage`), defaulting to
  the 4-step distilled model (`flux-2-klein-4b.safetensors`, `steps=4`,
  `cfg=1.0`, `ConditioningZeroOut`) with an opt-in `model="base"` preset
  (`flux-2-klein-base-4b.safetensors`, `steps=20`, `cfg=5.0`, second
  `CLIPTextEncode` for `negative_prompt`). Snap dimensions to multiples of 16.
- Support optional game-asset workflow extensions directly on `generate_image`
  without changing plain txt2img graphs when omitted:
  - `reference_images`: auto-upload local files (or accept uploaded ComfyUI
    filenames) and chain `LoadImage` → `ImageScaleToTotalPixels` (`lanczos`,
    `1.0` MP, `resolution_steps=16`) → `VAEEncode` → `ReferenceLatent` onto
    both positive and negative conditioning streams.
  - `loras`: validate against `GET /models/loras` and chain
    `LoraLoaderModelOnly` after `UNETLoader` (FLUX.2 Klein uses a Qwen text
    encoder, so model-only LoRA loading avoids CLIP loader mismatches).
  - `remove_background` (and standalone `remove_background` tool): validate
    against `GET /models/background_removal` (supporting
    `COMFYUI_BG_REMOVAL_MODEL` or auto-selecting the first installed model,
    failing fast when empty) and wire `LoadBackgroundRemovalModel` →
    `RemoveBackground` (foreground `MASK`) → `InvertMask` →
    `JoinImageWithAlpha` → `SaveImage` to emit RGBA PNGs with alpha
    transparency.
- Default `return_image=false` on `generate_image` and `run_workflow` so assets
  are saved locally (`output_path`/`output_dir`/`COMFYUI_DEFAULT_OUTPUT_DIR`)
  with compact structured metadata; allow `return_image=true` to append MCP
  `ImageContent` blocks when visual inspection is desired.
- Respect standard TLS trust configuration (`SSL_CERT_FILE`, `SSL_CERT_DIR`,
  system trust store, and `NODE_EXTRA_CA_CERTS`) plus optional
  `COMFYUI_CA_BUNDLE` and `COMFYUI_TLS_VERIFY` overrides.

## Alternatives considered

- **WebSocket progress streaming via `/ws`.** Standard for direct ComfyUI
  clients, but incompatible with `llama-swap`'s `comfyui_auto` proxy rules
  (`409 Conflict` when stopped and no idle-TTL refresh).
- **`CheckpointLoaderSimple` default workflow.** Fails on this instance because
  `/models/checkpoints` is empty and FLUX.2 [Klein] 4B uses split UNET/CLIP/VAE
  loaders with `EmptyFlux2LatentImage` and `Flux2Scheduler`.
- **Always returning inline base64 images.** Convenient for one-off inspection
  but bloats harness context during multi-asset game-dev iterations where files
  are written into the repository tree.

## Consequences

- Agents can check GPU state safely, generate FLUX.2 assets directly to disk,
  run arbitrary API workflows, upload reference images, inspect models/nodes,
  and explicitly release VRAM when done.
- Custom model additions remain accessible without code changes through
  `list_models`, `get_node_info`, and `run_workflow`.
- If the installed FLUX.2 [Klein] 4B filenames change on the homelab instance,
  the preset constants in `workflows.py` will need an update (while
  `run_workflow` continues to work with any workflow JSON).

## Related records

- Supersedes/extends pattern in [ADR-0002](0002-custom-mcp-servers-as-uv-python-projects.md)
- Implementation: [`mcps/comfyui/`](../../mcps/comfyui/), [`mcps/servers.json`](../../mcps/servers.json), [`mcp.just`](../../mcp.just)
