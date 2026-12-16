"""Xodim ismi: Telegram ismidan olinadi, xodim soʻragan ism ustun turadi."""
import asyncio
from types import SimpleNamespace

from src.services.core.crm import staff_address, staff_tg_names as names
from src.services.core.dispatcher import handlers_address

SHAHNOZA_ID = 8802892610
RAYXONA_ID = 8878762085


def test_clean_first_name():
    assert names.clean_first_name("Shahnoza Business Asisstant Jon Work") == "Shahnoza"
    assert names.clean_first_name("🌸 RAYXONA 🌸") == "Rayxona"
    assert names.clean_first_name("  Oʻgʻiloy ✨") == "Oʻgʻiloy"
    assert names.clean_first_name("Jon Branding Finansist") == ""  # ish akkaunti nomi
    assert names.clean_first_name("Sh.") == ""
    assert names.clean_first_name("💼") == ""


def test_parse_call_me():
    assert names.parse_call_me("Oisha, menga Aziza opa deb murojaat qiling") == "Aziza opa"
    assert names.parse_call_me('Meni "Rayxon" deb chaqiring!') == "Rayxon"
    assert names.parse_call_me("Зови меня Шахноза!") == "Шахноза"
    assert names.parse_call_me("oisha call me Dilbar please") == "Dilbar"
    assert names.parse_call_me("menga ham yordam bering") == ""


def test_record_and_read(tmp_path):
    db = str(tmp_path / "crm.db")
    assert names.read_names(db) == {}
    assert names.record_names([(RAYXONA_ID, "🌸 Rayxona 🌸"), (5, "💼"), (None, "Ali")], db) == 1
    assert names.read_names(db) == {RAYXONA_ID: "Rayxona"}
    names.record_names([(RAYXONA_ID, "Rayxon")], db)
    assert names.read_names(db) == {RAYXONA_ID: "Rayxon"}
    assert names.record_preferred(RAYXONA_ID, "Rayxonoy", db, said_text="menga Rayxonoy deb ayting")
    assert names.read_preferred(db) == {RAYXONA_ID: "Rayxonoy"}


def test_address_order(tmp_path, monkeypatch):
    db = str(tmp_path / "crm.db")
    monkeypatch.setattr(staff_address, "_db_path", lambda: db)
    rayxona = SimpleNamespace(slug="rayxona", name="Rayxona Rahimova", tg_user_id=RAYXONA_ID)
    shahnoza = SimpleNamespace(slug="shahnoza", name="Shahnoza Abdijabborova", tg_user_id=SHAHNOZA_ID)

    assert staff_address.address_name_of(rayxona) == "Rayxona"  # roʻyxatdagi ism
    names.record_names([(RAYXONA_ID, "Rayxon 🌷"), (SHAHNOZA_ID, "Shahnoza Business")], db)
    assert staff_address.address_name_of(rayxona) == "Rayxon"  # Telegram ismi
    assert staff_address.address_name_of(shahnoza) == "Shahnozabonu"  # saqlangan ism ustun
    names.record_preferred(RAYXONA_ID, "Rayxonoy", db)
    assert staff_address.address_name_of(rayxona) == "Rayxonoy"  # xodim soʻragani eng ustun
    names.record_preferred(SHAHNOZA_ID, "Shahnoza opa", db)
    assert staff_address.address_name_of(shahnoza) == "Shahnoza opa"
    assert staff_address.address_name_of({"key": "rayxona", "name": "Rayxona", "user_id": RAYXONA_ID}) == "Rayxonoy"


def test_refresh_from_client(tmp_path):
    db = str(tmp_path / "crm.db")

    class Client:
        async def get_entity(self, uid):
            if uid == RAYXONA_ID:
                return SimpleNamespace(first_name="RAYXONA ✨")
            raise ValueError("topilmadi")

    assert asyncio.run(names.refresh_from_client(Client(), db_path=db)) == 1
    assert names.read_names(db) == {RAYXONA_ID: "Rayxona"}


def test_remember_staff_names_skips_clients(tmp_path):
    db = str(tmp_path / "crm.db")
    assert names.remember_staff_names([(RAYXONA_ID, "Rayxon"), (123456, "Mijoz Ali")], db) == 1
    assert names.read_names(db) == {RAYXONA_ID: "Rayxon"}


class _Msg:
    def __init__(self, text, user_id, chat_type="private", reply_to_bot=False):
        self.text = text
        self.from_user = SimpleNamespace(id=user_id, is_bot=False)
        self.chat = SimpleNamespace(type=chat_type)
        self.reply_to_message = SimpleNamespace(from_user=SimpleNamespace(is_bot=True)) if reply_to_bot else None
        self.answers = []

    async def answer(self, text, **kw):
        self.answers.append(text)


def test_call_me_handler_saves_for_staff_only(tmp_path):
    db = str(tmp_path / "crm.db")
    staff = _Msg("Menga Rayxonoy deb murojaat qiling", RAYXONA_ID)
    assert asyncio.run(handlers_address.handle_call_me(staff, db_path=db)) is True
    assert names.read_preferred(db) == {RAYXONA_ID: "Rayxonoy"}
    assert "Rayxonoy" in staff.answers[0]

    stranger = _Msg("Menga Ali aka deb murojaat qiling", 123456)
    assert asyncio.run(handlers_address.handle_call_me(stranger, db_path=db)) is False
    group_not_for_bot = _Msg("menga Rayxon deb ayting", RAYXONA_ID, chat_type="supergroup")
    assert handlers_address.wants_call_me(group_not_for_bot) is False
    group_reply = _Msg("menga Rayxon deb ayting", RAYXONA_ID, chat_type="supergroup", reply_to_bot=True)
    assert handlers_address.wants_call_me(group_reply) is True


def test_mumtozmaxal_full_name_wins_over_telegram(tmp_path, monkeypatch):
    db = str(tmp_path / "crm.db")
    monkeypatch.setattr(staff_address, "_db_path", lambda: db)
    mumtoz_id = 8940413540
    names.record_names([(mumtoz_id, "Mumtozaxon 🌸")], db)
    member = SimpleNamespace(slug="mumtozmaxal", name="Mumtozmaxal", tg_user_id=mumtoz_id)
    assert staff_address.address_name_of(member) == "Mumtozmaxal"
    assert staff_address.address_name("mumtozmaxal", "Mumtozmaxal") == "Mumtozmaxal"
