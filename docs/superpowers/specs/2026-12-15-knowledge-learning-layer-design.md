# Oisha doimiy oʻrganish qatlami (Knowledge Layer) — dizayn

Sana: 2026-12-15. Holat: ega tasdiqlagan ("Ha, qur").
Boʻlimlar (egadan): HR, marketing, moliya, sotuv, ishlab chiqarish, sifat nazorati, IT, huquq, maʼmuriyat — har faktda `domain` maydoni; moliya va HR doim `secret`.

## Maqsad
Oisha egani, biznesni, mijozlarni, jamoani, loyihalarni va moliyani manbalardan
(amoCRM, Airtable, Telegram guruhlari, brain vault, Instagram) muntazam oʻrganib,
manbasi koʻrsatilgan tuzilgan bilim bazasini yangilab borsin. Bu finetuning emas:
LLM fakt chiqaradi, xotira qatlami saqlaydi va qaytaradi.

## Maqsad emas / anti-maqsad
- Model qayta oʻqitilmaydi.
- Shaxsiy DMlar oʻqilmaydi; parol/token saqlanmaydi.
- Taxmin fakt sifatida saqlanmaydi; manbasiz fakt yoʻq.
- Anti-maqsad: maxfiy (moliya, shaxsiy) fakt jamoaga yoki mijozga sizib chiqishi.

## Yoʻllar
- A: `oisha_memory` ga ustun qoʻshish — arzon, lekin sxema chalkash. Rad.
- B: yangi `src/services/core/knowledge/` paketi (fakt + dalil + holat). **Tanlandi.**
- C: faqat Obsidian vault — retrieval/ziddiyat qiyin; keyin eksport qatlami boʻladi.

## Model
`knowledge_facts`: entity_type (owner|client|lead|team|project|product|finance|business),
entity_id, entity_name, fact_key, fact_value, confidence (0–1), sensitivity
(public|internal|secret), status (new|confirmed|conflict|stale), source, source_ref,
times_seen, first_seen_at, last_seen_at.
`knowledge_cursors`: source → oxirgi ingest vaqti (inkremental).

Qoidalar:
- Bir xil (entity_id, fact_key, value) qayta kelsa: times_seen++, confidence oshadi, 2+ marta → confirmed.
- Qiymat farq qilsa: yangi yozuv `conflict`, eski yozuv ham `conflict` — egaga koʻrib chiqish.
- finance va team faktlari kamida `secret`; maxfiy pattern (parol, token, karta) — rad etiladi.
- Retrieval: `get_entity_context(entity_id, viewer)` — conflict/stale emas, ishonch boʻyicha,
  `secret` faqat owner uchun.

## 1-bosqich (shu PR)
Store + extractor (free_ai_router, JSON) + redaction + amoCRM ulagich (oxirgi oʻzgargan
leadlar + notelar, faqat oʻqish) + `run_amocrm_ingest` (cron ulash keyingi bosqichda).
Shadow rejim: faktlar Oisha javoblariga hali qoʻshilmaydi; `KNOWLEDGE_INGEST_ENABLED=0` default.

## Keyingi bosqichlar
2 Airtable moliya, 3 Telegram guruhlar + vault, 4 Instagram, 5 promptga ulash + kunlik
koʻrib chiqish digesti, cron (scheduler) ulash.

## Quruvchiga qoldirilgan
Prompt matni, ishonch oshish formulasi (min(1, c+0.1)), lead → matn formati.
