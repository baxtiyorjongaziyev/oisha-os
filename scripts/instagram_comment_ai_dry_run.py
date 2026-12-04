"""Haqiqiy izohlarga AI nima javob berishini koʻrsatadi. Hech narsa yubormaydi va saqlamaydi.

    python scripts/instagram_comment_ai_dry_run.py --limit 15
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from src.services.core.instagram import comment_brain as brain  # noqa: E402
from src.services.core.instagram.backfill import _fetch_media_comments  # noqa: E402
from src.services.core.instagram.graph_client import InstagramGraphClient  # noqa: E402
from src.services.core.instagram.lead_dialog import extract_phone  # noqa: E402
from src.services.core.instagram.reel_campaigns import _words, campaign_for_permalink, plan_reply, with_facts  # noqa: E402
from src.services.core.instagram.reel_transcripts import reel_context  # noqa: E402

_DM_SAMPLES = (
    "Hali oʻylayapman, qahvaxona ochmoqchiman",
    "Narxi qancha boʻladi?",
    "Rossiyada ham himoya qiladimi?",
    "Nomi bor, tekshirib berasizmi?",
)


class MemoryState:
    """Bazaga yozmaslik uchun: transkript faqat shu ishga tushirishda saqlanadi."""

    def __init__(self) -> None:
        self.state: dict = {}

    async def get_state(self, key, default=None):
        return self.state.get(key, default)

    async def set_state(self, key, value) -> None:
        self.state[key] = value


async def _run(limit: int) -> None:
    client, db = InstagramGraphClient(), MemoryState()
    media_res = await asyncio.to_thread(client.list_media, limit=25)
    if not media_res.get("ok"):
        print("Media oʻqilmadi:", media_res.get("error"))
        return
    shown, seen, context = 0, set(), ""
    for media in media_res.get("data", []):
        campaign = campaign_for_permalink(media.get("permalink"))
        caption = with_facts(campaign, media.get("caption") or "")
        for comment in await asyncio.to_thread(_fetch_media_comments, media["id"], client.access_token):
            text = " ".join((comment.get("text") or "").split())
            own = str((comment.get("from") or {}).get("id") or "") == str(client.instagram_account_id)
            if own or not text or text.lower() in seen or shown >= limit:
                continue
            seen.add(text.lower())
            shown += 1
            context = await reel_context(media["id"], caption, client.access_token, db)
            plan = plan_reply(campaign, text) if campaign else None
            decision = brain.Decision("lead (qoida)", plan[1], plan[0]) if plan and plan[0] and len(_words(text)) == 1 else (
                await brain.decide_comment(text, context)
            )
            print(f"\n{shown}. Izoh: {text[:200]}\n   Nutq matni bor: {'Videodagi nutq' in context}")
            print("   AI ISHLAMADI" if decision is None else
                  f"   Tur: {decision.kind}\n   Ochiq: {decision.public or '-'}\n   DM: {decision.dm or '-'}")
    print("\n=== DM namunalari (oʻylab topilgan mijoz xabarlari) ===")
    for text in _DM_SAMPLES:
        history = [{"kim": "men", "matn": brain.OPENER}, {"kim": "mijoz", "matn": text}]
        print(f"\nMijoz: {text}\nAmal: {await brain.decide_dm(history, context, False)}")
    print("\nTelefon ajratish:", extract_phone("90 123 45 67"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=15)
    asyncio.run(_run(parser.parse_args().limit))
