from datetime import datetime

from src.services.core.crm import sales_rnp as r

SELLER_FIELD = 1559389


def _lead(lid, seller=None, price=0, created=0, closed=0, status=0):
    cf = [{"field_id": SELLER_FIELD, "values": [{"value": seller}]}] if seller else []
    return {"id": lid, "price": price, "created_at": created, "closed_at": closed, "status_id": status, "custom_fields_values": cf}


def test_bonus_tiers():
    assert r.bonus_for(20_000_000) == 600_000
    assert r.bonus_for(30_000_000) == 900_000
    assert r.bonus_for(40_000_000) == 1_600_000
    assert r.bonus_for(60_000_000) == 3_600_000
    assert r.bonus_for(80_000_000) == 5_600_000
    assert r.bonus_for(100_000_000) == 8_000_000


def test_next_tier():
    assert r.next_tier(35_000_000) == (40_000_000, 5_000_000, 1_600_000)
    assert r.next_tier(120_000_000) is None


def test_compute_and_format():
    now = datetime(2026, 12, 10, 19, 0)
    today = int(now.replace(hour=9).timestamp())
    month_leads = [_lead(1, "Rayxon", created=today), _lead(2, "Shahnoza", created=today - 5 * 86400), _lead(3, created=today)]
    won = [_lead(10, "Rayxon", price=20_000_000), _lead(11, "Rayxon", price=0), _lead(12, "Mumtozmaxal", price=5_000_000)]
    stats = r.compute(month_leads, won, {1: "rayxona", 99: None}, {"rayxona": 60_000_000, "shahnoza": 80_000_000}, now)
    ra = stats["rayxona"]
    assert (ra["leads_today"], ra["talks_today"], ra["won"], ra["revenue"], ra["zero_price"]) == (1, 1, 2, 20_000_000, 1)
    assert ra["pct"] == 33.3 and ra["forecast"] == 62_000_000
    assert stats["shahnoza"]["leads_today"] == 0 and stats["shahnoza"]["leads_month"] == 1
    assert stats["_none"]["leads_today"] == 1 and stats["_none"]["talks_today"] == 1
    assert stats["mumtozmaxal"]["pct"] == 0.0  # reja yoʻq
    txt = r.format_group(stats, now)
    assert "Rayxona" in txt and "narx 0" in txt
    p = r.format_personal("rayxona", ra)
    assert "rejaga yetib boryapsizmi" in p and "Yana" in p
    recs = r.airtable_records(stats, now)
    assert recs[0]["fields"]["Kalit"] == "rayxona:2026-12"


def test_status_after():
    assert r._status_after({"value_after": [{"lead_status": {"id": 87609522}}]}) == 87609522
