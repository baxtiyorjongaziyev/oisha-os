"""Synthetic calendar boundaries independent of host timezone."""
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from src.services.core.crm.daily_report import models


def test_tashkent_report_uses_local_midnight(monkeypatch):
    zone = ZoneInfo("Asia/Tashkent")
    monkeypatch.setattr(models, "get_local_timezone", lambda: zone)
    monkeypatch.setattr(models, "get_local_now", lambda: datetime(2027, 1, 1, 0, 10, tzinfo=zone))
    start, end = models._ts_today()
    assert datetime.fromtimestamp(start, timezone.utc) == datetime(2026, 12, 31, 19, tzinfo=timezone.utc)
    assert end - start == 86399
    assert models._ts_yesterday()[1] == start - 1
    assert models.report_bounds(date(2026, 12, 31), date(2027, 1, 1)) == (start - 86400, end)


def test_daily_report_uses_selected_day_and_snapshot(monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock, Mock
    from src.services.core.crm.daily_report.fetcher import AmoFetcherMixin
    from src.services.core.crm.parallel import reports

    target = date(2026, 12, 18)
    snapshot = AsyncMock(return_value=([], [], [], [], [], [], [], [], [], {}))
    monkeypatch.setattr(reports, "period_snapshot", snapshot)
    client = AmoFetcherMixin()
    client._calc_avg_response = AsyncMock(return_value=None)
    client._save_stats = Mock()
    stats = asyncio.run(client.fetch_stats(target))
    snapshot.assert_awaited_once_with(*models.report_bounds(target, target))
    assert stats.date_label == target.strftime("%b %d, %Y")
    client._save_stats.assert_called_once_with(target, stats)
