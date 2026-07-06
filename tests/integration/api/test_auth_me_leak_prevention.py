from fastapi.testclient import TestClient


def test_auth_me_does_not_expose_api_key(client: TestClient):
    response = client.get("/api/auth/me")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert "api_key" not in payload
