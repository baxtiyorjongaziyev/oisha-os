"""Shahnozaga murojaat: "Shahnozabonu" (h bilan), x harfli shakl yozilmaydi."""
from pathlib import Path
from types import SimpleNamespace

from src.services.core.crm.staff_address import address_name, address_name_of

ROOT = Path(__file__).resolve().parents[1]


def test_address_name_by_slug_and_name():
    assert address_name("shahnoza") == "Shahnozabonu"
    assert address_name("Shahnoza Abdijabborova") == "Shahnozabonu"
    assert address_name("rayxona", "Rayxona") == "Rayxon"
    assert address_name("Rayxona Rahimova") == "Rayxon"
    assert address_name(None, "sotuvchisiz") == "sotuvchisiz"


def test_address_name_of_members():
    staff = SimpleNamespace(slug="shahnoza", name="Shahnoza Abdijabborova")
    assert address_name_of(staff) == "Shahnozabonu"
    assert address_name_of({"key": "shahnoza", "name": "Shahnoza"}) == "Shahnozabonu"
    assert address_name_of({"key": "rayxona", "name": "Rayxona"}) == "Rayxon"
    assert address_name_of(SimpleNamespace(slug="mumtozmaxal", name="Mumtozmaxal X")) == "Mumtozmaxal"
    assert address_name_of(None, "Hurmatli hamkasb") == "Hurmatli hamkasb"


def test_no_hard_x_spelling_in_sent_text_or_prompts():
    """Bosh harfli "Shax" + "noza" shakli kod va SOUL fayllarida boʻlmasin.

    Kichik harfli alias (kirgan matnni tanish uchun) ruxsat etiladi.
    """
    banned = "Shax" + "noza"
    hits = []
    for base in ("src", "deploy"):
        for path in (ROOT / base).rglob("*"):
            if path.suffix not in {".py", ".md", ".txt", ".json", ".js", ".html"} or not path.is_file():
                continue
            if banned in path.read_text(encoding="utf-8", errors="ignore"):
                hits.append(str(path.relative_to(ROOT)))
    assert hits == []


def test_no_short_mumtozmaxal_forms():
    """Mumtozmaxalga qisqartma ism ("...axon", "...xon") kod va SOUL fayllarida boʻlmasin."""
    banned = ("Mumtoz" + "axon", "Mumtoz" + "xon", "Mumtoz" + "oy")
    hits = []
    for base in ("src", "deploy"):
        for path in (ROOT / base).rglob("*"):
            if path.suffix not in {".py", ".md", ".txt", ".json", ".js", ".html"} or not path.is_file():
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            if any(b in text for b in banned):
                hits.append(str(path.relative_to(ROOT)))
    assert hits == []
