import pytest

pytest.skip("Not ready to run yet", allow_module_level=True)

def test_content_crud_and_errors(client, agent_payload, tmp_path):
    # initially empty
    r0 = client.get("/api/content")
    assert r0.status_code == 200
    assert r0.json() == []

    # create an agent
    aid = client.post("/api/agents", json=agent_payload).json()["id"]

    # upload a file
    foo = tmp_path / "foo.txt"
    foo.write_text("hello world")
    with open(foo, "rb") as f:
        ru = client.post(
            "/api/content",
            data={"agent_id": str(aid)},
            files={"file": ("foo.txt", f, "text/plain")},
        )

    assert ru.status_code == 200
    item = ru.json()
    cid  = item["id"]
    assert item["filename"] == "foo.txt"
    assert item["agent_id"]  == aid

    # list now includes it
    r1 = client.get("/api/content")
    assert any(x["id"] == cid for x in r1.json())

    # delete it
    rd = client.delete(f"/api/content/{cid}")
    assert rd.status_code == 204

    # back to empty
    assert client.get("/api/content").json() == []

    # 404 on non-existent
    assert client.delete("/api/content/99999").status_code == 404

