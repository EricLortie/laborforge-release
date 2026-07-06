"""Local Piper voice catalog helpers.

A Piper voice *is* a LocalAI model (``vits-piper-en_GB-alan-medium``) — the model
carries the voice identity. There is no ``/v1/voices`` enumeration for Piper the
way ElevenLabs has one, so the catalog endpoint enumerates **installed** LocalAI
models and labels them by parsing the model id (with a small gender hint table the
id can't carry). This module is the single source of truth shared by the catalog
endpoint, the roster installer (`scripts/setup_local_voice.py`), and the bulk
voice-assignment tool.

See docs/architecture/MULTIPROVIDER_AGENT_VOICE.md.
"""
from __future__ import annotations

from typing import Dict, List, Optional

# Gender can't be derived from a Piper model id, so a small hint table for the
# well-known rhasspy/piper voices. Unknown names simply omit gender.
GENDER_HINTS: Dict[str, str] = {
    "amy": "female",
    "kristin": "female",
    "kathleen": "female",
    "jenny": "female",
    "jenny_dioco": "female",
    "alba": "female",
    "southern_english_female": "female",
    "libritts": "female",
    "ryan": "male",
    "joe": "male",
    "danny": "male",
    "alan": "male",
    "kusal": "male",
    "northern_english_male": "male",
    "southern_english_male": "male",
    "lessac": "neutral",
    "bryce": "male",
    "norman": "male",
}

# The curated roster the installer installs and the bulk tool rotates through.
# Gender-balanced, distinguishable English voices so a multi-speaker "podcast" of
# agents sounds distinct. Every id below is VERIFIED present in the LocalAI
# gallery (sherpa-onnx variants — the proven CPU install path; see
# setup_local_voice.py). The *installed* set queried from LocalAI is always the
# source of truth for what's actually available; this is just what the installer
# tries to fetch.
RECOMMENDED_ROSTER: List[str] = [
    "vits-piper-en_US-amy-sherpa",                      # female, US (proven default)
    "vits-piper-en_GB-jenny_dioco-medium-sherpa",       # female, GB
    "vits-piper-en_GB-southern_english_female-medium-sherpa",  # female, GB
    "vits-piper-en_GB-alan-medium-sherpa",              # male, GB
    "vits-piper-en_GB-northern_english_male-medium-sherpa",    # male, GB
    "vits-piper-en_GB-southern_english_male-medium-sherpa",    # male, GB
]


def is_piper_model(model_id: Optional[str]) -> bool:
    """True if a LocalAI model id is a *served* Piper TTS voice.

    LocalAI lists everything in /models including the raw downloaded archives
    (``vits-piper-en_GB-alan-medium.tar.bz2``) — those carry a file extension and
    are NOT selectable voices, so a dot in the id excludes them. A configured
    voice id (``vits-piper-en_GB-alan-medium-sherpa``) has no extension.
    """
    if not isinstance(model_id, str):
        return False
    mid = model_id.lower()
    if "." in mid:  # raw artifact (.tar.bz2 / .onnx / .yaml), not a servable voice
        return False
    return mid.startswith("vits-piper-") or mid.startswith("piper-")


def parse_piper_model_id(model_id: str) -> Dict[str, Optional[str]]:
    """Derive display metadata from a Piper model id.

    ``vits-piper-en_GB-alan-medium`` -> name "Alan", language "en_GB",
    accent "GB", quality "medium", gender "male", label "Alan (GB, male)".
    Robust to unknown shapes — falls back to the raw id.
    """
    raw = model_id
    body = model_id
    for prefix in ("vits-piper-", "piper-"):
        if body.startswith(prefix):
            body = body[len(prefix):]
            break

    parts = body.split("-")
    language = parts[0] if parts else ""
    name = parts[1] if len(parts) > 1 else body
    quality = parts[2] if len(parts) > 2 else ""
    accent = language.split("_")[-1] if "_" in language else language
    display_name = name.replace("_", " ").title() if name else raw
    gender = GENDER_HINTS.get(name.lower()) if name else None

    qualifiers = ", ".join(b for b in (accent, gender) if b)
    label = f"{display_name} ({qualifiers})" if qualifiers else display_name

    return {
        "model_id": raw,
        "name": display_name,
        "label": label,
        "language": language,
        "accent": accent,
        "quality": quality,
        "gender": gender,
    }


def catalog_entry(model_id: str) -> Dict[str, object]:
    """A catalog row for an installed Piper voice, shaped like the EL catalog.

    For Piper the model id *is* the selectable voice identity, so it is returned
    as ``voice_id`` for shape parity with the ElevenLabs catalog; the frontend
    stores it as the provider model under ``settings.voice.providers``.
    """
    meta = parse_piper_model_id(model_id)
    return {
        "voice_id": model_id,
        "name": meta["label"],
        "category": meta.get("accent") or "",
        "description": f"Local Piper voice ({meta.get('language') or 'local'})",
        "preview_url": "",
        "free_users_allowed": True,
        "gender": meta.get("gender") or "",
    }
