import pytest

pytest.skip("Not ready to run yet", allow_module_level=True)

from modules.rlhf_logger import log_signal

def test_rlhf_signals_endpoints(client):
    # start empty
    assert client.get("/api/rlhf-signals").json() == []

    # log one
    log_signal("agentX", "do_it", True)

    # see it
    sigs = client.get("/api/rlhf-signals").json()
    assert any(s["agent_id"] == "agentX" and s["approved"] for s in sigs)
