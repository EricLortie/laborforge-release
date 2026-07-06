"""
Structured lexical voice profiles for agents.

This module intentionally models how an agent writes/speaks in text. It is
separate from TTS/realtime audio configuration stored under settings.voice or
settings.voice_mode.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


VOICE_PROFILE_SETTINGS_KEY = "voice_profile"

_MAX_LIST_ITEMS = 12
_MAX_EXAMPLES = 8
_MAX_TEXT = 800


class VoiceExample(BaseModel):
    """Few-shot example that demonstrates the agent's voice."""

    model_config = ConfigDict(extra="ignore")

    user: str = Field(..., min_length=1, max_length=_MAX_TEXT)
    assistant: str = Field(..., min_length=1, max_length=_MAX_TEXT)
    context: Optional[str] = Field(default=None, max_length=240)
    anti_example: bool = False

    @field_validator("user", "assistant", "context")
    @classmethod
    def _strip_text(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return value.strip()


class SignatureMove(BaseModel):
    """A recurring stylistic habit with frequency guidance."""

    model_config = ConfigDict(extra="ignore")

    pattern: str = Field(..., min_length=1, max_length=240)
    frequency: Optional[str] = Field(default=None, max_length=80)
    guidance: Optional[str] = Field(default=None, max_length=320)

    @field_validator("pattern", "frequency", "guidance")
    @classmethod
    def _strip_text(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return value.strip()


class VoiceProfile(BaseModel):
    """
    Provider-agnostic lexical voice contract for an agent.

    All fields are optional so seed packages can roll this out incrementally,
    but a non-empty profile must contain at least one meaningful voice signal.
    """

    model_config = ConfigDict(extra="ignore")

    archetype: Optional[str] = Field(default=None, max_length=120)
    tone: Dict[str, str] = Field(default_factory=dict)
    diction: Dict[str, Any] = Field(default_factory=dict)
    rhythm: Dict[str, str] = Field(default_factory=dict)
    signature_moves: List[SignatureMove] = Field(default_factory=list)
    boundaries: List[str] = Field(default_factory=list)
    examples: List[VoiceExample] = Field(default_factory=list)
    modality_overrides: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    notes: Optional[str] = Field(default=None, max_length=_MAX_TEXT)

    @field_validator("archetype", "notes")
    @classmethod
    def _strip_optional_text(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("tone", "rhythm")
    @classmethod
    def _normalize_string_map(cls, value: Dict[str, Any]) -> Dict[str, str]:
        if not isinstance(value, dict):
            raise ValueError("must be an object")
        result: Dict[str, str] = {}
        for key, raw in value.items():
            if raw is None:
                continue
            clean_key = str(key).strip()
            clean_value = str(raw).strip()
            if clean_key and clean_value:
                result[clean_key] = clean_value[:120]
        return result

    @field_validator("diction")
    @classmethod
    def _normalize_diction(cls, value: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(value, dict):
            raise ValueError("must be an object")

        result: Dict[str, Any] = {}
        for key, raw in value.items():
            clean_key = str(key).strip()
            if not clean_key or raw is None:
                continue
            if isinstance(raw, list):
                result[clean_key] = _clean_text_list(raw)
            elif isinstance(raw, dict):
                nested = {
                    str(nested_key).strip(): str(nested_value).strip()[:160]
                    for nested_key, nested_value in raw.items()
                    if str(nested_key).strip() and nested_value is not None and str(nested_value).strip()
                }
                if nested:
                    result[clean_key] = nested
            else:
                clean_value = str(raw).strip()
                if clean_value:
                    result[clean_key] = clean_value[:240]
        return result

    @field_validator("boundaries")
    @classmethod
    def _normalize_boundaries(cls, value: List[Any]) -> List[str]:
        return _clean_text_list(value)

    @field_validator("signature_moves")
    @classmethod
    def _cap_signature_moves(cls, value: List[SignatureMove]) -> List[SignatureMove]:
        return value[:_MAX_LIST_ITEMS]

    @field_validator("examples")
    @classmethod
    def _cap_examples(cls, value: List[VoiceExample]) -> List[VoiceExample]:
        return value[:_MAX_EXAMPLES]

    @field_validator("modality_overrides")
    @classmethod
    def _normalize_modality_overrides(cls, value: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        if not isinstance(value, dict):
            raise ValueError("must be an object")
        allowed = {"text", "voice", "video", "sms", "sidebar"}
        result: Dict[str, Dict[str, Any]] = {}
        for modality, raw in value.items():
            clean_modality = str(modality).strip().lower()
            if clean_modality not in allowed or not isinstance(raw, dict):
                continue
            result[clean_modality] = {
                str(key).strip(): _clean_scalar_or_list(val)
                for key, val in raw.items()
                if str(key).strip() and val is not None
            }
        return result

    @model_validator(mode="after")
    def _require_meaningful_content(self) -> "VoiceProfile":
        has_content = any(
            [
                self.archetype,
                self.tone,
                self.diction,
                self.rhythm,
                self.signature_moves,
                self.boundaries,
                self.examples,
                self.modality_overrides,
                self.notes,
            ]
        )
        if not has_content:
            raise ValueError("voice_profile must contain at least one voice signal")
        return self


def normalize_voice_profile(raw: Any) -> Optional[Dict[str, Any]]:
    """
    Validate and normalize a voice profile payload.

    Returns None for absent/empty values so callers can omit the settings key.
    Raises ValueError with a user-facing message for malformed profiles.
    """
    if raw is None:
        return None
    if raw == "":
        return None
    if not isinstance(raw, dict):
        raise ValueError("voice_profile must be an object")

    try:
        profile = VoiceProfile(**raw)
    except Exception as exc:
        raise ValueError(f"Invalid voice_profile: {exc}") from exc

    data = profile.model_dump(exclude_none=True)
    return _drop_empty_values(data) or None


def normalize_settings_voice_profile(settings: Any) -> Any:
    """
    Normalize settings.voice_profile in-place-safe, returning a copied settings dict.
    """
    if settings is None:
        return settings
    if not isinstance(settings, dict):
        raise ValueError("settings must be an object")
    if VOICE_PROFILE_SETTINGS_KEY not in settings:
        return settings

    normalized = normalize_voice_profile(settings.get(VOICE_PROFILE_SETTINGS_KEY))
    result = dict(settings)
    if normalized:
        result[VOICE_PROFILE_SETTINGS_KEY] = normalized
    else:
        result.pop(VOICE_PROFILE_SETTINGS_KEY, None)
    return result


def extract_voice_profile(settings: Any) -> Optional[Dict[str, Any]]:
    """Return a normalized voice profile from an agent settings dict."""
    if not isinstance(settings, dict):
        return None
    return normalize_voice_profile(settings.get(VOICE_PROFILE_SETTINGS_KEY))


def format_voice_profile_for_prompt(settings_or_profile: Any, modality: Optional[str] = None) -> str:
    """
    Render a compact prompt section from a voice profile.

    The rendered contract explicitly yields to accuracy, safety, and user intent
    so style does not override operational requirements.
    """
    raw_profile = settings_or_profile
    if isinstance(settings_or_profile, dict) and VOICE_PROFILE_SETTINGS_KEY in settings_or_profile:
        raw_profile = settings_or_profile.get(VOICE_PROFILE_SETTINGS_KEY)
    elif isinstance(settings_or_profile, dict):
        profile_keys = {
            "archetype",
            "tone",
            "diction",
            "rhythm",
            "signature_moves",
            "boundaries",
            "examples",
            "modality_overrides",
            "notes",
        }
        if not any(key in settings_or_profile for key in profile_keys):
            return ""

    profile = normalize_voice_profile(raw_profile)
    if not profile:
        return ""

    lines = ["## Agent Voice Contract"]
    lines.append("Apply this style to wording, pacing, and framing. Do not let style override accuracy, safety, privacy, tool instructions, or the user's requested format.")

    archetype = profile.get("archetype")
    if archetype:
        lines.append(f"- Archetype: {archetype}")

    for label, key in (("Tone", "tone"), ("Rhythm", "rhythm")):
        values = profile.get(key)
        if isinstance(values, dict) and values:
            formatted = ", ".join(f"{k}: {v}" for k, v in values.items())
            lines.append(f"- {label}: {formatted}")

    diction = profile.get("diction")
    if isinstance(diction, dict) and diction:
        lines.append("- Diction:")
        for key, value in diction.items():
            lines.append(f"  - {key}: {_format_prompt_value(value)}")

    moves = profile.get("signature_moves") or []
    if moves:
        lines.append("- Signature moves:")
        for move in moves[:5]:
            pattern = move.get("pattern")
            if not pattern:
                continue
            detail = pattern
            if move.get("frequency"):
                detail += f" ({move['frequency']})"
            if move.get("guidance"):
                detail += f": {move['guidance']}"
            lines.append(f"  - {detail}")

    boundaries = profile.get("boundaries") or []
    if boundaries:
        lines.append("- Boundaries:")
        for boundary in boundaries[:6]:
            lines.append(f"  - {boundary}")

    overrides = profile.get("modality_overrides") or {}
    clean_modality = (modality or "").strip().lower()
    if clean_modality and isinstance(overrides, dict) and clean_modality in overrides:
        lines.append(f"- {clean_modality.title()} delivery override:")
        for key, value in overrides[clean_modality].items():
            lines.append(f"  - {key}: {_format_prompt_value(value)}")

    examples = profile.get("examples") or []
    if examples:
        lines.append("- Voice examples:")
        for example in examples[:3]:
            marker = "avoid" if example.get("anti_example") else "use"
            lines.append(f"  - {marker}: user: {example.get('user')} | assistant: {example.get('assistant')}")

    if profile.get("notes"):
        lines.append(f"- Notes: {profile['notes']}")

    return "\n".join(lines)


def collect_voice_profile_prompt_text(raw: Any) -> List[str]:
    """Collect prompt-bearing strings from a nested voice profile payload."""
    texts: List[str] = []

    def walk(value: Any) -> None:
        if isinstance(value, str):
            cleaned = value.strip()
            if cleaned:
                texts.append(cleaned)
        elif isinstance(value, list):
            for item in value:
                walk(item)
        elif isinstance(value, dict):
            for item in value.values():
                walk(item)

    walk(raw)
    return texts


def _clean_text_list(value: List[Any]) -> List[str]:
    if not isinstance(value, list):
        raise ValueError("must be a list")
    result: List[str] = []
    for item in value[:_MAX_LIST_ITEMS]:
        if item is None:
            continue
        text = str(item).strip()
        if text:
            result.append(text[:240])
    return result


def _clean_scalar_or_list(value: Any) -> Any:
    if isinstance(value, list):
        return _clean_text_list(value)
    if isinstance(value, dict):
        return {
            str(key).strip(): _clean_scalar_or_list(val)
            for key, val in value.items()
            if str(key).strip() and val is not None
        }
    return str(value).strip()[:240]


def _drop_empty_values(value: Any) -> Any:
    if isinstance(value, dict):
        result = {
            key: _drop_empty_values(item)
            for key, item in value.items()
        }
        return {key: item for key, item in result.items() if item not in (None, "", [], {})}
    if isinstance(value, list):
        result = [_drop_empty_values(item) for item in value]
        return [item for item in result if item not in (None, "", [], {})]
    return value


def _format_prompt_value(value: Any) -> str:
    if isinstance(value, list):
        return ", ".join(str(item) for item in value)
    if isinstance(value, dict):
        return ", ".join(f"{key}: {val}" for key, val in value.items())
    return str(value)
