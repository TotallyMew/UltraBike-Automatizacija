"""Composed ``EarningsManager`` service."""

from __future__ import annotations

from datetime import datetime

from Managers.earnings.analytics import EarningsAnalyticsMixin
from Managers.earnings.entries import EarningsEntriesMixin
from Managers.earnings.goals import EarningsGoalsMixin
from Managers.earnings.models import UTC
from Managers.earnings.timer import EarningsTimerMixin


class EarningsManager(
    EarningsEntriesMixin,
    EarningsTimerMixin,
    EarningsGoalsMixin,
    EarningsAnalyticsMixin,
):
    """Single boundary for earnings and timer state.

    The GUI intentionally delegates calculations to this class so the same
    behavior is testable with an in-memory SQLite database.
    """

    def __init__(self, db_manager, settings_manager=None, local_tz=None):
        self.db = db_manager
        self.settings = settings_manager
        self.local_tz = local_tz or datetime.now().astimezone().tzinfo or UTC
