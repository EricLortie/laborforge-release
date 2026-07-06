"""
Telemetry to Music Translator - Converts system metrics to music parameters.

Maps system state (CPU, errors, throughput) to mood and energy parameters
for ambient music that reflects platform health.
"""

import logging
from typing import Dict, Any, Optional

from ..base import MusicParams, MusicMood

logger = logging.getLogger(__name__)


class TelemetryToMusicTranslator:
    """
    Translates system telemetry into music parameters.

    Example mappings:
    - Low CPU + low errors → ambient_calm, low energy
    - High throughput → energetic, higher tempo
    - High error rate → tense, darker mood
    - Successful completions → triumphant bursts
    """

    # Thresholds for categorization
    CPU_HIGH_THRESHOLD = 0.7
    CPU_MEDIUM_THRESHOLD = 0.4
    ERROR_RATE_HIGH = 0.1
    ERROR_RATE_MEDIUM = 0.05

    def __init__(self, smoothing_factor: float = 0.3):
        """
        Initialize translator.

        Args:
            smoothing_factor: How quickly to respond to changes (0-1).
                             Lower = more gradual transitions.
        """
        self.smoothing_factor = smoothing_factor
        self._current_params: Optional[MusicParams] = None

    def translate(self, telemetry: Dict[str, Any]) -> MusicParams:
        """
        Translate telemetry data to music parameters.

        Args:
            telemetry: Dict with keys like:
                - cpu_usage: 0.0-1.0
                - error_rate: 0.0-1.0
                - throughput: requests/sec
                - active_agents: count
                - queue_depth: pending tasks
                - success_rate: 0.0-1.0

        Returns:
            MusicParams for current system state
        """
        # Extract metrics with defaults
        cpu_usage = telemetry.get("cpu_usage", 0.3)
        error_rate = telemetry.get("error_rate", 0.0)
        throughput = telemetry.get("throughput", 10)
        active_agents = telemetry.get("active_agents", 1)
        queue_depth = telemetry.get("queue_depth", 0)
        success_rate = telemetry.get("success_rate", 1.0)

        # Determine mood based on system state
        mood = self._calculate_mood(cpu_usage, error_rate, success_rate)

        # Calculate energy (0-1) based on activity level
        energy = self._calculate_energy(cpu_usage, throughput, active_agents, queue_depth)

        # Calculate valence (0-1) based on success/error balance
        valence = self._calculate_valence(success_rate, error_rate)

        # Calculate tempo based on throughput
        tempo_bpm = self._calculate_tempo(throughput, cpu_usage)

        # Calculate intensity based on overall system pressure
        intensity = self._calculate_intensity(cpu_usage, queue_depth, error_rate)

        new_params = MusicParams(
            mood=mood,
            energy=energy,
            valence=valence,
            tempo_bpm=tempo_bpm,
            intensity=intensity,
            genre="ambient",
        )

        # Apply smoothing if we have previous params
        if self._current_params:
            new_params = self._smooth_transition(self._current_params, new_params)

        self._current_params = new_params
        return new_params

    def _calculate_mood(
        self,
        cpu_usage: float,
        error_rate: float,
        success_rate: float
    ) -> MusicMood:
        """Determine mood based on system health."""
        # High errors = tense
        if error_rate > self.ERROR_RATE_HIGH:
            return MusicMood.TENSE

        # High success with activity = triumphant
        if success_rate > 0.95 and cpu_usage > self.CPU_MEDIUM_THRESHOLD:
            return MusicMood.TRIUMPHANT

        # High CPU = energetic
        if cpu_usage > self.CPU_HIGH_THRESHOLD:
            return MusicMood.ENERGETIC

        # Medium activity = hopeful
        if cpu_usage > self.CPU_MEDIUM_THRESHOLD:
            return MusicMood.AMBIENT_HOPEFUL

        # Some errors = darker mood
        if error_rate > self.ERROR_RATE_MEDIUM:
            return MusicMood.AMBIENT_DARK

        # Low activity = calm
        return MusicMood.AMBIENT_CALM

    def _calculate_energy(
        self,
        cpu_usage: float,
        throughput: float,
        active_agents: int,
        queue_depth: int
    ) -> float:
        """Calculate energy level (0-1) based on activity."""
        # Base energy from CPU usage
        energy = cpu_usage * 0.4

        # Add energy from throughput (normalized to 0-0.3)
        throughput_factor = min(throughput / 100, 1.0) * 0.3
        energy += throughput_factor

        # Add energy from active agents (normalized to 0-0.2)
        agent_factor = min(active_agents / 10, 1.0) * 0.2
        energy += agent_factor

        # Add energy from queue pressure (normalized to 0-0.1)
        queue_factor = min(queue_depth / 50, 1.0) * 0.1
        energy += queue_factor

        return min(max(energy, 0.1), 1.0)

    def _calculate_valence(
        self,
        success_rate: float,
        error_rate: float
    ) -> float:
        """Calculate emotional valence (0=negative, 1=positive)."""
        # Base valence from success rate
        valence = success_rate * 0.8

        # Reduce for errors
        valence -= error_rate * 0.5

        # Ensure some baseline positivity
        return min(max(valence, 0.2), 1.0)

    def _calculate_tempo(
        self,
        throughput: float,
        cpu_usage: float
    ) -> int:
        """Calculate tempo (BPM) based on activity level."""
        # Base tempo range: 60-140 BPM
        base_tempo = 70

        # Add tempo from throughput (up to +40 BPM)
        throughput_tempo = min(throughput / 50, 1.0) * 40

        # Add tempo from CPU (up to +30 BPM)
        cpu_tempo = cpu_usage * 30

        tempo = base_tempo + throughput_tempo + cpu_tempo

        return int(min(max(tempo, 60), 140))

    def _calculate_intensity(
        self,
        cpu_usage: float,
        queue_depth: int,
        error_rate: float
    ) -> float:
        """Calculate overall intensity (0-1)."""
        # Combine factors
        intensity = (
            cpu_usage * 0.4 +
            min(queue_depth / 30, 1.0) * 0.3 +
            error_rate * 0.3  # Errors increase intensity
        )

        return min(max(intensity, 0.1), 1.0)

    def _smooth_transition(
        self,
        current: MusicParams,
        target: MusicParams
    ) -> MusicParams:
        """Apply exponential smoothing between parameter sets."""
        alpha = self.smoothing_factor

        return MusicParams(
            mood=target.mood,  # Mood changes immediately
            energy=current.energy * (1 - alpha) + target.energy * alpha,
            valence=current.valence * (1 - alpha) + target.valence * alpha,
            tempo_bpm=int(current.tempo_bpm * (1 - alpha) + target.tempo_bpm * alpha),
            intensity=current.intensity * (1 - alpha) + target.intensity * alpha,
            genre=target.genre,
        )

    def reset(self) -> None:
        """Reset translator state."""
        self._current_params = None
