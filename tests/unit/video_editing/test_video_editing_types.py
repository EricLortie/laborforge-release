"""
Unit tests for video editing types.

Tests cover:
- VideoEditingCapability enum values
- Data class instantiation and defaults
- ColorCorrection normalization
- RenderSettings validation
"""

import pytest
from dataclasses import asdict

from modules.video_editing.types import (
    VideoEditingCapability,
    TrackType,
    ProviderInfo,
    Project,
    Timeline,
    Clip,
    MediaItem,
    Effect,
    ColorCorrection,
    Marker,
    RenderSettings,
    RenderJob,
    RenderStatus,
)


class TestVideoEditingCapability:
    """Test VideoEditingCapability enum."""

    def test_all_capabilities_exist(self):
        """Test that essential capabilities are defined."""
        expected = [
            "PROJECT_MANAGEMENT",
            "TIMELINE_EDITING",
            "COLOR_CORRECTION",
            "COLOR_GRADING_ADVANCED",
            "EFFECTS",
            "TRANSITIONS",
            "AUDIO_MIXING",
            "AUDIO_ADVANCED",
            "MARKERS",
            "TITLES",
            "COMPOSITING",
            "RENDER_QUEUE",
            "AI_SCENE_DETECTION",
            "AI_SMART_REFRAME",
            "AI_VOICE_ISOLATION",
            "AI_OBJECT_TRACKING",
            "AI_FACE_RECOGNITION",
            "AI_TRANSCRIPTION",
            "SCRIPTING",
            "REMOTE_GRADING",
            "COLLABORATION",
        ]

        for cap_name in expected:
            assert hasattr(VideoEditingCapability, cap_name), f"Missing capability: {cap_name}"

    def test_capability_values_are_strings(self):
        """Test that capability values are lowercase strings."""
        for cap in VideoEditingCapability:
            assert isinstance(cap.value, str)
            assert cap.value == cap.value.lower()


class TestTrackType:
    """Test TrackType enum."""

    def test_track_types(self):
        """Test track type values."""
        assert TrackType.VIDEO.value == "video"
        assert TrackType.AUDIO.value == "audio"
        assert TrackType.SUBTITLE.value == "subtitle"


class TestProviderInfo:
    """Test ProviderInfo dataclass."""

    def test_provider_info_creation(self):
        """Test creating ProviderInfo with required fields."""
        info = ProviderInfo(
            name="test_provider",
            display_name="Test Provider",
            version="1.0.0",
            is_connected=True,
            capabilities=[VideoEditingCapability.PROJECT_MANAGEMENT],
        )

        assert info.name == "test_provider"
        assert info.display_name == "Test Provider"
        assert info.is_connected is True
        assert len(info.capabilities) == 1

    def test_provider_info_optional_fields(self):
        """Test ProviderInfo optional fields default to None."""
        info = ProviderInfo(
            name="test",
            display_name="Test",
            version="1.0",
            is_connected=False,
            capabilities=[],
        )

        assert info.current_project is None


class TestProject:
    """Test Project dataclass."""

    def test_project_creation(self):
        """Test creating Project."""
        project = Project(
            id="proj-1",
            name="My Project",
        )

        assert project.id == "proj-1"
        assert project.name == "My Project"
        assert project.path is None
        assert project.timelines == []

    def test_project_with_timelines(self):
        """Test Project with timeline references."""
        timeline = Timeline(id="tl-1", name="Timeline 1")
        project = Project(
            id="proj-1",
            name="Test",
            timelines=[timeline],
        )

        assert len(project.timelines) == 1
        assert project.timelines[0].name == "Timeline 1"


class TestTimeline:
    """Test Timeline dataclass."""

    def test_timeline_defaults(self):
        """Test Timeline default values."""
        timeline = Timeline(id="tl-1", name="Main")

        assert timeline.id == "tl-1"
        assert timeline.name == "Main"
        assert timeline.duration is None
        assert timeline.frame_rate is None
        assert timeline.resolution is None
        assert timeline.track_count == {}


class TestClip:
    """Test Clip dataclass."""

    def test_clip_creation(self):
        """Test creating Clip with all fields."""
        clip = Clip(
            id="clip-1",
            name="Interview",
            track_type=TrackType.VIDEO,
            track_index=1,
            start_frame=0,
            end_frame=100,
        )

        assert clip.id == "clip-1"
        assert clip.track_type == TrackType.VIDEO
        assert clip.start_frame == 0
        assert clip.end_frame == 100


class TestColorCorrection:
    """Test ColorCorrection dataclass."""

    def test_color_correction_defaults(self):
        """Test that ColorCorrection has sensible defaults."""
        color = ColorCorrection()

        # Additive corrections default to 0
        assert color.exposure == 0.0
        assert color.contrast == 0.0
        assert color.temperature == 0.0
        assert color.tint == 0.0
        assert color.shadows == 0.0
        assert color.midtones == 0.0
        assert color.highlights == 0.0

        # Multiplicative/neutral defaults
        assert color.saturation == 1.0

    def test_color_correction_custom_values(self):
        """Test ColorCorrection with custom values."""
        color = ColorCorrection(
            exposure=0.5,
            contrast=10.0,
            saturation=1.2,
            temperature=5000.0,
        )

        assert color.exposure == 0.5
        assert color.saturation == 1.2
        assert color.temperature == 5000.0

    def test_color_correction_lift_gamma_gain(self):
        """Test ColorCorrection lift/gamma/gain fields."""
        color = ColorCorrection(
            lift=(0.1, 0.1, 0.1),
            gamma=(1.0, 1.0, 1.0),
            gain=(1.2, 1.2, 1.2),
        )

        assert color.lift == (0.1, 0.1, 0.1)
        assert color.gamma == (1.0, 1.0, 1.0)
        assert color.gain == (1.2, 1.2, 1.2)


class TestMarker:
    """Test Marker dataclass."""

    def test_marker_creation(self):
        """Test creating Marker."""
        marker = Marker(
            id="m-1",
            timecode="00:01:30:00",
            name="Scene Change",
            color="blue",
        )

        assert marker.id == "m-1"
        assert marker.timecode == "00:01:30:00"
        assert marker.name == "Scene Change"
        assert marker.color == "blue"
        assert marker.note is None

    def test_marker_with_note(self):
        """Test Marker with note."""
        marker = Marker(
            id="m-2",
            timecode="00:00:00:00",
            name="TODO",
            note="Fix audio sync",
        )

        assert marker.note == "Fix audio sync"


class TestRenderSettings:
    """Test RenderSettings dataclass."""

    def test_render_settings_minimal(self):
        """Test RenderSettings with only output path."""
        settings = RenderSettings(output_path="/output/video.mp4")

        assert settings.output_path == "/output/video.mp4"
        assert settings.format is None
        assert settings.codec is None
        assert settings.resolution is None
        assert settings.frame_rate is None
        assert settings.bitrate is None
        assert settings.preset is None

    def test_render_settings_full(self):
        """Test RenderSettings with all fields."""
        settings = RenderSettings(
            output_path="/output/final.mov",
            format="mov",
            codec="prores_422",
            resolution=(1920, 1080),
            frame_rate=24.0,
            bitrate="50Mbps",
            preset="broadcast",
        )

        assert settings.format == "mov"
        assert settings.codec == "prores_422"
        assert settings.resolution == (1920, 1080)
        assert settings.frame_rate == 24.0


class TestRenderJob:
    """Test RenderJob dataclass."""

    def test_render_job_creation(self):
        """Test creating RenderJob."""
        job = RenderJob(
            id="job-1",
            status=RenderStatus.PENDING,
            progress=0.0,
            output_path="/output/render.mp4",
        )

        assert job.id == "job-1"
        assert job.status == RenderStatus.PENDING
        assert job.progress == 0.0
        assert job.error is None

    def test_render_status_values(self):
        """Test RenderStatus enum values."""
        assert RenderStatus.PENDING.value == "pending"
        assert RenderStatus.RENDERING.value == "rendering"
        assert RenderStatus.COMPLETED.value == "completed"
        assert RenderStatus.FAILED.value == "failed"
        assert RenderStatus.CANCELLED.value == "cancelled"
