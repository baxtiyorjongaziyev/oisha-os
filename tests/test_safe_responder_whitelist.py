"""Oisha bilan yozisha oladiganlar asosiy jamoa roʻyxatidan quriladi; ishdan ketganlar chiqmaydi."""
from src.services.core import safe_responder as sr
from src.services.core.crm import pipelines_catalog as pc


def test_departed_staff_not_whitelisted():
    allowed = sr.build_team_whitelist()
    assert not sr._in_whitelist(allowed, None, "E_Oydinn")
    assert not sr._in_whitelist(allowed, None, "@Oydin_JonBranding")


def test_active_staff_and_extras_whitelisted():
    allowed = sr.build_team_whitelist()
    assert sr._in_whitelist(allowed, 8878762085, None)  # Rayxona (team_roster)
    assert sr._in_whitelist(allowed, None, "rayxonjonbranding")  # katta-kichik harf farqi yoʻq
    assert sr._in_whitelist(allowed, None, "@MumtozmaxalJonbranding")
    assert sr._in_whitelist(allowed, 150074828, None)  # egasi
    assert not sr._in_whitelist(allowed, 123, "begona_odam")


def test_departed_seller_not_in_crm_sellers():
    assert all(s["slug"] != "oydin" for s in pc.CRM_SELLERS)
    assert pc.SELLER_ID_TO_NAME[13838466] == "Oydin (ishdan ketgan)"
