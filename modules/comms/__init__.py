"""Cross-cutting comms infrastructure (Phase 0).

Subpackages:
    reliability  — DLQ, per-provider circuit breaker, send-rate anomaly detector.
    routing      — Multi-provider routing patterns (primary+fallback, purpose, fan-out).
    validation   — 4-step provider validator + health-status dataclasses.

See docs/architecture/EXTERNAL_COMMS_PHASE0_PLUMBING.md for the rollout context
and docs/architecture/EXTERNAL_COMMS_ARCHITECTURE.md for the long-form principles.
"""
