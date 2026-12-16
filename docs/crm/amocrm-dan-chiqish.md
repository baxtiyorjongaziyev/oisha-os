# amoCRM dan chiqish: Oisha CRM rejasi

Holat: 2026-12-09, egasi (Baxtiyorjon) tasdiqlagan. Maqsad: Oisha ichida oʻz CRM ni
har kuni kichik qism bilan qurish. Avval amoCRM bilan ikki tomonlama sinxron ishlaydi,
keyin amoCRM butunlay oʻchiriladi.

## Asos: `src/services/core/crm/parallel/` (PR #923)

Repoda oldin 3 ta urinish boʻlgan. Asos qilib faqat bittasi olinadi:

| Urinish | Joyi | Qaror |
|---|---|---|
| amoCRM nusxasi | `crm/parallel/` — Turso, `db_pool`, outbox + revision tekshiruvi, audit, panel `/api/crm/parallel/console` | **Asos** |
| Twenty CRM | `crm/twenty/` — Contabo serverida edi, Contabo oʻchirilgan | Toʻxtatiladi |
| "Native engine" | `crm/engine/` — alohida `data/oisha_crm.db`, amoCRM bilan bogʻlanmagan, `db_pool` ishlatmaydi | Toʻxtatiladi (foydali qismlari koʻchiriladi) |

Tuzatish (2026-12-15): `worker()` aslida `parallel_crm` routeri lifespanʼi orqali ishga tushadi
(FastAPI router lifespanʼini app lifespanʼiga qoʻshadi), lekin flagsiz va har 60 s edi. Endi u
`OISHA_CRM_PARALLEL_WORKER` flagi va `OISHA_CRM_PARALLEL_INTERVAL_SEC` oraligʻiga boʻysunadi.

## Bosqichlar

Har bosqich oxirida `scripts/crm_mirror_reconcile.py` farqi 0 boʻlmaguncha keyingisiga oʻtilmaydi.

1. **Toʻliq nusxa (1–2 hafta).** amoCRM → Oisha: voronkalar, bosqichlar, 21 maxsus maydon,
   izohlar, qoʻngʻiroqlar, kompaniyalar. amoCRM webhook kelganda nusxa darhol yangilanadi.
   Har kuni Telegramʼga farq hisoboti.
2. **Hisobotlar Oishaʼdan oʻqiydi.** Sotuv hisobotlari, botlar amoCRM API oʻrniga nusxadan.
3. **Ikki tomonlama sinxron.** Oishaʼda bosqich, masʼul, vazifa, izoh oʻzgarsa → amoCRMʼga
   (outbox, revision tekshiruvi, tinch soatlarda yuborilmaydi).
4. **Yangi lidlar avval Oishaʼga.** Sayt, Instagram, tayyor lid → Oisha → amoCRMʼga nusxa.
5. **Sotuvchilar Oisha panelida.** amoCRM 2–4 hafta zaxira.
6. **amoCRM oʻchiriladi.** Oldin toʻliq eksport va arxiv.

## Kunlik qismlar (1-bosqich)

| # | Qism | Holat |
|---|---|---|
| 1 | Shu reja + farq hisoboti (`crm/parallel/reconcile.py`, `scripts/crm_mirror_reconcile.py`) | PR |
| 2 | Davriy `worker()`: yagona ishga tushish joyi `parallel_crm` routeri lifespanʼi; `OISHA_CRM_PARALLEL_ENABLED=1` boʻlsa ishlaydi, `OISHA_CRM_PARALLEL_WORKER=0` oʻchiradi, oraliq `OISHA_CRM_PARALLEL_INTERVAL_SEC` (default 900 s) | PR |
| 3 | Farq hisobotini har kuni Telegramʼga yuborish (`scripts/crm_mirror_daily_report.py`, 08:30 Toshkent) | PR |
| 4 | amoCRM webhook → nusxani darhol yangilash: mavjud `/webhook/amocrm` bitim, kontakt, kompaniya, vazifa yoki izoh hodisasi kelganda `runtime.nudge()` worker’ni uyg‘otadi; hodisalar `OISHA_CRM_PARALLEL_WAKE_DELAY_SEC` (default 10 s) ichida bitta tortishga birlashadi. Payload saqlanmaydi, worker amoCRM’dan o‘zi o‘qiydi | PR |
| 5 | Izohlar (notes), qoʻngʻiroqlar va kompaniyalarni nusxalash; kartada nusxadan koʻrsatish. Yozuv havolasi va telefon saqlanmaydi | PR |
| 6 | Maxsus maydonlar bitim kartasida (`crm/parallel/fields.py`): amoCRM maydon nomini qiymat bilan birga yuboradi, nusxa toʻliq payloadni saqlaydi. Reklama izlari (UTM, Meta ID) alohida. Taxtada "Sotuvchi" qiymati koʻrinadi. Kompaniyalar keyinroq | PR |
| 6a | Sotuvchi CRM konsolida faqat oʻz bitimlarini koʻradi («Sotuvchi» maydoni, `OISHA_CRM_SELLER_ENUM_MAP_JSON`); sotuvchi panelidan «Mijozlarim (CRM)» havolasi | PR |
| 7 | amoCRMʼda oʻchirilgan yozuvlarni nusxada belgilash: toʻliq qayta oʻqish tugaganda amoCRM qaytarmagan bitim, kontakt, kompaniya, vazifa va izoh `is_deleted` deb belgilanadi (oʻchirilmaydi, qaytsa belgi olinadi). 5% dan koʻp yoʻqolsa skanga ishonilmaydi, hech narsa belgilanmaydi (`deleted_<tur>` meta) | PR |
| 8 | Twenty va native engine ni oʻchirish (kod tozalash) | — |

Farq hisoboti nusxalanadigan 7 turni tekshiradi (voronka, xodim, bitim, kontakt,
vazifa, kompaniya, izoh va qoʻngʻiroq). Har yangi tur nusxaga qoʻshilgan PRʼda
hisobotga ham qoʻshiladi.

## Ishga tushirish

```bash
python scripts/crm_mirror_reconcile.py          # oʻzbekcha qisqa hisobot
python scripts/crm_mirror_reconcile.py --json   # toʻliq, namunaviy ID lar bilan
```

Faqat oʻqiydi (jadval ham yaratmaydi). Nusxa boshqa amoCRM hisobidan boʻlsa solishtirmaydi. `yoʻq` — amoCRMʼda bor, nusxada yoʻq; `eski` — nusxa orqada;
`ortiqcha` — nusxada bor, amoCRMʼda yoʻq (oʻchirilgan). amoCRM toʻliq oʻqilmasa natija
hech qachon "farq yoʻq" deb chiqmaydi.
