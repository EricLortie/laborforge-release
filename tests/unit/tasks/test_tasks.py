def test_task_crud_and_approval_cycle(client):
    # empty initially
    assert client.get("/api/tasks").json() == []

    base = {
        "created_by":        "x",
        "provider":          "openai",
        "action_type":       "echo",
        "description":       "hi",
        "input_data":        {},
        "requires_approval": False,
    }

    # create without approval
    t1   = client.post("/api/tasks", json=base).json()
    tid1 = t1["task_id"]
    assert any(t["task_id"] == tid1 for t in client.get("/api/tasks").json())

    # create *with* approval
    b2   = base.copy()
    b2["requires_approval"] = True
    t2   = client.post("/api/tasks", json=b2).json()
    tid2 = t2["task_id"]
    assert any(
        t["task_id"] == tid2
        for t in client.get("/api/tasks?requires_approval=true").json()
    )

    # approve it → disappears from pending list
    ap = client.post(f"/api/tasks/{tid2}/approve")
    assert ap.status_code in (200, 204)
    assert all(
        t["task_id"] != tid2
        for t in client.get("/api/tasks?requires_approval=true").json()
    )

    # reject a fresh one
    t3   = client.post("/api/tasks", json=b2).json()
    tid3 = t3["task_id"]
    rj   = client.post(f"/api/tasks/{tid3}/reject")
    assert rj.status_code in (200, 204)
