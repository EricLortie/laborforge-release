"""
LiveKit Voice Infrastructure Integration for LaborForge.

This package provides WebRTC-based real-time voice capabilities with:
- Room-based multi-tenant isolation
- Pluggable STT/TTS providers (Deepgram, ElevenLabs, OpenAI)
- Integration with LaborForge agent system
- Voice Activity Detection (VAD)

Architecture:
    Frontend (LiveKit React SDK)
        ↓ WebRTC
    LiveKit Server (Docker)
        ↓ Room Events
    LiveKit Agents Worker (this package)
        ↓ STT → LLM → TTS
    Agent Response (audio stream)

Usage:
    # Token service for frontend authentication
    from modules.livekit import LiveKitTokenService

    token_service = LiveKitTokenService()
    token = token_service.create_participant_token(
        room_name="admin:concierge:session123",
        participant_identity="user_42",
        participant_name="John Doe"
    )

    # Room manager for session lifecycle
    from modules.livekit import LiveKitRoomManager

    room_manager = LiveKitRoomManager(db)
    session = await room_manager.create_voice_session(
        ecosystem_id=1,
        agent_id=5,
        user_id=42
    )

Documentation:
    - LiveKit Agents: https://docs.livekit.io/agents/
    - LiveKit React: https://docs.livekit.io/reference/components/react/
    - Voice AI quickstart: https://docs.livekit.io/agents/start/voice-ai/
"""

from modules.livekit.token_service import LiveKitTokenService
from modules.livekit.room_manager import LiveKitRoomManager

__all__ = [
    "LiveKitTokenService",
    "LiveKitRoomManager",
]
