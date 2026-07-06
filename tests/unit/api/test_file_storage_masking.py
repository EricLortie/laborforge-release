from modules.api.file_storage import _mask_sensitive_config


def test_mask_sensitive_config_masks_secrets():
    masked = _mask_sensitive_config(
        {
            "endpoint": "https://example.test",
            "api_key": "abcdef1234567890",
            "secret_key": "super-secret-value",
            "password": "p@ssw0rd",
            "nested_token": "token-1234567890",
        }
    )

    assert masked["endpoint"] == "https://example.test"
    assert masked["api_key"] != "abcdef1234567890"
    assert masked["secret_key"] != "super-secret-value"
    assert masked["password"] != "p@ssw0rd"
    assert masked["nested_token"] != "token-1234567890"
    assert "..." in masked["api_key"] or masked["api_key"] == "****"
