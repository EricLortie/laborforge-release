import pytest

@pytest.mark.tools
def test_tools_and_retrieve(client):
    tls = client.get("/api/tools")
    assert tls.status_code == 200
    for t in tls.json():
        assert "name" in t
        assert "path" in t

    # stubbed RAG
    rr = client.post("/api/retrieve", json={"query": "foo", "k": 2})
    assert rr.status_code == 200
    assert isinstance(rr.json(), list)
