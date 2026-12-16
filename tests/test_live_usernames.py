from src.services.core.crm import team_roster
from src.services.core.crm.live_usernames import read_seen, record_seen
from src.services.core.name_checks.mcp_reader import to_message

RAYXONA_ID = 8878762085


def test_record_and_read_seen(tmp_path):
    db = str(tmp_path / "crm.db")
    assert read_seen(db) == {}
    assert record_seen([(RAYXONA_ID, "@RayxonMenejer"), (None, "x"), (5, "")], db) == 1
    assert read_seen(db) == {RAYXONA_ID: "RayxonMenejer"}
    record_seen([(RAYXONA_ID, "RayxonYangi")], db)
    assert read_seen(db) == {RAYXONA_ID: "RayxonYangi"}


def test_roster_uses_username_seen_in_group(tmp_path):
    db = str(tmp_path / "crm.db")
    before = {m.slug: m.tg_username for m in team_roster.get_active_staff(db_path=db)}
    assert before["rayxona"] == "@RayxonJonbranding"

    record_seen([(RAYXONA_ID, "RayxonMenejer")], db)
    sellers = {m.slug: m for m in team_roster.get_active_staff(roles=["seller"], db_path=db)}
    assert sellers["rayxona"].tg_username == "@RayxonMenejer"
    assert sellers["mumtozmaxal"].tg_username == "@MumtozmaxalJonbranding"  # koʻrilmagan: oʻzgarmaydi
    assert team_roster.get_rep_tg_usernames(db_path=db)["rayxon"] == "@RayxonMenejer"
    # eski username boʻyicha ham topiladi
    assert team_roster.find_staff("@RayxonJonbranding", db_path=db).slug == "rayxona"
    assert team_roster.find_staff("RayxonMenejer", db_path=db).slug == "rayxona"


def test_mcp_record_keeps_username():
    msg = to_message({"id": 1, "date": "2026-12-16T06:44:19+00:00", "sender_id": RAYXONA_ID,
                      "username": "RayxonMenejer", "text": "salom"})
    assert msg.username == "RayxonMenejer"
    assert to_message({"id": 2, "text": "x"}).username is None
