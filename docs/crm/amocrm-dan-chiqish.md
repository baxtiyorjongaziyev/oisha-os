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

2026-12-09 da topilgan kamchilik: `parallel/runtime.py` dagi davriy `worker()` hech qayerda
ishga tushirilmaydi (`api_server/core.py` lifespan uni chaqirmaydi). Nusxa faqat
`POST /api/crm/parallel/sync` bosilganda yangilanadi.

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
| 2 | Davriy `worker()` ni API lifespan ga ulash (`OISHA_CRM_PARALLEL_WORKER=1`, har `OISHA_CRM_PARALLEL_INTERVAL_SEC`, default 900 s) | PR |
| 3 | Farq hisobotini har kuni Telegramʼga yuborish | — |
| 4 | amoCRM webhook → nusxani darhol yangilash | — |
| 5 | Izohlar (notes) va qoʻngʻiroqlarni nusxalash | — |
| 6 | Kompaniyalar va maxsus maydonlar roʻyxati | — |
| 7 | amoCRMʼda oʻchirilgan yozuvlarni nusxada belgilash (hozir `ortiqcha` boʻlib qoladi) | — |
| 8 | Twenty va native engine ni oʻchirish (kod tozalash) | — |

Farq hisoboti hozir faqat nusxalanadigan 5 turni tekshiradi (voronka, xodim, bitim,
kontakt, vazifa). Har yangi tur (izoh, kompaniya, maxsus maydon...) nusxaga qoʻshilgan
PRʼda hisobotga ham qoʻshiladi.

## Ishga tushirish

```bash
python scripts/crm_mirror_reconcile.py          # oʻzbekcha qisqa hisobot
python scripts/crm_mirror_reconcile.py --json   # toʻliq, namunaviy ID lar bilan
```

Faqat oʻqiydi (jadval ham yaratmaydi). Nusxa boshqa amoCRM hisobidan boʻlsa solishtirmaydi. `yoʻq` — amoCRMʼda bor, nusxada yoʻq; `eski` — nusxa orqada;
`ortiqcha` — nusxada bor, amoCRMʼda yoʻq (oʻchirilgan). amoCRM toʻliq oʻqilmasa natija
hech qachon "farq yoʻq" deb chiqmaydi.
