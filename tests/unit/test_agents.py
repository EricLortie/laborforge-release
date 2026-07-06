def test_agent_crud_and_not_found(client, agent_payload):
    # create
    r1  = client.post("/api/agents", json=agent_payload)
    assert r1.status_code == 200
    ag  = r1.json()
    aid = ag["id"]

    # get
    rg = client.get(f"/api/agents/{aid}")
    assert rg.status_code == 200
    assert rg.json()["name"] == agent_payload["name"]

    # update
    patch = agent_payload.copy()
    patch["name"] = "NewName"
    ru = client.put(f"/api/agents/{aid}", json=patch)
    assert ru.status_code == 200
    assert ru.json()["name"] == "NewName"

    # appears in list
    ids = [a["id"] for a in client.get("/api/agents").json()]
    assert aid in ids

    # delete
    rd = client.delete(f"/api/agents/{aid}")
    assert rd.status_code in (200, 204)

    # get now 404
    assert client.get(f"/api/agents/{aid}").status_code == 404

    # delete unknown still 404
    assert client.delete("/api/agents/99999").status_code == 404

