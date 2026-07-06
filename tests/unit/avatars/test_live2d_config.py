"""
Live2D Avatar Configuration Tests

Tests for Live2D avatar configuration validation and API schema.
Run with: docker exec laborforge-dev-api-1 pytest tests/unit/avatars/test_live2d_config.py -v
"""

import pytest
from pydantic import ValidationError


class TestLive2DConfigModel:
    """Tests for Live2DConfigModel Pydantic schema validation."""

    def test_live2d_config_defaults(self):
        """Test that Live2DConfigModel has sensible defaults."""
        from modules.api.avatars import Live2DConfigModel

        config = Live2DConfigModel()

        assert config.modelId is None
        assert config.customModelUrl is None
        assert config.scale == 1.0
        assert config.backgroundColor == "#1a1a2e"
        assert config.position == {"x": 0.5, "y": 0.8}
        assert config.lipSyncSensitivity == 1.0
        assert config.lipSyncSmoothing == 0.5
        assert config.idleMotion == {"enabled": True}
        assert config.expressionMap is None
        assert config.preferences is None

    def test_live2d_config_with_model_id(self):
        """Test Live2DConfigModel with a specific model ID."""
        from modules.api.avatars import Live2DConfigModel

        config = Live2DConfigModel(
            modelId="haru",
            scale=1.2,
            backgroundColor="#000000",
        )

        assert config.modelId == "haru"
        assert config.scale == 1.2
        assert config.backgroundColor == "#000000"

    def test_live2d_config_with_custom_url(self):
        """Test Live2DConfigModel with custom model URL."""
        from modules.api.avatars import Live2DConfigModel

        config = Live2DConfigModel(
            customModelUrl="https://example.com/model/custom.model3.json",
            scale=0.8,
        )

        assert config.customModelUrl == "https://example.com/model/custom.model3.json"
        assert config.scale == 0.8

    def test_live2d_config_scale_validation_min(self):
        """Test that scale has minimum value validation."""
        from modules.api.avatars import Live2DConfigModel

        with pytest.raises(ValidationError) as exc_info:
            Live2DConfigModel(scale=0.05)  # Below minimum of 0.1

        assert "scale" in str(exc_info.value)

    def test_live2d_config_scale_validation_max(self):
        """Test that scale has maximum value validation."""
        from modules.api.avatars import Live2DConfigModel

        with pytest.raises(ValidationError) as exc_info:
            Live2DConfigModel(scale=5.0)  # Above maximum of 3.0

        assert "scale" in str(exc_info.value)

    def test_live2d_config_lip_sync_sensitivity_validation(self):
        """Test lip sync sensitivity bounds."""
        from modules.api.avatars import Live2DConfigModel

        # Valid values
        config = Live2DConfigModel(lipSyncSensitivity=0.1)
        assert config.lipSyncSensitivity == 0.1

        config = Live2DConfigModel(lipSyncSensitivity=3.0)
        assert config.lipSyncSensitivity == 3.0

        # Invalid - too low
        with pytest.raises(ValidationError):
            Live2DConfigModel(lipSyncSensitivity=0.0)

        # Invalid - too high
        with pytest.raises(ValidationError):
            Live2DConfigModel(lipSyncSensitivity=4.0)

    def test_live2d_config_lip_sync_smoothing_validation(self):
        """Test lip sync smoothing bounds."""
        from modules.api.avatars import Live2DConfigModel

        # Valid values
        config = Live2DConfigModel(lipSyncSmoothing=0.0)
        assert config.lipSyncSmoothing == 0.0

        config = Live2DConfigModel(lipSyncSmoothing=0.9)
        assert config.lipSyncSmoothing == 0.9

        # Invalid - too high
        with pytest.raises(ValidationError):
            Live2DConfigModel(lipSyncSmoothing=1.0)

    def test_live2d_config_with_expression_map(self):
        """Test Live2DConfigModel with expression mapping."""
        from modules.api.avatars import Live2DConfigModel

        config = Live2DConfigModel(
            modelId="haru",
            expressionMap={
                "neutral": "f00",
                "happy": "f02",
                "sad": "f04",
                "angry": "f05",
            },
        )

        assert config.expressionMap["neutral"] == "f00"
        assert config.expressionMap["happy"] == "f02"
        assert len(config.expressionMap) == 4

    def test_live2d_config_with_preferences(self):
        """Test Live2DConfigModel with auto-matching preferences."""
        from modules.api.avatars import Live2DConfigModel

        config = Live2DConfigModel(
            preferences={
                "preferredTraits": ["friendly", "professional"],
                "preferredStyles": ["anime"],
            }
        )

        assert config.preferences["preferredTraits"] == ["friendly", "professional"]
        assert config.preferences["preferredStyles"] == ["anime"]

    def test_live2d_config_extra_fields_allowed(self):
        """Test that extra fields are allowed (for forward compatibility)."""
        from modules.api.avatars import Live2DConfigModel

        config = Live2DConfigModel(
            modelId="haru",
            futureField="some_value",  # Extra field
        )

        assert config.modelId == "haru"
        # Extra fields should be preserved
        assert hasattr(config, "futureField") or config.model_extra.get("futureField") == "some_value"


class TestAvatarConfigModelWithLive2D:
    """Tests for AvatarConfigModel with Live2D configuration."""

    def test_avatar_config_with_live2d(self):
        """Test AvatarConfigModel includes Live2D config."""
        from modules.api.avatars import AvatarConfigModel, Live2DConfigModel

        config = AvatarConfigModel(
            avatar_type="live2d",
            live2d=Live2DConfigModel(
                modelId="haru",
                scale=1.0,
            ),
        )

        assert config.avatar_type == "live2d"
        assert config.live2d is not None
        assert config.live2d.modelId == "haru"

    def test_avatar_config_live2d_from_dict(self):
        """Test AvatarConfigModel can parse Live2D config from dict."""
        from modules.api.avatars import AvatarConfigModel

        config = AvatarConfigModel(
            avatar_type="live2d",
            live2d={
                "modelId": "shizuku",
                "scale": 0.9,
                "backgroundColor": "#1a1a2e",
            },
        )

        assert config.avatar_type == "live2d"
        assert config.live2d.modelId == "shizuku"
        assert config.live2d.scale == 0.9

    def test_avatar_config_with_avatar_preferences(self):
        """Test AvatarConfigModel with avatarPreferences field."""
        from modules.api.avatars import AvatarConfigModel

        config = AvatarConfigModel(
            avatar_type="live2d",
            avatarPreferences={
                "preferredTraits": ["warm", "friendly"],
                "preferredStyles": ["anime"],
                "preferredGenderPresentation": "feminine",
            },
        )

        assert config.avatarPreferences is not None
        assert config.avatarPreferences["preferredTraits"] == ["warm", "friendly"]

    def test_avatar_config_wireframe_still_works(self):
        """Test that wireframe avatar config still works."""
        from modules.api.avatars import AvatarConfigModel

        config = AvatarConfigModel(
            avatar_type="wireframe",
            face_definition={
                "vertices": [],
                "edges": [],
                "identity_seed": 12345,
            },
            wireframe={
                "detail_level": "medium",
                "style": {"primaryColor": "#00ff00"},
            },
        )

        assert config.avatar_type == "wireframe"
        assert config.face_definition["identity_seed"] == 12345
        assert config.wireframe["detail_level"] == "medium"

    def test_avatar_config_sprite_still_works(self):
        """Test that sprite avatar config still works."""
        from modules.api.avatars import AvatarConfigModel

        config = AvatarConfigModel(
            avatar_type="sprite",
            expressions={"neutral": "neutral.png", "happy": "happy.png"},
            lip_sync={"enabled": True, "smoothing": 0.5},
        )

        assert config.avatar_type == "sprite"
        assert config.expressions["neutral"] == "neutral.png"
        assert config.lip_sync["enabled"] is True


class TestLive2DAvatarCreation:
    """Tests for creating Live2D avatars via the schema."""

    def test_create_avatar_request_with_live2d(self):
        """Test CreateAvatarRequest with Live2D config."""
        from modules.api.avatars import CreateAvatarRequest

        request = CreateAvatarRequest(
            model_url="",  # Live2D doesn't need model_url
            design_type="live2d",
            avatar_config={
                "avatar_type": "live2d",
                "live2d": {
                    "modelId": "haru",
                    "scale": 1.0,
                    "backgroundColor": "#1a1a2e",
                    "lipSyncSensitivity": 1.0,
                    "lipSyncSmoothing": 0.5,
                    "idleMotion": {"enabled": True},
                },
            },
        )

        assert request.design_type == "live2d"
        assert request.avatar_config["avatar_type"] == "live2d"
        assert request.avatar_config["live2d"]["modelId"] == "haru"

    def test_update_avatar_request_with_live2d(self):
        """Test UpdateAvatarRequest with Live2D config."""
        from modules.api.avatars import UpdateAvatarRequest, AvatarConfigModel

        request = UpdateAvatarRequest(
            avatar_config=AvatarConfigModel(
                avatar_type="live2d",
                live2d={
                    "modelId": "shizuku",
                    "scale": 1.2,
                },
            ),
            is_active=True,
        )

        assert request.is_active is True
        assert request.avatar_config.avatar_type == "live2d"
        assert request.avatar_config.live2d.modelId == "shizuku"
