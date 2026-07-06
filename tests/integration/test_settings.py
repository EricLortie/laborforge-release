# tests/test_settings.py

def test_settings_get_and_put(client):
    # GET
    r = client.get("/api/settings")
    assert r.status_code == 200
    s = r.json()
    assert "llm_provider" in s
    assert "local_dev"    in s

    # PUT flip LLM
    orig = s["llm_provider"]
    alt  = "anthropic" if orig != "anthropic" else "openai"
    s["llm_provider"] = alt

    r2 = client.put("/api/settings", json=s)
    assert r2.status_code == 200
    assert r2.json()["llm_provider"] == alt

    # restore
    s["llm_provider"] = orig
    client.put("/api/settings", json=s)


def test_settings_roundtrip_preserves_schema_and_types(client):
    # 1) GET current settings
    r1 = client.get("/api/settings")
    assert r1.status_code == 200
    orig = r1.json()

    # Basic structure & type assertions
    assert "llm_provider" in orig and isinstance(orig["llm_provider"], str)
    assert "default_agent" in orig and isinstance(orig["default_agent"], str)
    assert "features" in orig and isinstance(orig["features"], dict)
    assert "enable_debates" in orig["features"] and isinstance(orig["features"]["enable_debates"], bool)

    # 2) Modify a boolean and a string field
    updated = orig.copy()
    updated["features"] = updated["features"].copy()
    updated["features"]["enable_debates"] = not updated["features"]["enable_debates"]
    alt_provider = "anthropic" if orig["llm_provider"] != "anthropic" else "openai"
    updated["llm_provider"] = alt_provider

    # 3) PUT back
    r2 = client.put("/api/settings", json=updated)
    assert r2.status_code == 200
    resp = r2.json()

    # Verify our changes took effect
    assert resp["features"]["enable_debates"] == updated["features"]["enable_debates"]
    assert resp["llm_provider"] == updated["llm_provider"]

    # 4) Re-GET and compare keys & types
    r3 = client.get("/api/settings")
    assert r3.status_code == 200
    final = r3.json()

    # Top-level keys must match
    assert set(final.keys()) == set(orig.keys()), "Unexpected schema change"

    # Each value must retain its original type; nested dicts too
    for key, val in orig.items():
        assert isinstance(final[key], type(val)), f"Type mismatch for key '{key}'"
        if isinstance(val, dict):
            assert set(final[key].keys()) == set(val.keys()), f"Nested keys changed for '{key}'"
            for subkey, subv in val.items():
                assert isinstance(final[key][subkey], type(subv)), f"Type mismatch for '{key}.{subkey}'"

    # 5) Restore original settings so subsequent tests see default state
    client.put("/api/settings", json=orig)
