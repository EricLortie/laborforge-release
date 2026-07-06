import pytest
from fastapi.testclient import TestClient
# Import removed - use isolated testing approach

# Test client setup moved to fixtures

def test_superuser_protected_endpoint():
    response = client.get("/protected-superadmin")
    assert response.status_code in (401, 403) 