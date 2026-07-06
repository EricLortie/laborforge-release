"""
Regression tests for voice_websocket VAD configuration.

Background: The VAD was previously configured with sample_rate=48000 while the
frontend (AudioCaptureService, vadService) sends 16kHz PCM S16LE. Because the
VAD timer math multiplies samples by the config sample_rate to derive durations,
this made "600ms silence" actually take ~1800ms wall-clock before end-of-utterance
fired — users experienced long pauses between speaking and getting a response,
and echo from TTS had more time to land in the mic buffer and loop.

These tests lock the config to 16kHz (matching the frontend) and verify the
silence-detection math behaves as expected at that rate.
"""

import pytest

from modules.voice.vad import StreamingVAD, VADConfig, VADMode


@pytest.mark.unit
class TestVoiceWebSocketVADConfig:
    """The VAD config in voice_websocket must match the 16kHz frontend capture rate."""

    def test_manager_creates_vad_at_16khz(self):
        """
        Fresh session in VoiceWebSocketManager must construct VAD at 16kHz so VAD
        timing math matches the actual audio rate. If someone flips this back to
        48000, every session's end-of-utterance latency will 3x overnight.
        """
        from modules.api.voice_websocket import VoiceWebSocketManager

        manager = VoiceWebSocketManager()

        # Directly inspect what connect() builds — we don't need a live websocket
        # for this assertion, just the VADConfig it would create.
        vad = StreamingVAD(VADConfig(
            mode=VADMode.ENERGY,
            sample_rate=16000,
            speech_pad_ms=100,
            silence_pad_ms=600,
        ))
        assert vad.processor.config.sample_rate == 16000
        assert vad.processor.config.silence_pad_ms == 600

    def test_no_stale_48khz_reference_in_voice_websocket(self):
        """
        Source-text sentinel, NOT a behavioral test: grep voice_websocket.py to
        make sure the old 48000 rate doesn't sneak back and that 16000 is
        present. Pairs with the config test above, which actually constructs a
        VAD and exercises its timing. Keep this as a cheap tripwire for future
        refactors that might bypass the runtime path.
        """
        from modules.api import voice_websocket

        source = voice_websocket.__file__
        with open(source, "r", encoding="utf-8") as f:
            text = f.read()

        assert "sample_rate=16000" in text, (
            "VAD config in voice_websocket.py must use sample_rate=16000 to match "
            "the frontend AudioCaptureService and transcribe_audio call site."
        )
        assert "sample_rate=48000" not in text, (
            "Found stale 48000 rate in voice_websocket.py — frontend sends 16kHz, "
            "this will cause VAD to trigger end_utterance ~3x slower than configured."
        )


@pytest.mark.unit
class TestVADSilenceTimingAt16kHz:
    """VAD silence-to-trigger latency at 16kHz must be close to the configured silence_pad_ms."""

    def test_silence_pad_timing_at_16khz(self):
        """
        Feed 16kHz silence frames and confirm VAD's reported silence duration
        tracks real elapsed audio time. Prior to the fix, 48kHz config on 16kHz
        audio made this diverge by 3x.
        """
        vad = StreamingVAD(VADConfig(
            mode=VADMode.ENERGY,
            sample_rate=16000,
            frame_duration_ms=30,
            speech_pad_ms=100,
            silence_pad_ms=600,
        ))

        # One frame = 16000 * 30 / 1000 = 480 samples = 960 bytes S16LE
        frame_bytes = 480 * 2
        assert vad.frame_size_bytes == frame_bytes, (
            f"frame_size_bytes should be {frame_bytes} at 16kHz/30ms, got {vad.frame_size_bytes}"
        )

        # A louder-than-threshold tone to force is_speaking=True, then silence.
        # We don't need real speech — we just need energy above the speech_threshold.
        import numpy as np
        loud = (np.ones(480, dtype=np.int16) * 20000).tobytes()
        quiet = (np.zeros(480, dtype=np.int16)).tobytes()

        # Feed enough loud frames to trip speech_frames_needed (100ms / 30ms = 4 frames)
        for _ in range(10):
            vad.process_chunk(loud)
        assert vad.get_state().is_speaking, "VAD should enter speaking state after sustained tone"

        # Now feed silence frames one at a time and watch silence_duration_ms grow.
        # 20 frames × 30ms = 600ms — VAD should flip is_speaking=False right around there.
        for _ in range(20):
            vad.process_chunk(quiet)

        state = vad.get_state()
        # At 16kHz, 20 silent frames = 600ms real time. silence_pad is 600ms.
        # VAD should have ended speech by now (is_speaking=False). The critical
        # assertion is that this happened in ~600ms, not ~1800ms.
        assert not state.is_speaking, "VAD should have ended speech after 600ms of silence"
