def test_register_blocked_by_default(client, monkeypatch):
    # Make deterministic regardless of runner env
    monkeypatch.delenv("ALLOW_OPEN_REGISTRATION", raising=False)
    resp = client.post("/api/auth/register", json={"email": "blocked@example.com", "password": "pw12345678"})
    assert resp.status_code == 403


def test_register_allowed_with_env_opt_in(client, monkeypatch):
    monkeypatch.setenv("ALLOW_OPEN_REGISTRATION", "true")
    import uuid
    resp = client.post("/api/auth/register", json={"email": f"open-{uuid.uuid4().hex[:10]}@example.com", "password": "pw12345678"})
    assert resp.status_code in (200, 201)



