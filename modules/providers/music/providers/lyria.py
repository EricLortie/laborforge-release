"""
Google Lyria RealTime Provider - SDK-based streaming music generation.

Uses the google-genai SDK with Lyria RealTime model for bidirectional,
low-latency music generation with real-time parameter updates.
"""

import asyncio
import logging
import uuid
from typing import Dict, Any, Optional, AsyncIterator

logger = logging.getLogger(__name__)

try:
    from google import genai
    from google.genai import types
    GENAI_AVAILABLE = True
except ImportError:
    GENAI_AVAILABLE = False
    logger.warning("google-genai package not installed - Lyria provider will use mock mode")

from ..base import BaseMusicProvider, MusicParams, MusicStream, MusicMood
from ..factory import register_provider


@register_provider
class GoogleLyriaProvider(BaseMusicProvider):
    """
    Google Lyria RealTime music generation provider.

    Connects to Gemini API via the google-genai SDK for real-time music generation.
    Audio chunks are queued and can be relayed to multiple listeners.

    Uses the 'gemini' credential provider to get the API key from
    the ecosystem's gemini_api_key setting (seeded from api_keys.yaml).
    """

    PROVIDER_ID = "lyria"
    DISPLAY_NAME = "Google Lyria (Gemini)"
    SUPPORTS_STREAMING = True
    SUPPORTS_TRACKS = True
    # Use gemini credentials - Lyria is accessed via the Gemini API
    CREDENTIAL_PROVIDER = "gemini"

    # Map our moods to weighted prompt text descriptions
    MOOD_PROMPTS = {
        MusicMood.AMBIENT_CALM: [
            ("ambient calm", 1.5),
            ("peaceful meditation", 1.0),
            ("soft pads", 0.7),
        ],
        MusicMood.AMBIENT_DARK: [
            ("dark ambient", 1.5),
            ("mysterious", 1.0),
            ("deep bass drones", 0.8),
        ],
        MusicMood.AMBIENT_HOPEFUL: [
            ("uplifting ambient", 1.5),
            ("hopeful atmosphere", 1.0),
            ("gentle strings", 0.7),
        ],
        MusicMood.ENERGETIC: [
            ("energetic electronic", 1.5),
            ("driving beat", 1.2),
            ("synth leads", 0.8),
        ],
        MusicMood.TENSE: [
            ("tense suspense", 1.5),
            ("cinematic tension", 1.0),
            ("dark strings", 0.8),
        ],
        MusicMood.TRIUMPHANT: [
            ("triumphant orchestral", 1.5),
            ("epic victory", 1.2),
            ("brass fanfare", 0.8),
        ],
        MusicMood.MINIMAL: [
            ("minimal techno", 1.5),
            ("subtle electronic", 1.0),
            ("sparse beats", 0.7),
        ],
        MusicMood.GLITCH: [
            ("glitch electronic", 1.5),
            ("experimental", 1.0),
            ("digital artifacts", 0.8),
        ],
    }

    def _initialize(self) -> None:
        self.api_key = self._get_api_key()
        self._client: Optional[Any] = None
        self._sessions: Dict[str, Any] = {}  # stream_id -> session
        self._audio_queues: Dict[str, asyncio.Queue] = {}
        self._receive_tasks: Dict[str, asyncio.Task] = {}

    def _get_client(self) -> Any:
        """Get or create the google-genai client."""
        if self._client is None and GENAI_AVAILABLE and self.api_key:
            self._client = genai.Client(
                api_key=self.api_key,
                http_options={'api_version': 'v1alpha'}
            )
        return self._client

    async def health_check(self) -> Dict[str, Any]:
        if not self.api_key:
            return {
                "status": "unhealthy",
                "error": "API key not configured (gemini_api_key in api_keys.yaml)",
                "provider": self.PROVIDER_ID,
            }

        if not GENAI_AVAILABLE:
            return {
                "status": "degraded",
                "error": "google-genai package not installed - mock mode only",
                "provider": self.PROVIDER_ID,
            }

        return {
            "status": "healthy",
            "provider": self.PROVIDER_ID,
            "active_streams": len(self._active_streams),
        }

    def _params_to_config(self, params: MusicParams) -> Any:
        """Convert our MusicParams to LiveMusicGenerationConfig."""
        if not GENAI_AVAILABLE:
            return None

        # Map energy (0-1) to temperature (0.5-2.0) - higher energy = more variation
        temperature = 0.5 + (params.energy * 1.5)

        # Map energy to density (0-1) - higher energy = denser music
        density = 0.3 + (params.energy * 0.5)

        # Map energy to brightness (0-1) - higher energy = brighter
        brightness = 0.4 + (params.energy * 0.4)

        return types.LiveMusicGenerationConfig(
            bpm=params.tempo_bpm,
            temperature=temperature,
            density=density,
            brightness=brightness,
            music_generation_mode=types.MusicGenerationMode.QUALITY,
        )

    def _mood_to_prompts(self, mood: MusicMood) -> list:
        """Convert our MusicMood to weighted prompt list."""
        if not GENAI_AVAILABLE:
            return []

        prompt_list = self.MOOD_PROMPTS.get(mood, self.MOOD_PROMPTS[MusicMood.AMBIENT_CALM])
        return [
            types.WeightedPrompt(text=text, weight=weight)
            for text, weight in prompt_list
        ]

    async def start_stream(
        self,
        params: MusicParams,
        stream_id: Optional[str] = None,
    ) -> MusicStream:
        """Start a Lyria music stream and begin receiving audio."""
        stream_id = stream_id or str(uuid.uuid4())

        stream = MusicStream(
            stream_id=stream_id,
            provider=self.PROVIDER_ID,
            params=params,
            status="connecting",
        )
        self._active_streams[stream_id] = stream
        self._audio_queues[stream_id] = asyncio.Queue(maxsize=100)

        # Use mock mode if no API key or SDK not available
        if not self.api_key or not GENAI_AVAILABLE:
            logger.info(f"Starting mock Lyria stream: {stream_id}")
            stream.status = "playing"
            self._receive_tasks[stream_id] = asyncio.create_task(
                self._generate_mock_audio(stream_id, params)
            )
            return stream

        client = self._get_client()
        if not client:
            stream.status = "error"
            raise RuntimeError("Failed to initialize google-genai client")

        # Start the session manager task that handles the context manager
        self._receive_tasks[stream_id] = asyncio.create_task(
            self._run_lyria_session(stream_id, stream, params)
        )

        # Wait for connection to establish
        try:
            await asyncio.wait_for(
                self._wait_for_status(stream_id, "playing"),
                timeout=15.0
            )
        except asyncio.TimeoutError:
            stream.status = "error"
            raise RuntimeError("Lyria connection timeout")

        if stream.status == "error":
            raise RuntimeError("Failed to start Lyria stream")

        return stream

    async def _wait_for_status(self, stream_id: str, target_status: str) -> None:
        """Wait for a stream to reach the target status."""
        while stream_id in self._active_streams:
            stream = self._active_streams.get(stream_id)
            if stream and (stream.status == target_status or stream.status == "error"):
                return
            await asyncio.sleep(0.1)

    async def _run_lyria_session(
        self,
        stream_id: str,
        stream: MusicStream,
        params: MusicParams
    ) -> None:
        """Run the Lyria session within its context manager."""
        client = self._get_client()
        queue = self._audio_queues.get(stream_id)

        try:
            # Connect to Lyria RealTime using async context manager
            async with client.aio.live.music.connect(
                model='models/lyria-realtime-exp'
            ) as session:
                self._sessions[stream_id] = session

                # Set weighted prompts based on mood
                prompts = self._mood_to_prompts(params.mood)
                await session.set_weighted_prompts(prompts=prompts)

                # Set music generation config
                config = self._params_to_config(params)
                await session.set_music_generation_config(config=config)

                # Start music generation
                await session.play()

                stream.status = "playing"
                logger.info(f"Started Lyria stream: {stream_id}")

                # Receive audio in a loop
                await self._receive_audio(stream_id, session)

        except asyncio.CancelledError:
            logger.info(f"Lyria session cancelled for stream {stream_id}")
        except Exception as e:
            stream.status = "error"
            logger.error(f"Failed to start Lyria stream: {e}")
        finally:
            # Clean up session reference
            self._sessions.pop(stream_id, None)
            # Signal end of stream
            if queue:
                try:
                    queue.put_nowait(None)
                except asyncio.QueueFull:
                    pass

    async def _receive_audio(
        self,
        stream_id: str,
        session: Any
    ) -> None:
        """Background task that receives audio from Lyria and queues it."""
        queue = self._audio_queues.get(stream_id)
        if not queue:
            return

        try:
            async for message in session.receive():
                if hasattr(message, 'server_content') and message.server_content:
                    if hasattr(message.server_content, 'audio_chunks') and message.server_content.audio_chunks:
                        audio_data = message.server_content.audio_chunks[0].data
                        try:
                            queue.put_nowait(audio_data)
                        except asyncio.QueueFull:
                            # Drop oldest chunk if queue full
                            try:
                                queue.get_nowait()
                            except asyncio.QueueEmpty:
                                pass
                            queue.put_nowait(audio_data)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.warning(f"Lyria receive error for stream {stream_id}: {e}")
        finally:
            # Signal end of stream
            try:
                queue.put_nowait(None)
            except asyncio.QueueFull:
                pass

    def _create_wav_header(self, data_size: int, sample_rate: int = 48000, channels: int = 2, bits_per_sample: int = 16) -> bytes:
        """Create WAV header for raw PCM data."""
        import struct

        byte_rate = sample_rate * channels * bits_per_sample // 8
        block_align = channels * bits_per_sample // 8
        file_size = 36 + data_size  # RIFF chunk size (excludes 8-byte RIFF header)

        header = bytearray()
        # RIFF header
        header.extend(b'RIFF')
        header.extend(struct.pack('<I', file_size))
        header.extend(b'WAVE')
        # fmt chunk
        header.extend(b'fmt ')
        header.extend(struct.pack('<I', 16))  # fmt chunk size
        header.extend(struct.pack('<H', 1))   # PCM format
        header.extend(struct.pack('<H', channels))
        header.extend(struct.pack('<I', sample_rate))
        header.extend(struct.pack('<I', byte_rate))
        header.extend(struct.pack('<H', block_align))
        header.extend(struct.pack('<H', bits_per_sample))
        # data chunk header
        header.extend(b'data')
        header.extend(struct.pack('<I', data_size))

        return bytes(header)

    async def _generate_mock_audio(
        self,
        stream_id: str,
        params: MusicParams
    ) -> None:
        """Generate mock audio chunks for testing without API key."""
        queue = self._audio_queues.get(stream_id)
        if not queue:
            return

        # Generate at 48kHz, 16-bit, stereo (matching Lyria output)
        # Each chunk is ~100ms of audio
        sample_rate = 48000
        channels = 2
        samples_per_chunk = int(sample_rate * 0.1)  # 100ms worth of samples
        bytes_per_sample = 2  # 16-bit
        pcm_chunk_size = samples_per_chunk * channels * bytes_per_sample

        # Simple sine wave generator for testing
        import math
        frequency = 220 + (params.tempo_bpm - 60) * 2

        sample_index = 0
        try:
            while stream_id in self._active_streams:
                # Generate PCM data
                pcm_data = bytearray(pcm_chunk_size)
                for i in range(samples_per_chunk):
                    t = (sample_index + i) / sample_rate
                    # Generate ambient tone with harmonics
                    value = int(math.sin(2 * math.pi * frequency * t) * 2000 * params.energy)
                    value += int(math.sin(2 * math.pi * frequency * 2 * t) * 1000 * params.energy)
                    value += int(math.sin(2 * math.pi * frequency * 0.5 * t) * 800 * params.energy)

                    value = max(-32768, min(32767, value))

                    # Write stereo sample (left and right same)
                    byte_pos = i * 4
                    pcm_data[byte_pos] = value & 0xFF
                    pcm_data[byte_pos + 1] = (value >> 8) & 0xFF
                    pcm_data[byte_pos + 2] = value & 0xFF
                    pcm_data[byte_pos + 3] = (value >> 8) & 0xFF

                sample_index += samples_per_chunk

                # Wrap PCM data in WAV format so browser can decode it
                wav_header = self._create_wav_header(pcm_chunk_size, sample_rate, channels, 16)
                wav_chunk = wav_header + bytes(pcm_data)

                try:
                    queue.put_nowait(wav_chunk)
                except asyncio.QueueFull:
                    try:
                        queue.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                    queue.put_nowait(wav_chunk)

                await asyncio.sleep(0.1)

        except asyncio.CancelledError:
            pass
        finally:
            try:
                queue.put_nowait(None)
            except asyncio.QueueFull:
                pass

    async def get_audio_chunks(
        self,
        stream_id: str,
    ) -> AsyncIterator[bytes]:
        """Yield audio chunks for relay to listeners."""
        queue = self._audio_queues.get(stream_id)
        if not queue:
            return

        while True:
            try:
                chunk = await asyncio.wait_for(queue.get(), timeout=5.0)
                if chunk is None:
                    break
                yield chunk
            except asyncio.TimeoutError:
                if stream_id not in self._active_streams:
                    break
                continue

    async def update_stream(
        self,
        stream_id: str,
        params: MusicParams,
        transition_ms: int = 2000,
    ) -> MusicStream:
        """Update parameters with smooth transition."""
        if stream_id not in self._active_streams:
            raise ValueError(f"Stream {stream_id} not found")

        stream = self._active_streams[stream_id]
        stream.params = params

        session = self._sessions.get(stream_id)
        if session and GENAI_AVAILABLE:
            try:
                # Update weighted prompts
                prompts = self._mood_to_prompts(params.mood)
                await session.set_weighted_prompts(prompts=prompts)

                # Update config (must send full config, not partial)
                config = self._params_to_config(params)
                await session.set_music_generation_config(config=config)

                logger.info(f"Updated Lyria stream {stream_id} params")
            except Exception as e:
                logger.warning(f"Failed to update Lyria stream: {e}")

        return stream

    async def stop_stream(self, stream_id: str) -> None:
        """Stop stream and cleanup."""
        # Cancel receive task
        task = self._receive_tasks.pop(stream_id, None)
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

        # Close session
        session = self._sessions.pop(stream_id, None)
        if session:
            try:
                # The SDK session should be closed via context manager,
                # but we can try to stop playback
                if hasattr(session, 'stop'):
                    await session.stop()
            except Exception:
                pass

        # Clean up queue
        self._audio_queues.pop(stream_id, None)
        self._active_streams.pop(stream_id, None)

        logger.info(f"Stopped Lyria stream: {stream_id}")
