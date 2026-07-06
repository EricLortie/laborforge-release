"""Unit tests for Osprey Celery task registration and beat schedule."""

import pytest


class TestTaskRegistration:
    def test_flush_outbox_registered(self):
        from modules.tasks.osprey_tasks import flush_outbox
        assert flush_outbox.name == "modules.tasks.osprey_tasks.flush_outbox"

    def test_consume_verdicts_registered(self):
        from modules.tasks.osprey_tasks import consume_verdicts
        assert consume_verdicts.name == "modules.tasks.osprey_tasks.consume_verdicts"

    def test_reconcile_registered(self):
        from modules.tasks.osprey_tasks import reconcile_failed_actions
        assert reconcile_failed_actions.name == "modules.tasks.osprey_tasks.reconcile_failed_actions"

    def test_health_check_registered(self):
        from modules.tasks.osprey_tasks import health_check
        assert health_check.name == "modules.tasks.osprey_tasks.health_check"

    def test_replay_registered(self):
        from modules.tasks.osprey_tasks import replay_events
        assert replay_events.name == "modules.tasks.osprey_tasks.replay_events"


class TestTaskRouting:
    def test_osprey_routes_present(self):
        from modules.celery_app import celery_app
        routes = celery_app.conf.task_routes
        assert 'modules.tasks.osprey_tasks.flush_outbox' in routes
        # flush_outbox publishes pending Osprey policy events to the transport;
        # it is routed to high_priority (matching its beat entry: priority 9,
        # expires 50s) so policy-event delivery is not delayed behind bulk work.
        assert routes['modules.tasks.osprey_tasks.flush_outbox']['queue'] == 'high_priority'
        assert routes['modules.tasks.osprey_tasks.consume_verdicts']['queue'] == 'high_priority'
        assert routes['modules.tasks.osprey_tasks.reconcile_failed_actions']['queue'] == 'low_priority'


class TestBeatSchedule:
    def test_osprey_beat_entries_present(self):
        from modules.celery_app import celery_app
        schedule = celery_app.conf.beat_schedule
        assert 'osprey-flush-outbox-every-2-minutes' in schedule
        assert 'osprey-health-check-every-5-minutes' in schedule
        assert 'osprey-reconcile-failed-every-10-minutes' in schedule
