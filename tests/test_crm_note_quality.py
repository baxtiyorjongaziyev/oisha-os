import datetime
import pytest

from src.services.call_analytics.helpers import (
    _looks_like_stt_hallucination,
    is_unusable_analysis,
)
from src.services.proactive.stagnation import _process_stagnated_leads


def test_tibetan_garbage_rejected():
    assert _looks_like_stt_hallucination("[00:01] Menejer: ཀཁགངཅཆཇཉཏཐདན salom qalesiz")


def test_ai_refusal_rejected():
    assert is_unusable_analysis("Men professional transkripsiya mutaxassisi emasman, kechirasiz.")
    assert is_unusable_analysis("Mijoz va uning yozishmalari tahlili xatolik tufayli yakunlanmadi.")


def test_normal_uzbek_text_kept():
    text = "[00:05] Menejer: Assalomu alaykum, Jon Branding. Mijoz: Логотип нужен, narxi qancha? 🙂 oʻzbekcha ʼ"
    assert not _looks_like_stt_hallucination(text)
    assert not is_unusable_analysis(text)


class _Res:
    def to_payload(self):
        return {"ok": True}


class _Tool:
    def __init__(self):
        self.tasks = 0
        self.notes = 0

    async def create_followup_task(self, *a, **k):
        self.tasks += 1
        return _Res()

    async def add_lead_note(self, *a, **k):
        self.notes += 1
        return _Res()


class _DB:
    def __init__(self):
        self.claimed = set()

    async def claim_job_run(self, name, date):
        if (name, date) in self.claimed:
            return False
        self.claimed.add((name, date))
        return True


@pytest.mark.asyncio
async def test_stagnation_signal_once_per_week_and_no_note():
    tool, db = _Tool(), _DB()
    now = datetime.datetime(2026, 12, 7, 12, 0)
    leads = [{"id": 5, "updated_at": 0, "price": 0}]
    for _ in range(3):
        await _process_stagnated_leads(tool, leads, now, db)
    assert tool.tasks == 1
    assert tool.notes == 0
