from modules.security.chat_gate import ChatSecurityBlockedError, run_tier0_gate


def test_run_tier0_gate_returns_issue_metadata(monkeypatch) -> None:
    class _Cfg:
        tier0_enabled = True

    class _Result:
        action = "ALLOW"
        issues = [{"kind": "prompt_injection"}]

        def to_dict(self):
            return {"issues": self.issues}

    class _Checker:
        def check(self, **kwargs):
            return _Result()

    monkeypatch.setattr("modules.security.chat_gate.get_cached_security_config", lambda _eco: _Cfg())
    monkeypatch.setattr("modules.security.chat_gate.get_deterministic_checker", lambda: _Checker())

    data = run_tier0_gate(content="hello", ecosystem_id=1, conversation_id=2, user_id=3)
    assert data == {"issues": [{"kind": "prompt_injection"}]}


def test_run_tier0_gate_blocks_message(monkeypatch) -> None:
    from modules.security import SecurityAction

    class _Cfg:
        tier0_enabled = True

    class _Result:
        action = SecurityAction.BLOCK
        issues = []
        message = "blocked by policy"

    class _Checker:
        def check(self, **kwargs):
            return _Result()

    monkeypatch.setattr("modules.security.chat_gate.get_cached_security_config", lambda _eco: _Cfg())
    monkeypatch.setattr("modules.security.chat_gate.get_deterministic_checker", lambda: _Checker())

    try:
        run_tier0_gate(content="bad", ecosystem_id=1, conversation_id=2, user_id=3)
        assert False, "Expected ChatSecurityBlockedError"
    except ChatSecurityBlockedError as exc:
        assert exc.message == "blocked by policy"
