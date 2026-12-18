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
