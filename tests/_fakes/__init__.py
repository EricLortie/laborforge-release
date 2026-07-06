"""Reusable test fakes for LaborForge.

Currently provides:
  - :mod:`tests._fakes.llm` — scriptable FakeLLM client + LangChain model that
    can be substituted for real provider clients in graph/executor tests.

Add new fakes as siblings — never inline in individual test files. The
ad-hoc-fake pattern (see the old _FakeLLM in
tests/integration/conversations/test_context_reset.py) makes graph tests
mock at every site and produces drift; one shared fake per dependency
boundary stays consistent.
"""
