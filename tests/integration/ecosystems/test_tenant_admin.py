import pytest
from fastapi.testclient import TestClient
from runtime.api import app

client = TestClient(app)

def test_tenant_admin_requires_header():
    response = client.get("/protected-tenant-admin")
    assert response.status_code == 400  # Tenant ID required

def test_tenant_admin_forbidden_for_non_admin():
    # This test assumes a user exists but is not an admin for tenant 2
    # You would need to set up the user and membership in a real test DB
    response = client.get("/protected-tenant-admin", headers={"X-Tenant-ID": "2"})
    assert response.status_code in (401, 403) 