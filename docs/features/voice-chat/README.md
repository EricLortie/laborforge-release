# Voice Chat System Documentation

**Status**: Production - Active Development  
**Last Updated**: October 3, 2025  
**Maintainer**: Development Team

---

## Overview

This directory contains all documentation related to the LaborForge voice chat system, which enables real-time voice conversations with AI agents using various TTS/STT providers.

---

## Documentation Structure

### Core Documentation

- **[comprehensive-analysis.md](./comprehensive-analysis.md)** - Complete technical analysis of the voice chat system architecture, implementation, and integration points (14,500+ lines)
- **[integration-overview.md](./integration-overview.md)** - High-level overview of voice chat integration with the platform
- **[production-refinements.md](./production-refinements.md)** - Production-ready improvements and optimization strategies

### Provider Integration

- **[elevenlabs-integration/](./elevenlabs-integration/)** - ElevenLabs TTS/STT integration documentation
  - API reference and configuration guides
  - Real-time voice chat implementation
  - WebSocket protocol details
  - Testing and troubleshooting strategies

### Planned Features

- **[integration-plans/](./integration-plans/)** - Future voice chat integration plans and roadmaps
- **[wakeword-integration/](./wakeword-integration/)** - Voice activation/wakeword detection system plans

---

## Current Implementation Status

### ✅ Completed
- Frontend voice chat UI with WebSocket communication
- ElevenLabs TTS integration (MP3 output)
- Audio playback pipeline (HTMLAudio + WebAudio)
- Agent voice settings configuration
- Voice provider cascade (agent → ecosystem → provider defaults)

### 🚧 In Progress
- STT API integration improvements
- Audio format pipeline optimization
- Real-time streaming enhancements

### 📋 Planned
- Voice wakeword/activation system
- Multi-provider voice support (Deepgram, Whisper, etc.)
- Voice cloning capabilities
- Advanced audio processing

---

## Key Architecture Components

### Voice Service (`modules/services/voice_service.py`)
- TTS/STT provider abstraction
- Voice settings resolution (cascading config)
- Audio format handling

### Voice Sidecar (`modules/voice_sidecar/app.py`)
- Isolated TTS/STT processing
- Heavy dependency isolation
- HTTP API for voice operations

### Frontend Voice Service (`frontend/src/services/voiceService.ts`)
- WebSocket communication
- Audio playback management
- Recording and streaming

---

## Quick Links

- **Architecture**: See [comprehensive-analysis.md](./comprehensive-analysis.md) for complete system architecture
- **ElevenLabs Setup**: See [elevenlabs-integration/README.md](./elevenlabs-integration/README.md)
- **Troubleshooting**: See [elevenlabs-integration/TESTING_STRATEGY.md](./elevenlabs-integration/TESTING_STRATEGY.md)

---

## Related Documentation

- **Agent Configuration**: `docs/tutorials/` - How to configure agent voice settings
- **Provider Configuration**: `docs/architecture/` - Provider system architecture
- **API Endpoints**: `docs/architecture/API_DOCUMENTATION.md` - Voice chat API endpoints

---

**Note**: This consolidates all voice chat documentation previously scattered across 10+ locations throughout the repository.



