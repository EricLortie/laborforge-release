def test_health_and_root(client):
    """Test health endpoint returns correct status."""
    r = client.get("/health")
    assert r.status_code == 200
    response_data = r.json()
    assert response_data["status"] == "healthy"
    assert response_data["service"] == "LaborForge API"

    r2 = client.get("/")
    assert r2.status_code == 200
    body = r2.text.lower()
    assert "<html" in body
    assert "api docs" in body


def test_scheduler_metrics_endpoint(client):
    """Test scheduler metrics endpoint (requires authentication)."""
    # Note: This endpoint requires authentication, so we expect 401 without a token
    r = client.get("/api/scheduler/metrics")
    # Without auth, should get 401 or 403
    assert r.status_code in [401, 403]
