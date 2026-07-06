"""
Voice Activity Detection (VAD) Module

Detects speech boundaries in audio streams for better end-of-utterance
detection in real-time voice chat.

Supports:
1. Energy-based detection (simple, fast)
2. WebRTC VAD (moderate accuracy, C library)
3. Silero VAD (highest accuracy, requires ONNX)

Integrates with LaborForge's voice pipeline.
"""

import logging
import numpy as np
from dataclasses import dataclass
from typing import Optional, Callable, List
from enum import Enum

logger = logging.getLogger(__name__)


class VADMode(Enum):
    """VAD detection modes"""
    ENERGY = "energy"  # Simple RMS energy-based
    WEBRTC = "webrtc"  # Google WebRTC VAD
    SILERO = "silero"  # Silero VAD (ML-based)


@dataclass
class VADConfig:
    """VAD configuration"""
    mode: VADMode = VADMode.ENERGY
    sample_rate: int = 16000
    frame_duration_ms: int = 30  # Frame size in milliseconds

    # Energy-based thresholds
    speech_threshold: float = 0.02  # RMS threshold for speech
    silence_threshold: float = 0.01  # RMS threshold for silence

    # Padding (for hysteresis)
    speech_pad_ms: int = 100  # ms of speech before triggering
    silence_pad_ms: int = 500  # ms of silence before end-of-speech

    # Adaptive noise floor
    adapt_noise_floor: bool = True
    noise_floor_update_rate: float = 0.01


@dataclass
class VADState:
    """Current VAD state"""
    is_speaking: bool = False
    speech_probability: float = 0.0
    last_activity_ms: int = 0
    silence_duration_ms: int = 0
    speech_duration_ms: int = 0


class VADProcessor:
    """
    Voice Activity Detection processor.

    Processes audio frames and detects speech boundaries.
    """

    def __init__(self, config: Optional[VADConfig] = None):
        self.config = config or VADConfig()
        self.state = VADState()

        # Frame size in samples
        self.frame_size = int(self.config.sample_rate * self.config.frame_duration_ms / 1000)

        # Frame counters for hysteresis
        self.speech_frames = 0
        self.silence_frames = 0
        self.speech_frames_needed = int(self.config.speech_pad_ms / self.config.frame_duration_ms)
        self.silence_frames_needed = int(self.config.silence_pad_ms / self.config.frame_duration_ms)

        # Adaptive noise floor
        self.noise_floor = 0.005

        # Callbacks
        self._on_speech_start: Optional[Callable[[], None]] = None
        self._on_speech_end: Optional[Callable[[int], None]] = None

        # WebRTC VAD (optional)
        self._webrtc_vad = None
        if self.config.mode == VADMode.WEBRTC:
            self._init_webrtc_vad()

        # Silero VAD (optional)
        self._silero_model = None
        if self.config.mode == VADMode.SILERO:
            self._init_silero_vad()

    def _init_webrtc_vad(self):
        """Initialize WebRTC VAD if available"""
        try:
            import webrtcvad
            self._webrtc_vad = webrtcvad.Vad(3)  # Aggressiveness 3 (most aggressive)
            logger.info("WebRTC VAD initialized")
        except ImportError:
            logger.warning("webrtcvad not installed, falling back to energy-based VAD")
            self.config.mode = VADMode.ENERGY

    def _init_silero_vad(self):
        """Initialize Silero VAD if available"""
        try:
            import torch
            model, utils = torch.hub.load(
                repo_or_dir='snakers4/silero-vad',
                model='silero_vad',
                force_reload=False
            )
            self._silero_model = model
            self._silero_utils = utils
            logger.info("Silero VAD initialized")
        except Exception as e:
            logger.warning(f"Silero VAD not available: {e}, falling back to energy-based VAD")
            self.config.mode = VADMode.ENERGY

    def process_frame(self, audio_data: bytes) -> VADState:
        """
        Process an audio frame and detect speech activity.

        Args:
            audio_data: Raw PCM S16LE audio bytes

        Returns:
            Current VAD state
        """
        # Convert bytes to numpy array
        samples = np.frombuffer(audio_data, dtype=np.int16).astype(np.float32) / 32768.0

        if len(samples) == 0:
            return self.state

        # Calculate speech probability based on mode
        if self.config.mode == VADMode.WEBRTC and self._webrtc_vad:
            speech_prob = self._webrtc_detect(audio_data)
        elif self.config.mode == VADMode.SILERO and self._silero_model:
            speech_prob = self._silero_detect(samples)
        else:
            speech_prob = self._energy_detect(samples)

        self.state.speech_probability = speech_prob
        is_speech_frame = speech_prob > 0.5

        # Apply hysteresis
        if is_speech_frame:
            self.speech_frames += 1
            self.silence_frames = 0

            if not self.state.is_speaking and self.speech_frames >= self.speech_frames_needed:
                self.state.is_speaking = True
                self.state.speech_duration_ms = 0
                self.state.silence_duration_ms = 0

                if self._on_speech_start:
                    self._on_speech_start()

                logger.debug("[VAD] Speech started")
        else:
            self.silence_frames += 1

            if self.state.is_speaking:
                self.state.silence_duration_ms += self.config.frame_duration_ms

                if self.silence_frames >= self.silence_frames_needed:
                    speech_duration = self.state.speech_duration_ms
                    self.state.is_speaking = False
                    self.speech_frames = 0

                    if self._on_speech_end:
                        self._on_speech_end(speech_duration)

                    logger.debug(f"[VAD] Speech ended, duration={speech_duration}ms")

        # Update timers
        if self.state.is_speaking:
            self.state.speech_duration_ms += self.config.frame_duration_ms
            self.state.last_activity_ms = 0
        else:
            self.state.last_activity_ms += self.config.frame_duration_ms

        return self.state

    def _energy_detect(self, samples: np.ndarray) -> float:
        """Energy-based speech detection"""
        rms = np.sqrt(np.mean(samples ** 2))

        # Update adaptive noise floor during silence
        if not self.state.is_speaking and self.config.adapt_noise_floor:
            if rms < self.config.silence_threshold:
                self.noise_floor = (
                    self.noise_floor * (1 - self.config.noise_floor_update_rate) +
                    rms * self.config.noise_floor_update_rate
                )

        # Calculate speech probability
        adaptive_threshold = max(self.noise_floor * 2, self.config.speech_threshold)

        if rms > adaptive_threshold:
            return min(rms / adaptive_threshold, 1.0)
        return 0.0

    def _webrtc_detect(self, audio_data: bytes) -> float:
        """WebRTC VAD-based speech detection"""
        try:
            # WebRTC VAD requires specific frame sizes (10, 20, or 30 ms)
            # and sample rates (8000, 16000, 32000, or 48000)
            is_speech = self._webrtc_vad.is_speech(audio_data, self.config.sample_rate)
            return 1.0 if is_speech else 0.0
        except Exception as e:
            logger.warning(f"WebRTC VAD error: {e}")
            return self._energy_detect(
                np.frombuffer(audio_data, dtype=np.int16).astype(np.float32) / 32768.0
            )

    def _silero_detect(self, samples: np.ndarray) -> float:
        """Silero VAD-based speech detection"""
        try:
            import torch
            # Silero expects torch tensor
            audio_tensor = torch.from_numpy(samples).float()
            speech_prob = self._silero_model(audio_tensor, self.config.sample_rate).item()
            return speech_prob
        except Exception as e:
            logger.warning(f"Silero VAD error: {e}")
            return self._energy_detect(samples)

    def set_on_speech_start(self, callback: Optional[Callable[[], None]]):
        """Set callback for speech start"""
        self._on_speech_start = callback

    def set_on_speech_end(self, callback: Optional[Callable[[int], None]]):
        """Set callback for speech end (receives duration in ms)"""
        self._on_speech_end = callback

    def reset(self):
        """Reset VAD state"""
        self.state = VADState()
        self.speech_frames = 0
        self.silence_frames = 0

    def is_silent_for(self, duration_ms: int) -> bool:
        """Check if silent for given duration"""
        return not self.state.is_speaking and self.state.last_activity_ms > duration_ms


class StreamingVAD:
    """
    Streaming VAD that accumulates audio and processes in frames.

    Useful for WebSocket streams where audio arrives in variable-sized chunks.
    """

    def __init__(self, config: Optional[VADConfig] = None):
        self.processor = VADProcessor(config)
        self.buffer = bytearray()
        self.frame_size_bytes = self.processor.frame_size * 2  # 16-bit samples

    def process_chunk(self, audio_chunk: bytes) -> List[VADState]:
        """
        Process an audio chunk of arbitrary size.

        Returns list of VAD states for each complete frame processed.
        """
        self.buffer.extend(audio_chunk)
        states = []

        while len(self.buffer) >= self.frame_size_bytes:
            frame = bytes(self.buffer[:self.frame_size_bytes])
            self.buffer = self.buffer[self.frame_size_bytes:]
            state = self.processor.process_frame(frame)
            states.append(state)

        return states

    def get_state(self) -> VADState:
        """Get current VAD state"""
        return self.processor.state

    def set_on_speech_start(self, callback: Optional[Callable[[], None]]):
        """Set callback for speech start"""
        self.processor.set_on_speech_start(callback)

    def set_on_speech_end(self, callback: Optional[Callable[[int], None]]):
        """Set callback for speech end"""
        self.processor.set_on_speech_end(callback)

    def reset(self):
        """Reset VAD and clear buffer"""
        self.processor.reset()
        self.buffer = bytearray()

    def is_silent_for(self, duration_ms: int) -> bool:
        """Check if silent for given duration"""
        return self.processor.is_silent_for(duration_ms)
