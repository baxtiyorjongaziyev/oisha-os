import pytest
from fastapi import HTTPException

from src.api.rbac import Principal, Role
from src.api.routes import seller_panel as route
from src.services.core.crm import seller_panel as panel

RAYXON = {"recDbMupPcviBctAd"}


def test_bonus_tiers():
    assert panel.bonus_for(29_900_000)["bonus"] is None
    assert panel.bonus_for(30_000_000)["bonus"] == 900_000
    assert panel.bonus_for(79_000_000)["bonus"] == 3_600_000
    assert panel.bonus_for(150_000_000) == {"bonus": 8_000_000, "tier": 100_000_000, "next": None}


def test_revenue_attribution_and_unpriced_debt_unknown():
    projects = [{"id": "p1", "fields": {panel.P_SELLER: ["recDbMupPcviBctAd"], panel.P_DEBT_UZS: 5}}]
    txs = [
        {"fields": {panel.T_DATE: "2026-12-01", panel.T_INCOME_UZS: 10, panel.T_PROJECT: ["p1"]}},
        {"fields": {panel.T_DATE: "2026-12-02", panel.T_INCOME_UZS: 7, panel.T_SELLER: ["other"],
                    panel.T_PROJECT: ["p1"]}},
    ]
    assert panel.revenue_by_month(txs, projects, RAYXON) == {"2026-12": 10}
    summary = panel.project_summary(projects, RAYXON, "2026-12")
    assert summary["unpriced"][0]["debt"] is None and summary["debt_all"] == 0


def test_projects_missing_seller_are_surfaced_not_merged():
    projects = [{"id": "p1", "fields": {panel.P_NAME: "A"}}]
    txs = [{"fields": {panel.T_SELLER: ["recDbMupPcviBctAd"], panel.T_PROJECT: ["p1"]}}]
    assert panel.project_summary(projects, RAYXON, "2026-12")["count"] == 0
    assert panel.unlinked_projects(txs, projects, RAYXON, "2026-12")["count"] == 1
    assert panel.unassigned_unpriced(projects) == ["A"]


def test_call_kpi_counts_unique_answered_clients():
    call = {"user_account": "a@x", "answered": 1, "start_time": 1796360000, "duration": 90,
            "client_number": "+998901234567"}
    result = panel.call_summary([call, call, {**call, "user_account": "b@x"}], "a@x")
    assert (result["answered"], result["minutes"], result["talk_bonus"]) == (1, 3, 0)


@pytest.mark.asyncio
async def test_non_owner_roles_and_unmapped_seller_rejected(monkeypatch):
    with pytest.raises(HTTPException) as err:
        await route.seller_panel_data(principal=Principal("t", Role.TARGETOLOG, "session"))
    assert err.value.status_code == 403
    monkeypatch.setenv("OISHA_CRM_SELLER_ENUM_MAP_JSON", "{}")
    with pytest.raises(HTTPException) as err:
        await route._own_key(Principal("s", Role.SELLER, "session"), {"rayxon": 1})
    assert err.value.status_code == 403


@pytest.mark.asyncio
async def test_seller_sees_only_own_panel_and_failed_sources_are_not_zero(monkeypatch):
    async def enums(_):
        return {"rayxon": 1, "shahnoza": 2}

    async def boom(*_):
        raise RuntimeError("x")

    monkeypatch.setenv("OISHA_CRM_SELLER_ENUM_MAP_JSON", '{"s": 2}')
    monkeypatch.setattr(route, "_amocrm", lambda: object())
    monkeypatch.setattr(route, "_seller_enums", enums)
    for name in ("_load_airtable", "_load_calls", "_load_leads"):
        monkeypatch.setattr(route, name, boom)
    data = await route.seller_panel_data(
        month="2026-12", seller="rayxon", principal=Principal("s", Role.SELLER, "session")
    )
    assert data["sellers"] == [{"key": "shahnoza", "name": "Shahnoza"}]
    assert len(data["errors"]) == 3
