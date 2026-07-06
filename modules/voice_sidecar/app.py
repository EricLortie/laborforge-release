import logging
import os
from typing import Optional, AsyncIterator, Tuple

from fastapi import FastAPI, HTTPException, Body, Request
from fastapi.responses import StreamingResponse, Response, JSONResponse

logger = logging.getLogger(__name__)

app = FastAPI(title="Voice Sidecar", version="0.1.0")
def _build_wav_from_pcm(pcm: bytes, sample_rate: int = 16000, channels: int = 1, bits_per_sample: int = 16) -> bytes:
    """Construct a minimal WAV file from raw PCM S16LE bytes."""
    import struct
    # Ensure even number of bytes for 16-bit samples
    if len(pcm) % 2 == 1:
        pcm = pcm[:-1]
    byte_rate = sample_rate * channels * bits_per_sample // 8
    block_align = channels * bits_per_sample // 8
    data_size = len(pcm)
    riff_chunk_size = 36 + data_size
    header = b"".join([
        b"RIFF",
        struct.pack('<I', riff_chunk_size),
        b"WAVE",
        b"fmt ",
        struct.pack('<I', 16),                 # PCM fmt chunk size
        struct.pack('<H', 1),                  # audio format = 1 (PCM)
        struct.pack('<H', channels),
        struct.pack('<I', sample_rate),
        struct.pack('<I', byte_rate),
        struct.pack('<H', block_align),
        struct.pack('<H', bits_per_sample),
        b"data",
        struct.pack('<I', data_size),
    ])
    return header + pcm



@app.get("/health")
async def health():
    return {"status": "healthy"}


def _try_import(names: Tuple[str, ...]) -> Tuple[Optional[object], Optional[str], Optional[str]]:
    """Attempt to import a module by any of several names.
    Returns (module, used_name, version) or (None, None, None)."""
    import importlib
    from importlib import metadata
    for name in names:
        try:
            mod = importlib.import_module(name)
            try:
                # best-effort to get version from distribution name similar to module
                candidates = (name, name.replace("_", "-"), name.replace(".", "-"))
                version = None
                for dist in candidates:
                    try:
                        version = metadata.version(dist)  # type: ignore[arg-type]
                        break
                    except Exception:
                        continue
            except Exception:
                version = None
            return mod, name, version
        except Exception:
            continue
    return None, None, None


def _load_realtimetts_or_raise():
    mod, used, version = _try_import(("realtimetts", "RealtimeTTS", "realtime_tts"))
    if not mod:
        logger.error("RealTimeTTS import failed. Tried module names: %s", ["realtimetts", "RealtimeTTS", "realtime_tts"])
        raise HTTPException(status_code=500, detail="RealTimeTTS library not installed in sidecar. Rebuild voice image.")
    logger.info("RealTimeTTS loaded using module '%s'%s", used, f" (version {version})" if version else "")
    return mod


def _get_symbol(mod: object, candidates: Tuple[Tuple[Optional[str], str], ...]) -> object:
    """Try to resolve a class/function from a module using several (submodule, name) options."""
    import importlib
    # try top-level first
    for submod, name in candidates:
        try:
            if submod is None:
                sym = getattr(mod, name)
                return sym
        except Exception:
            continue
    # then try submodules
    base = getattr(mod, "__name__", "realtimetts")
    for submod, name in candidates:
        if submod:
            for root in (base, "realtimetts"):
                try:
                    m = importlib.import_module(f"{root}.{submod}")
                    sym = getattr(m, name)
                    return sym
                except Exception:
                    continue
    raise AttributeError("symbol not found")


@app.get("/debug")
async def debug_info():
    import sys, os
    return {
        "python": sys.version,
        "env": {
            "ELEVENLABS_TTS_MODEL": os.environ.get("ELEVENLABS_TTS_MODEL", ""),
            "VOICE_SIDECAR_JWT_SECRET_present": bool(os.environ.get("VOICE_SIDECAR_JWT_SECRET")),
            "API_INTERNAL_URL": os.environ.get("API_INTERNAL_URL", ""),
        }
    }


@app.on_event("startup")
async def _startup_log():
    # Emit one-time diagnostics to help ops
    logger.info("Voice sidecar starting: Deepgram STT + ElevenLabs TTS via HTTP")

def _verify_jwt(request: Request) -> dict:
    import os
    import importlib
    jwt = importlib.import_module("jwt")
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing bearer token")
    token = auth.split(" ", 1)[1]
    secret = os.environ.get("VOICE_SIDECAR_JWT_SECRET")
    if not secret:
        environment = os.environ.get("ENVIRONMENT", "development").lower()
        if environment == "production":
            raise HTTPException(
                status_code=500,
                detail="Server misconfiguration: VOICE_SIDECAR_JWT_SECRET not set"
            )
        logger.warning("Using default voice secret - DO NOT USE IN PRODUCTION")
        secret = "dev-secret"
    try:
        # Allow small clock skew to avoid transient 401s due to container time drift
        return jwt.decode(token, secret, algorithms=["HS256"], options={"require": ["exp"]}, leeway=10)
    except Exception as e:
        raise HTTPException(status_code=401, detail=f"Invalid token: {e}")


async def _resolve_elevenlabs_voice_id(client, api_key: str, candidate: str) -> str:
    """Resolve friendly voice name (e.g., 'Rachel') to ElevenLabs voice_id; return candidate if already an ID."""
    import re
    if re.fullmatch(r"[A-Za-z0-9_-]{16,}", candidate or ""):
        return candidate
    try:
        vr = await client.get(
            "https://api.elevenlabs.io/v1/voices",
            headers={"xi-api-key": api_key, "Accept": "application/json"},
            timeout=15.0,
        )
        if vr.status_code >= 400:
            logger.warning("/voices elevenlabs error %s: %s", vr.status_code, vr.text)
            return candidate
        data = vr.json() or {}
        voices = data.get("voices", [])
        name = (candidate or "").strip().lower()
        for v in voices:
            if (v.get("name") or "").strip().lower() == name and v.get("voice_id"):
                logger.info("Resolved ElevenLabs voice '%s' -> '%s'", candidate, v.get("voice_id"))
                return v.get("voice_id")
    except Exception as e:
        logger.warning("Failed to resolve ElevenLabs voice '%s': %s", candidate, e)
    return candidate

# --- Vendor-agnostic TTS dispatch -------------------------------------------
# Providers are selected by the caller (payload["provider"], resolved from
# voice_mode.traditional.tts_provider in seeded YAML). No provider in the
# payload keeps the historical ElevenLabs path (back-compat). Models are
# never defaulted in code (platform policy) — fail loud instead.

SUPPORTED_TTS_PROVIDERS = ("elevenlabs", "deepgram", "openai_compatible")

# Local OpenAI-compatible voice engine (LocalAI) for free/offline TTS (Piper) +
# STT (Whisper) in local mode. Default endpoint as seen from the voice-sidecar
# container (same docker network); base_url INCLUDES /v1. Overridable per-request
# (voice_config.base_url) or via env. No cloud API key is involved.
DEFAULT_LOCAL_VOICE_ENDPOINT = "http://localai:8080/v1"


def _local_voice_base_url(src: Optional[dict]) -> str:
    import os
    bu = (src.get("base_url") if isinstance(src, dict) else None)
    bu = bu or os.environ.get("LF_LOCAL_MODELS_VOICE_ENDPOINT") or DEFAULT_LOCAL_VOICE_ENDPOINT
    return bu.rstrip("/")


async def _localai_speech(client, base_url: str, text: str, model: str, voice: Optional[str]) -> bytes:
    """LocalAI (OpenAI-compatible) TTS: POST /audio/speech -> WAV audio bytes.

    LocalAI's sherpa-onnx (Piper) backend returns WAV regardless of the
    requested response_format; we ask for wav and label the Response audio/wav
    so it's accurate. Downstream consumers (PyAV in agent_voice_chat_service,
    the browser) decode by content, so WAV is fine.
    """
    body = {"model": model, "input": text, "response_format": "wav"}
    if voice:
        body["voice"] = voice
    r = await client.post(f"{base_url}/audio/speech", json=body)
    if r.status_code >= 400:
        logger.error("/tts localai error %s: %s", r.status_code, r.text[:300])
        raise HTTPException(status_code=502, detail=f"localai tts {r.status_code}")
    return r.content


async def _localai_transcribe(client, base_url: str, wav_bytes: bytes, model: str, language: Optional[str]) -> dict:
    """LocalAI (OpenAI-compatible) STT: POST /audio/transcriptions -> {text}."""
    files = {"file": ("audio.wav", wav_bytes, "audio/wav")}
    data = {"model": model, "response_format": "json"}
    if language:
        data["language"] = language
    r = await client.post(f"{base_url}/audio/transcriptions", files=files, data=data)
    if r.status_code >= 400:
        logger.error("/stt localai error %s: %s", r.status_code, r.text[:300])
        raise HTTPException(status_code=502, detail=f"localai stt {r.status_code}")
    return r.json()


# Deepgram's /v1/speak REST endpoint caps the per-request text length; split
# long inputs on whitespace below the cap. The hot path (sentence-streaming
# from voice_websocket) sends one sentence per call, far under the cap.
DEEPGRAM_SPEAK_MAX_CHARS = 1800


def _resolve_tts_provider(payload: dict) -> str:
    provider = (payload.get("provider") or "elevenlabs").strip().lower()
    if provider not in SUPPORTED_TTS_PROVIDERS:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Unsupported TTS provider '{provider}'. "
                f"Supported: {', '.join(SUPPORTED_TTS_PROVIDERS)}"
            ),
        )
    return provider


def _resolve_tts_model(payload: dict, provider: str) -> str:
    import os

    model = payload.get("model")
    if not model and provider == "elevenlabs":
        # Operator-supplied deployment override; historical behavior.
        model = os.environ.get("ELEVENLABS_TTS_MODEL")
    if not model:
        raise HTTPException(
            status_code=400,
            detail=(
                "TTS model is required: pass ``model`` in the request payload "
                "(from voice_mode.traditional.tts_model in YAML)"
                + (
                    " or set ELEVENLABS_TTS_MODEL on the voice-sidecar container."
                    if provider == "elevenlabs"
                    else ". Deepgram Aura voices are encoded in the model id."
                )
            ),
        )
    return model


def _split_text_for_tts(text: str, max_len: int = DEEPGRAM_SPEAK_MAX_CHARS) -> list:
    """Whitespace-split ``text`` into chunks of at most ``max_len`` chars."""
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= max_len:
        return [text]
    chunks, current = [], ""
    for word in text.split(" "):
        candidate = (current + " " + word).strip()
        if len(candidate) > max_len and current:
            chunks.append(current)
            current = word
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


async def _deepgram_tts(client, api_key: str, text: str, model: str) -> bytes:
    """Synthesize ``text`` via Deepgram Aura, returning MP3 bytes.

    MP3 is Deepgram's REST default and matches the ElevenLabs branch's
    output contract; MP3 frames are self-delimiting so concatenated
    segments play as one stream.
    """
    segments = []
    for chunk in _split_text_for_tts(text):
        tr = await client.post(
            "https://api.deepgram.com/v1/speak",
            params={"model": model},
            headers={
                "Authorization": f"Token {api_key}",
                "Content-Type": "application/json",
            },
            json={"text": chunk},
        )
        if tr.status_code >= 400:
            logger.error("/tts deepgram error %s: %s", tr.status_code, tr.text)
            tr.raise_for_status()
        segments.append(tr.content)
    return b"".join(segments)


@app.post("/tts")
async def tts_endpoint(request: Request, payload: dict = Body(...)):
    try:
        claims = _verify_jwt(request)
        text: str = payload.get("text", "")
        if not text:
            raise HTTPException(status_code=400, detail="Missing text")
        provider = _resolve_tts_provider(payload)
        voice_id: Optional[str] = payload.get("voice_id")
        if provider == "elevenlabs" and not voice_id:
            # Aura encodes the voice in the model id; only ElevenLabs needs one.
            raise HTTPException(status_code=400, detail="Missing voice_id")
        language: Optional[str] = payload.get("language")
        import os, httpx

        # Local OpenAI-compatible TTS (LocalAI Piper) — no cloud key, base_url
        # from voice_config (or the sidecar default). Returns MP3 like the others.
        if provider == "openai_compatible":
            base_url = _local_voice_base_url(payload)
            model = payload.get("model") or "piper"
            async with httpx.AsyncClient(timeout=60.0) as client:
                audio = await _localai_speech(client, base_url, text, model, payload.get("voice"))
            return Response(content=audio, media_type="audio/wav")

        eid = int(claims.get("ecosystem_id", 0))
        if not eid:
            raise HTTPException(status_code=400, detail="ecosystem_id missing in token")
        internal_url = os.environ.get("API_INTERNAL_URL", "http://api:8000")
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.get(
                f"{internal_url}/api/internal/voice/provider-key",
                params={"provider": provider, "ecosystem_id": str(eid)},
                headers={"Authorization": request.headers.get("Authorization", "")},
            )
            r.raise_for_status()
            api_key = (r.json() or {}).get("api_key")
            if not api_key:
                raise HTTPException(status_code=404, detail=f"{provider.upper()}_API_KEY not found")
            model = _resolve_tts_model(payload, provider)

            if provider == "deepgram":
                audio = await _deepgram_tts(client, api_key, text, model)
                return Response(content=audio, media_type="audio/mpeg")

            resolved_voice = await _resolve_elevenlabs_voice_id(client, api_key, voice_id)
            tts_url = f"https://api.elevenlabs.io/v1/text-to-speech/{resolved_voice}/stream"
            # Request MP3 for maximum browser compatibility
            body = {"text": text, "model_id": model, "output_format": "mp3_44100_128"}
            if language:
                body["language"] = language
            tr = await client.post(tts_url, headers={"xi-api-key": api_key, "Accept": "audio/mpeg"}, json=body)
            if tr.status_code >= 400:
                logger.error("/tts elevenlabs error %s: %s", tr.status_code, tr.text)
                tr.raise_for_status()
            return Response(content=tr.content, media_type="audio/mpeg")
    except HTTPException:
        raise
    except Exception as e:
        logger.error("/tts error: %s", e)
        return JSONResponse(status_code=500, content={"error": "tts_failed", "detail": str(e)})


@app.post("/tts/stream")
async def tts_stream_endpoint(request: Request, payload: dict = Body(...)):
    try:
        claims = _verify_jwt(request)
        text: str = payload.get("text", "")
        if not text:
            raise HTTPException(status_code=400, detail="Missing text")
        provider = _resolve_tts_provider(payload)
        voice_id: Optional[str] = payload.get("voice_id")
        if provider == "elevenlabs" and not voice_id:
            # Aura encodes the voice in the model id; only ElevenLabs needs one.
            raise HTTPException(status_code=400, detail="Missing voice_id")
        import os, httpx
        eid = int(claims.get("ecosystem_id", 0))
        if not eid:
            raise HTTPException(status_code=400, detail="ecosystem_id missing in token")
        internal_url = os.environ.get("API_INTERNAL_URL", "http://api:8000")
        # NOTE: Providers return a single MP3 buffer for this endpoint.
        # We intentionally do the network call here (not inside a StreamingResponse generator)
        # so that HTTP errors are surfaced cleanly instead of becoming "incomplete chunked read".
        async with httpx.AsyncClient(timeout=None) as client:
            r = await client.get(
                f"{internal_url}/api/internal/voice/provider-key",
                params={"provider": provider, "ecosystem_id": str(eid)},
                headers={"Authorization": request.headers.get("Authorization", "")},
            )
            r.raise_for_status()
            api_key = (r.json() or {}).get("api_key")
            if not api_key:
                raise HTTPException(status_code=404, detail=f"{provider.upper()}_API_KEY not found")

            model = _resolve_tts_model(payload, provider)

            if provider == "deepgram":
                audio = await _deepgram_tts(client, api_key, text, model)
                return Response(content=audio, media_type="audio/mpeg")

            resolved_voice = await _resolve_elevenlabs_voice_id(client, api_key, voice_id)
            tts_url = f"https://api.elevenlabs.io/v1/text-to-speech/{resolved_voice}/stream"

            body = {"text": text, "model_id": model, "output_format": "mp3_44100_128"}
            tr = await client.post(tts_url, headers={"xi-api-key": api_key, "Accept": "audio/mpeg"}, json=body)
            if tr.status_code >= 400:
                logger.error("/tts/stream elevenlabs error %s: %s", tr.status_code, tr.text)
                error_text = tr.text or ""
                if "voice_not_found" in error_text or '"voice_not_found"' in error_text:
                    raise HTTPException(
                        status_code=400,
                        detail="TTS voice not found. Configure a valid ElevenLabs voice in agent or ecosystem settings.",
                    )
                raise HTTPException(status_code=502, detail="TTS provider returned an error")

            return Response(content=tr.content, media_type="audio/mpeg")
    except HTTPException:
        raise
    except Exception as e:
        logger.error("/tts/stream error: %s", e)
        return JSONResponse(status_code=500, content={"error": "tts_stream_failed", "detail": str(e)})


@app.post("/stt")
async def stt_endpoint(request: Request):
    try:
        _verify_jwt(request)
        import os, httpx
        params = dict(request.query_params)
        sample_rate = int(params.get("sample_rate", "16000"))
        language = params.get("language") or "en"
        stt_provider = (params.get("provider") or "deepgram").strip().lower()
        pcm = await request.body()
        if len(pcm) < int(0.1 * sample_rate * 2):
            return {"text": "", "confidence": 0.0, "language": language}

        # Local OpenAI-compatible STT (LocalAI Whisper) — no cloud key, base_url
        # from voice_config (or the sidecar default).
        if stt_provider == "openai_compatible":
            base_url = _local_voice_base_url(params)
            stt_model = params.get("model") or "whisper-small"
            wav_bytes = _build_wav_from_pcm(pcm, sample_rate, 1, 16)
            async with httpx.AsyncClient(timeout=60.0) as client:
                j = await _localai_transcribe(client, base_url, wav_bytes, stt_model, language)
            return {"text": (j.get("text") or "").strip(), "confidence": 1.0, "language": language}

        model = params.get("model") or os.environ.get("DEEPGRAM_STT_MODEL", "nova-2")
        claims = _verify_jwt(request)
        eid = int(claims.get("ecosystem_id", 0))
        if not eid:
            raise HTTPException(status_code=400, detail="ecosystem_id missing in token")
        internal_url = os.environ.get("API_INTERNAL_URL", "http://api:8000")
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.get(
                f"{internal_url}/api/internal/voice/provider-key",
                params={"provider": "deepgram", "ecosystem_id": str(eid)},
                headers={"Authorization": request.headers.get("Authorization", "")},
            )
            r.raise_for_status()
            dg_key = (r.json() or {}).get("api_key")
            if not dg_key:
                raise HTTPException(status_code=404, detail="DEEPGRAM_API_KEY not found")
            # Wrap incoming PCM S16LE into WAV for robust ingestion
            wav_bytes = _build_wav_from_pcm(pcm, sample_rate, 1, 16)

            qs = {"model": model, "smart_format": "true", "punctuate": "true", "language": language}
            dg_url = "https://api.deepgram.com/v1/listen"
            tr = await client.post(dg_url, params=qs, headers={"Authorization": f"Token {dg_key}", "Content-Type": "audio/wav"}, content=wav_bytes)
            if tr.status_code >= 400:
                logger.error("/stt deepgram error %s: %s", tr.status_code, tr.text)
                tr.raise_for_status()
            data = tr.json()
            text = ""; conf = 0.0
            try:
                alts = data["results"]["channels"][0]["alternatives"]
                if alts:
                    text = (alts[0].get("transcript") or "").strip()
                    conf = float(alts[0].get("confidence") or 0.0)
            except Exception:
                pass
            return {"text": text or "", "confidence": conf, "language": language}
    except HTTPException:
        raise
    except Exception as e:
        logger.error("/stt error: %s", e)
        return JSONResponse(status_code=500, content={"error": "stt_failed", "detail": str(e)})


# helper for debug
def _has_subattr(mod: object, pair: Tuple[str, str]) -> bool:
    import importlib
    sub, name = pair
    try:
        m = importlib.import_module(f"{getattr(mod,'__name__','realtimetts')}.{sub}")
        return hasattr(m, name)
    except Exception:
        return False


