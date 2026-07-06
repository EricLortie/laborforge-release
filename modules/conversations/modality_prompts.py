"""
Modality-aware prompt augmentation system.

Provides dynamic prompt modifications based on conversation modality (text, voice, video)
without overwriting base agent instructions.
"""

import logging
from enum import Enum
from typing import Optional, Dict, Any

logger = logging.getLogger(__name__)


class ModalityType(str, Enum):
    """Supported conversation modalities"""
    TEXT = "text"
    VOICE = "voice"
    VIDEO = "video"
    SMS = "sms"
    MESSAGING = "messaging"  # chat apps (Telegram/WhatsApp/RCS/Slack/Discord): brief + conversational, no hard SMS char cap
    SIDEBAR = "sidebar"


# ============================================================================
# MODALITY-SPECIFIC CONTEXT AUGMENTATIONS
# ============================================================================

MODALITY_CONTEXTS = {
    ModalityType.TEXT: "",  # No special context needed for text mode

    ModalityType.VOICE: "[VOICE] Speak naturally in complete sentences. No lists or formatting. Say 'percent' not '%'.",

    ModalityType.VIDEO: "[VIDEO] Respond conversationally as in a face-to-face conversation.",

    ModalityType.SMS: "[SMS] You are texting. Keep responses SHORT.",

    ModalityType.MESSAGING: "[MESSAGING] You're in a chat app. Reply briefly and conversationally — like a text, not a web page.",

    ModalityType.SIDEBAR: "[SIDEBAR] Quick help panel. Keep responses SHORT.",
}


# ============================================================================
# MODALITY-SPECIFIC OUTPUT GUIDANCE
# ============================================================================

# SMS and SIDEBAR get length enforcement because agents consistently fail at brevity
# NOTE: These set LENGTH constraints only - tone/style comes from agent persona
_SMS_RULES = """
**SMS LENGTH CONSTRAINT:**
- 1-2 sentences max, target <=160 characters
- Plain text only (no markdown, no code blocks)
- If topic is complex: brief answer + suggest web app for details
""".strip()

_SIDEBAR_RULES = """
**SIDEBAR LENGTH CONSTRAINT:**
- 1-2 sentences max, target <=160 characters
- Plain text only (no markdown, no code blocks)
- If topic is complex: brief answer + suggest full chat for details
""".strip()

# Chat apps allow long messages, so no hard char cap like SMS — but a verbose,
# markdown-heavy "web app" reply reads wrong in a messaging thread.
_MESSAGING_RULES = """
**CHAT MESSAGING STYLE:**
- Reply like a chat message: brief and conversational, usually 1-4 sentences.
- Plain text; avoid headings, tables, and long code blocks (a short snippet is fine).
- For anything lengthy, give the gist and offer to go deeper.
""".strip()

MODALITY_OUTPUT_GUIDANCE = {
    ModalityType.TEXT: "",  # LLMs know how to format text responses
    ModalityType.VOICE: "Speak naturally. Convert symbols to words. No lists.",
    ModalityType.VIDEO: "Conversational tone. Spell out measurements when speaking.",
    ModalityType.SMS: _SMS_RULES,
    ModalityType.MESSAGING: _MESSAGING_RULES,
    ModalityType.SIDEBAR: _SIDEBAR_RULES,
}


# ============================================================================
# MODALITY PROMPT BUILDER
# ============================================================================

class ModalityPromptAugmentor:
    """
    Augments agent prompts with modality-specific context.
    
    Does NOT overwrite base instructions - only adds modality awareness.
    """
    
    @staticmethod
    def augment_system_prompt(
        base_prompt: str,
        modality: ModalityType,
        include_output_guidance: bool = True
    ) -> str:
        """
        Augment system prompt with modality-specific context.
        
        This prepends modality context to the base prompt WITHOUT overwriting it.
        
        Args:
            base_prompt: Original system prompt (agent instructions + ecosystem/system prompts)
            modality: Conversation modality (text, voice, video)
            include_output_guidance: Whether to include detailed output formatting guidance
        
        Returns:
            Augmented prompt with modality context prepended
        
        Example:
            >>> base = "You are a helpful assistant. Use tools when needed."
            >>> augmented = ModalityPromptAugmentor.augment_system_prompt(base, ModalityType.VOICE)
            >>> # Result:
            >>> # [VOICE MODE] You are in a real-time voice conversation...
            >>> # 
            >>> # **Output Formatting**:
            >>> # - Keep responses concise and conversational
            >>> # ...
            >>> # 
            >>> # ---
            >>> # 
            >>> # You are a helpful assistant. Use tools when needed.
        """
        # Get modality context
        modality_context = MODALITY_CONTEXTS.get(modality, MODALITY_CONTEXTS[ModalityType.TEXT])
        
        # Build augmented prompt
        parts = [modality_context]
        
        # Add output guidance if requested
        if include_output_guidance:
            output_guidance = MODALITY_OUTPUT_GUIDANCE.get(modality, "")
            if output_guidance:
                parts.append("")  # Blank line
                parts.append(output_guidance)
        
        # Add separator before base prompt
        parts.append("")
        parts.append("---")
        parts.append("")
        
        # Add original base prompt (UNCHANGED)
        parts.append(base_prompt)
        
        augmented = "\n".join(parts)
        
        logger.debug(
            f"Augmented prompt for {modality} mode: "
            f"added {len(modality_context)} chars context, "
            f"base prompt: {len(base_prompt)} chars"
        )
        
        return augmented
    
    @staticmethod
    def augment_user_message(
        user_input: str,
        modality: ModalityType,
        include_modality_hint: bool = False
    ) -> str:
        """
        Augment user message with modality context (optional).
        
        This is less intrusive than augmenting the system prompt and is only
        used when the agent needs explicit reminders about modality.
        
        Args:
            user_input: Original user message
            modality: Conversation modality
            include_modality_hint: Whether to prepend a modality hint
        
        Returns:
            Augmented user message (or original if no hint needed)
        
        Example:
            >>> msg = "What's the weather?"
            >>> augmented = ModalityPromptAugmentor.augment_user_message(
            ...     msg, ModalityType.VOICE, include_modality_hint=True
            ... )
            >>> # Result: "[Voice Input] What's the weather?"
        """
        if not include_modality_hint:
            return user_input
        
        # Add modality hint (non-invasive)
        if modality == ModalityType.VOICE:
            return f"[Voice Input] {user_input}"
        elif modality == ModalityType.VIDEO:
            return f"[Video Input] {user_input}"
        elif modality == ModalityType.SMS:
            return f"[SMS Input] {user_input}"
        else:
            return user_input
    
    @staticmethod
    def get_modality_from_content_type(content_type: Optional[str]) -> ModalityType:
        """
        Determine modality from message content_type.
        
        Args:
            content_type: Message content type (e.g., "text", "voice", "video", "audio")
        
        Returns:
            Corresponding ModalityType
        
        Example:
            >>> ModalityPromptAugmentor.get_modality_from_content_type("voice")
            ModalityType.VOICE
            >>> ModalityPromptAugmentor.get_modality_from_content_type("audio")
            ModalityType.VOICE
            >>> ModalityPromptAugmentor.get_modality_from_content_type(None)
            ModalityType.TEXT
        """
        if not content_type:
            return ModalityType.TEXT
        
        content_type_lower = content_type.lower()
        
        if content_type_lower in ["voice", "audio", "speech"]:
            return ModalityType.VOICE
        elif content_type_lower in ["video", "webcam", "avatar"]:
            return ModalityType.VIDEO
        elif content_type_lower in ["sms", "text_message", "text-message"]:
            return ModalityType.SMS
        elif content_type_lower in [
            "messaging", "telegram", "whatsapp", "rcs", "signal", "imessage",
            "slack", "discord",
        ]:
            return ModalityType.MESSAGING
        else:
            return ModalityType.TEXT


# ============================================================================
# USAGE EXAMPLES
# ============================================================================

"""
# Example 1: Voice chat (system prompt augmentation)
base_prompt = "You are Admin Agent. You handle escalations and generate reports."
modality = ModalityType.VOICE

augmented_prompt = ModalityPromptAugmentor.augment_system_prompt(
    base_prompt=base_prompt,
    modality=modality,
    include_output_guidance=True
)

# Result:
# [VOICE MODE] You are in a real-time voice conversation...
# 
# **Output Formatting**:
# - Keep responses concise and conversational
# - Speak naturally, as you would in a phone call
# ...
# 
# ---
# 
# You are Admin Agent. You handle escalations and generate reports.


# Example 2: Video chat (minimal augmentation)
base_prompt = "You are a friendly tutor. Help students learn programming."
modality = ModalityType.VIDEO

augmented_prompt = ModalityPromptAugmentor.augment_system_prompt(
    base_prompt=base_prompt,
    modality=modality,
    include_output_guidance=False  # Minimal guidance
)

# Result:
# [VIDEO MODE] You are in a video conversation...
# 
# ---
# 
# You are a friendly tutor. Help students learn programming.


# Example 3: Detecting modality from content_type
content_type = "voice"
modality = ModalityPromptAugmentor.get_modality_from_content_type(content_type)
# Returns: ModalityType.VOICE


# Example 4: User message augmentation (optional)
user_input = "What's the weather in Halifax?"
modality = ModalityType.VOICE

augmented_message = ModalityPromptAugmentor.augment_user_message(
    user_input=user_input,
    modality=modality,
    include_modality_hint=True  # Add hint
)

# Result: "[Voice Input] What's the weather in Halifax?"
"""

