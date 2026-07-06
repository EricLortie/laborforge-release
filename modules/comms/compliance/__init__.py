"""Compliance enforcement for outbound comms.

Phase 0 / Phase 1 ship the opt-out registry as the first concrete
enforcement layer. Future modules in this package: TCPA time-window
checks, GDPR residency tagging, HIPAA BAA gating per provider.

See docs/architecture/EXTERNAL_COMMS_PRODUCTION_HARDENING.md item P0-1.
"""

from modules.comms.compliance.opt_out import (
    OPT_OUT_KEYWORDS,
    OPT_IN_KEYWORDS,
    OptOutDecision,
    OptOutService,
    detect_opt_out_keyword,
    detect_opt_in_keyword,
    normalize_recipient,
)
from modules.comms.compliance.tcpa import (
    DEFAULT_WINDOW_END_LOCAL,
    DEFAULT_WINDOW_START_LOCAL,
    TCPA_CHANNELS,
    TcpaDecision,
    TcpaWindow,
    channel_subject_to_tcpa,
    check_send_window,
    resolve_recipient_timezones,
    resolve_window_for_channel,
)
from modules.comms.compliance.baa import (
    BAA_COMPLIANCE_TAG,
    HIPAABAAViolation,
    enforce_baa,
    is_baa_eligible,
    is_healthcare_mode,
)

__all__ = [
    # opt-out
    "OPT_OUT_KEYWORDS",
    "OPT_IN_KEYWORDS",
    "OptOutDecision",
    "OptOutService",
    "detect_opt_out_keyword",
    "detect_opt_in_keyword",
    "normalize_recipient",
    # TCPA
    "DEFAULT_WINDOW_END_LOCAL",
    "DEFAULT_WINDOW_START_LOCAL",
    "TCPA_CHANNELS",
    "TcpaDecision",
    "TcpaWindow",
    "channel_subject_to_tcpa",
    "check_send_window",
    "resolve_recipient_timezones",
    "resolve_window_for_channel",
    # HIPAA BAA
    "BAA_COMPLIANCE_TAG",
    "HIPAABAAViolation",
    "enforce_baa",
    "is_baa_eligible",
    "is_healthcare_mode",
]
