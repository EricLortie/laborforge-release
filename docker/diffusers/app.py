"""
Minimal Diffusers serving engine (dev-only local image provider #2).

A tiny, headless HTTP wrapper around the HuggingFace `diffusers` library — NOT a
power UI (those were deliberately rejected; images come via agents). It exposes
the small native API that `DiffusersBackend` speaks:

  GET  /healthz   -> {"ready", "model", "device"}
  POST /generate  -> image/png bytes   (body: prompt, width, height, steps, ...)

The pipeline loads lazily on the first /generate (weights download from HF Hub
on first use; cache it via a volume on $HF_HOME). Device auto-detects CUDA, else
CPU. Everything is configurable by env so an operator can point it at a bigger
model / GPU without editing code. See docs/architecture/LOCAL_IMAGE_GENERATION.md.
"""

import io
import os
import threading

from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel

# Default model: a permissive, CPU-viable SD 1.5 (community mirror; the original
# runwayml repo was removed). Point at SDXL / FLUX / a turbo model on a GPU via
# DIFFUSERS_MODEL. Mirrors LF_LOCAL_MODELS_IMAGE_MODEL for the LocalAI engine.
MODEL = os.getenv("DIFFUSERS_MODEL", "stable-diffusion-v1-5/stable-diffusion-v1-5")
DEVICE_OVERRIDE = (os.getenv("DIFFUSERS_DEVICE", "") or "").strip()
# Few steps by default so a CPU generation actually finishes in budget.
DEFAULT_STEPS = int(os.getenv("DIFFUSERS_STEPS", "8") or "8")

app = FastAPI(title="laborforge-diffusers")

_pipe = None
_lock = threading.Lock()


def _resolve_device() -> str:
    if DEVICE_OVERRIDE:
        return DEVICE_OVERRIDE
    try:
        import torch

        return "cuda" if torch.cuda.is_available() else "cpu"
    except Exception:
        return "cpu"


def _get_pipe():
    global _pipe
    if _pipe is None:
        with _lock:
            if _pipe is None:
                import torch
                from diffusers import DiffusionPipeline

                device = _resolve_device()
                dtype = torch.float16 if device == "cuda" else torch.float32
                pipe = DiffusionPipeline.from_pretrained(
                    MODEL, torch_dtype=dtype, safety_checker=None
                )
                _pipe = pipe.to(device)
    return _pipe


class GenRequest(BaseModel):
    prompt: str
    model: str | None = None  # accepted for parity; engine serves one MODEL
    width: int = 512
    height: int = 512
    steps: int | None = None
    guidance_scale: float | None = None
    negative_prompt: str | None = None
    seed: int | None = None


@app.get("/healthz")
def healthz():
    # 200 once the server is up; `ready` reflects whether weights are loaded.
    return {"ready": _pipe is not None, "model": MODEL, "device": _resolve_device()}


@app.post("/generate")
def generate(req: GenRequest):
    try:
        import torch

        pipe = _get_pipe()
        kwargs = {
            "prompt": req.prompt,
            "width": req.width,
            "height": req.height,
            "num_inference_steps": req.steps or DEFAULT_STEPS,
        }
        if req.guidance_scale is not None:
            kwargs["guidance_scale"] = req.guidance_scale
        if req.negative_prompt:
            kwargs["negative_prompt"] = req.negative_prompt
        if req.seed is not None:
            kwargs["generator"] = torch.Generator(device=_resolve_device()).manual_seed(req.seed)

        image = pipe(**kwargs).images[0]
        buf = io.BytesIO()
        image.save(buf, format="PNG")
        return Response(content=buf.getvalue(), media_type="image/png")
    except Exception as exc:  # noqa: BLE001 — surface engine errors to the backend
        raise HTTPException(status_code=500, detail=f"generation failed: {exc}")
