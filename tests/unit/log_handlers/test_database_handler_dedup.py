"""
Unit tests for DatabaseHandler write-side dedup/throttle.

The DB log handler writes the FIRST occurrence of a signature per window and
drops the rest (counted, not lost), so a single repeating error can't flood
log_entries with thousands of identical rows. These tests exercise that logic
directly via ``_dedup_should_suppress`` — no database access required.
"""

import logging
import time


def _rec(msg, name="test.logger", level=logging.ERROR):
    return logging.LogRecord(name, level, "file.py", 1, msg, None, None)


class TestDatabaseHandlerDedup:
    def test_first_occurrence_writes_repeats_suppressed(self):
        from modules.log_handlers.database_handler import DatabaseHandler

        h = DatabaseHandler()
        s1, n1 = h._dedup_should_suppress(_rec("boom"), "boom")
        s2, _ = h._dedup_should_suppress(_rec("boom"), "boom")
        s3, _ = h._dedup_should_suppress(_rec("boom"), "boom")
        assert s1 is False and n1 == ""  # first one writes
        assert s2 is True and s3 is True  # repeats within the window are dropped

    def test_numeric_and_hex_variants_collapse(self):
        """`id=1`, `id=2`, ... share one signature (variable parts normalized)."""
        from modules.log_handlers.database_handler import DatabaseHandler

        h = DatabaseHandler()
        s1, _ = h._dedup_should_suppress(_rec("queue failed id=1"), "queue failed id=1")
        s2, _ = h._dedup_should_suppress(_rec("queue failed id=2"), "queue failed id=2")
        s3, _ = h._dedup_should_suppress(_rec("queue failed id=987654"), "queue failed id=987654")
        assert s1 is False  # first writes
        assert s2 is True and s3 is True  # numeric variants collapse -> suppressed

    def test_distinct_signature_is_independent(self):
        from modules.log_handlers.database_handler import DatabaseHandler

        h = DatabaseHandler()
        h._dedup_should_suppress(_rec("alpha"), "alpha")
        # Different logger name -> different signature -> still writes.
        s_name, _ = h._dedup_should_suppress(_rec("alpha", name="other.logger"), "alpha")
        # Different level -> different signature -> still writes.
        s_level, _ = h._dedup_should_suppress(_rec("alpha", level=logging.WARNING), "alpha")
        assert s_name is False and s_level is False

    def test_new_window_writes_with_suppressed_count(self):
        from modules.log_handlers.database_handler import DatabaseHandler

        h = DatabaseHandler()
        h._dedup_window_s = 0.3
        assert h._dedup_should_suppress(_rec("storm"), "storm")[0] is False  # writes
        assert h._dedup_should_suppress(_rec("storm"), "storm")[0] is True   # +1 suppressed
        assert h._dedup_should_suppress(_rec("storm"), "storm")[0] is True   # +2 suppressed
        time.sleep(0.35)
        suppress, note = h._dedup_should_suppress(_rec("storm"), "storm")
        assert suppress is False  # window rolled over -> writes again
        assert "+2 identical occurrence(s) suppressed" in note  # the count is carried forward

    def test_cache_is_bounded(self):
        from modules.log_handlers.database_handler import DatabaseHandler

        h = DatabaseHandler()
        h._dedup_max_keys = 10
        for i in range(60):
            # Two-letter alphabetic suffixes survive normalization -> 60 distinct signatures.
            msg = f"distinct-error-{chr(97 + i % 26)}{chr(97 + i // 26)}"
            h._dedup_should_suppress(_rec(msg), msg)
        assert len(h._dedup_cache) <= 10

    def test_fail_open_on_bad_input(self):
        """A dedup bug must never drop a log: any error -> (False, '')."""
        from modules.log_handlers.database_handler import DatabaseHandler

        h = DatabaseHandler()
        # message=None breaks the regex .sub() -> must fail open (write, no suppression).
        assert h._dedup_should_suppress(_rec("x"), None) == (False, "")
