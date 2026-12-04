---
name: community-lead-sync
description: Telegram guruh va forum mavzularidagi (tanishtiruv/networking) a'zolar postlarini o'qish, sohalar bo'yicha saralash, Obsidian bazasiga kiritish va amoCRM ga dublikatsiz boyitib/yaratib sinxronlash.
---

# Community Lead Sync

Telegram networking guruhlari (masalan, "Tez Natija", tadbirkorlar klublari, mastermayndlar) forum mavzularidagi tanishtiruv postlarini tahlil qilish, ularni strukturaviy B2B bazaga aylantirish, Obsidian vault'ga saqlash hamda amoCRM ga qat'iy dublikatsiz (enrich/create) sinxronizatsiya qilish qo'llanmasi.

---

## 🎯 Qachon qo'llaniladi
- Telegram forum guruhidagi alohida mavzudan (masalan, `#topic_id` — "O'zini tanishtirish", "Networking", "Hamkorlar") ishtirokchilar ma'lumotlarini yig'ish kerak bo'lganda.
- Yig'ilgan tadbirkorlar va ularning bizneslarini sohalar kesimida Obsidian (Second Brain) ga tizimlashtirish kerak bo'lganda.
- Yig'ilgan kontaktlarni amoCRM bazasiga dublikat qilmasdan, mavjudlarini yangilab va yangilarini ochib kiritish talab qilinganda.

---

## 🛠 1-Qadam: Telegram Mavzusidan Xabarlarni Olish (Telethon)

1. **Topic ID va Chat ID ni aniqlash:**
   - Web Telegram havolasidan: `https://web.telegram.org/a/#-100XXXXXXXXXX_8`
   - Guruh Chat ID: `-100XXXXXXXXXX`
   - Mavzu Thread ID: `8` (forum superguruhlarida xabarlar `reply_to=8` orqali bog'lanadi).

2. **Telethon orqali barcha xabarlarni yuklab olish:**
   - Cheklov qo'ymang (`limit=None` yoki mavzudagi xabarlar sonidan katta limit, masalan `limit=500`).
   - Telethon kodi namunasi:
     ```python
     entity = await client.get_entity(chat_id)
     messages = await client.get_messages(entity, reply_to=topic_id, limit=500)
     ```
   - *Eslatma:* Telegram sessiya to'qnashuvidan qochish uchun `telegram-mcp` ulanishidan foydalaning. Prod `USERBOT_SESSION_STRING` bilan lokal ulanish taqiqlanadi (`AuthKeyDuplicatedError`).

---

## 🔍 2-Qadam: Parsing va Sohalar Bo'yicha Saralash

1. **Ma'lumotlarni tozalash va ajratish:**
   - Har bir postdan regex yordamida quyidagi maydonlar ajratiladi:
     - `F.I.O / Ism`: markdown (`**`, `__`), ortiqcha belgilar va username (`@...`) lardan tozalangan toza shaxs ismi.
     - `Kompaniya`: brend yoki korxona nomi.
     - `Faoliyat / Yo'nalish`: mahsulot yoki xizmat turi.
     - `Hudud`: shahar/viloyat.
     - `Lavozim`: asoschi, CEO, rahbar, sotuv bo'limi boshlig'i va h.k.
     - `Telefon`: toza raqamlar formatiga keltirish (`+998XXXXXXXXX`, `+992XXXXXXXXX`).
     - `Telegram profil`: `@username` yoki to'g'ridan-to'g'ri profil ssilkasi.
   - Owner va moderatorlarning namuna postlari qidiruvdan chiqarib tashlanadi.

2. **Sanoat va Yo'nalishlar Bo'yicha Guruhlash:**
   - **Ishlab chiqarish va Sanoat:** mebel, etiketka/tipografiya, qadoq, poyabzal, tikuvchilik, metall, plastmassa.
   - **Qurilish, Muhandislik va Ventilyatsiya:** ventilyatsiya, chiller, bino qurilishi, arxitektura, pardozlash.
   - **Ulgurji va Chakana Savdo:** avtozapchast, shina, elektrotovarlar, asboblar, supermarketlar, idish-tovoq.
   - **HoReCa va Oziq-ovqat:** restoran, qandolat, go'sht, oshxona, yarim tayyor mahsulotlar.
   - **Zargarlik va Qimmatbaho Buyumlar:** oltin, kumush taqinchoqlar, qadoqlash.
   - **Xizmatlar, B2B Konsalting, IT va Ta'lim:** konsalting, buxgalteriya, yuridik, o'quv markazlari, ERP/IT.
   - **Tibbiyot, Farmatsevtika va Go'zallik:** optika, tibbiy buyumlar, kosmetologiya klinikalari.

---

## 🧠 3-Qadam: Obsidian (Second Brain) ga Bazani Kiritish

1. **Nota joylashuvi:** `20-Areas/<Guruh_Nomi>_Ishtirokchilar_Bazasi.md` (yoki `30-Resources/`).
2. **Strukturasi:**
   - YAML Frontmatter: `title`, `tags` (`b2b-baza`, `networking`, `leads`), `created`, `total_participants`, `source`.
   - Sarlavha va umumiy statistika (sohalar bo'yicha sonlar).
   - To'liq markdown jadvali:
     `| № | Ism / Familiya | Kompaniya | Faoliyat / Yo'nalish | Hudud | Lavozim | Telefon / Telegram |`
3. **Muvofiqlashtirish:**
   - `brain_write` orqali saqlanadi.
   - `brain_log(action="...", detail="...")` orqali qayd qilinadi.

---

## ⚡️ 4-Qadam: amoCRM ga Dublikatsiz Sinxronizatsiya (Zero-Duplicate)

amoCRM da kontaktlarni qayta-qayta ochib, axlat (spam) yaratmaslik uchun quyidagi qat'iy tekshiruv va sinxronizatsiya zanjiriga amal qilinadi:

> amoCRM ga ommaviy yozishdan oldin yaratiladigan va yangilanadigan kontaktlar soni egasiga ko'rsatiladi va ruxsat olinadi.

1. **1-Bosqich: Qidiruv (Deduplication Check)**
   - Telefon raqamining oxirgi 9 ta raqami bo'yicha qidiriladi:
     `GET /api/v4/contacts?query={phone[-9:]}`
2. **2-Bosqich: Agar kontakt mavjud bo'lsa (Enrich / Update)**
   - **Hech qachon yangi kontakt ochilmaydi!**
   - Agar mavjud kontakt nomi `Автоконтакт +998...` yoki shunchaki telefon raqam bo'lsa — uning ismi haqiqiy ismga yangilanadi (`PATCH /api/v4/contacts/{id}`).
   - Agar lavozimi ko'rsatilgan bo'lsa, `POSITION` maydoniga (Field ID: `1032905`) yoziladi.
   - Kontakt kartochkasi ichiga boyitilgan eslatma (`POST /api/v4/contacts/{id}/notes`) qo'shiladi:
     ```text
     🎓 [GURUH NOMI] — Tanishtiruv ma'lumotlari:
     👤 Ism: [Ism]
     🏢 Kompaniya: [Kompaniya]
     🛠 Faoliyat: [Faoliyat turi]
     📍 Hudud: [Hudud]
     💼 Lavozim: [Lavozim]
     📱 Telefon: [Telefon]
     ✈️ Telegram: [Telegram]
     ```
3. **3-Bosqich: Agar kontakt mavjud bo'lmasa (Create)**
   - Yangi kontakt yaratiladi (`POST /api/v4/contacts`):
     - `name`: Toza ism
     - `custom_fields_values`:
       - `PHONE` (Field ID: `1032907`, enum: `MOB`)
       - `POSITION` (Field ID: `1032905`)
   - Yangi ochilgan kontaktga ham to'liq tanishtiruv eslatmasi (note) biriktiriladi.

---

## 🚀 5-Qadam: Tezlik, Barqarorlik va Xatoliklarni Bartaraf Etish

Katta bazalarda (100+ ta kontakt) tizim sekinlashmasligi va xatoga tushmasligi uchun quyidagi texnik talablar shart:

1. **Persistent Session (Connection Pooling):**
   - Har bir so'rov uchun noldan SSL handshake ochmaslik uchun `requests.Session()` yoki `aiohttp.ClientSession` ishlatiladi. Bu tezlikni 5–10 baravarga oshiradi.
2. **Parallelizm va Rate Limiting:**
   - amoCRM API da sekundiga maksimal 7 ta so'rov chegarasi bor.
   - `ThreadPoolExecutor(max_workers=3)` va so'rovlar oralig'ida `0.1s - 0.3s` pauza bilan ishlash optimal hisoblanadi (429 xatosi tushmaydi).
3. **Retry Pass (Ikkinchi Qayta Urinish Aylanishi):**
   - Tarmoq yoki amoCRM tomonidagi vaqtinchalik uzilishlar (read timeout, socket drop) sabab xato bergan kontaktlar ro'yxati yig'iladi.
   - Asosiy aylanish tugagach, faqat o'sha xato bergan kam sonli kontaktlar 1 tadan ketma-ket qayta sinxronizatsiya qilinadi.
4. **Python Process Clean Exit:**
   - Turso DB yoki fon ulanishlari ochiq qolib, terminalda jarayon osilib qolmasligi uchun skript yakunida majburiy `os._exit(0)` chaqiriladi.
