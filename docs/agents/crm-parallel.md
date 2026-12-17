# Oisha CRM: amoCRM bilan parallel ishlash

2026-10-19. Owner so'rovi: 5 sotuvchi, avval amoCRM bilan birga ishlash,
keyin ichki CRMga bosqichma-bosqich o'tish. Bu hujjat production ishga
tushirilgani yoki migratsiya yakunlanganini tasdiqlamaydi.

## Birinchi versiya

- Web doska: `/api/crm/parallel/console`; mavjud `/crm` sahifasidan havola.
- amoCRM asosiy savdo manbasi. Bitimlar, kontaktlar, vazifalar, foydalanuvchilar
  va voronkalar mavjud DatabasePool orqali ichki bazaga ko'chiriladi.
- Nom va shu voronkadagi bosqichni o'zgartirish qo'llab-quvvatlanadi.
  Saqlash avval durable outbox'ga yoziladi; UI bu holatni tasdiq deb ko'rsatmaydi.
- Worker avval amoCRM holatini qayta o'qiydi, o'zgarish kiritadi, yana o'qib
  natijani tekshiradi. Oldingi holat o'zgargan bo'lsa conflict chiqaradi.
- Takroriy request UUID bir xil natijaga bog'lanadi; bir bitimda bir vaqtning
  o'zida bitta faol operatsiya. Bekor qilingan operatsiya claim qilinmaydi.
- PATCH natijasi noaniq bo'lsa avtomatik qayta yuborilmaydi. Keyingi tekshiruv
  faqat o'qiydi: qiymat mos bo'lsa applied, aks holda conflict.
- Qaydlar va status o'tishlari append-only audit triggerlariga yoziladi.
- Source ishlamasa eski nusxa va uning tekshiruv vaqti ko'rinadi.
  Nol qiymatlar unavailable o'rniga ishlatilmaydi.

## O'qish va sinxronlash

Worker har 60 soniyada ishlaydi; UI har 15 soniyada mavjud nusxani yangilaydi.
23:00–07:00 Toshkent vaqtida queued writeback yuborilmaydi; ichki o'qish va
noaniq natijani faqat o'qib tekshirish davom etadi. UI kechiktirish sababini ko'rsatadi.
Har entity turi alohida checkpointga ega. Bir siklda har turdan ko'pi bilan
20 × 250 yozuv olinadi; keyingi sahifa DB'da saqlanadi. Tugallanmagan yoki
xato bergan entity checkpointi oldinga surilmaydi.

O'zgarishlar `updated_at[from]` va `order[id]=asc` bilan olinadi. Yuqori
sana chegarasi berilmaydi: import paytida o'zgargan yozuv sahifalardan
yo'qolib qolmasligi kerak. Checkpoint — o'tish boshlangan vaqt; 120 soniyalik
overlap takrorlarni ID orqali upsert qiladi. Har 24 soatda eski yozuvlarni
ham qayta oladigan to'liq o'tish bor. Bu source'dagi har bir o'chirish
mahalliy nusxada aks etganining isboti emas.

AmoCRM account ID birinchi ulanishda bog'lanadi. Boshqa accountga o'tib
qolinsa import va writeback to'xtaydi. Account URL faqat source'dagi
tekshirilgan subdomaindan tuziladi.

## Xavfsizlik va rollar

- Eski API autentifikatsiyasi va RBAC qayta ishlatiladi.
- Owner/Admin: barcha bitimlar; seller: faqat «Sotuvchi» maydoni (field
  `SELLER_FIELD_ID`) uning enum qiymatiga teng bitimlar. Hamma sotuvchi bitta pullik
  amoCRM userʼda ishlagani uchun responsible_user_id ajratmaydi.
- Xarita sotuvchi paneli bilan bir xil: `OISHA_CRM_SELLER_ENUM_MAP_JSON`
  (`{"<Telegram ID>": <enum ID>}`). Xaritada boʻlmasa yoki enum takrorlansa 403.
- Sotuvchi sessiyasi faqat `/api/seller-panel` va `/api/crm/parallel` ostiga yetadi
  (`auth_service.SELLER_PATH_PREFIXES`). Eski sessiya (bitta prefiks) yana kirguncha
  faqat panelga yetadi.
- Browser mutatsiyalari Origin hamda X-Oisha-CRM headerini talab qiladi.
  Service bearer uchun Origin bo'lmasligi mumkin; autentifikatsiya baribir majburiy.
- API javoblari no-store. HTML CSP inline scriptni, tashqi scriptni va framingni bloklaydi.
  Mijoz matnlari DOMga textContent orqali chiqadi.
- Kontakt, task va lead JSON private DB'da saqlanadi; DB backup va access siyosati
  production chiqarishda amaldagi talablar bilan tekshirilishi kerak.

## Aktivlashtirish

Bu flaglar sir emas. Hech qanday token browserga chiqarilmaydi.
Mavjud serverning amoCRM runtime autentifikatsiyasi ishlatiladi; yangi token nusxasi yo'q.

1. Testdan o'tgan kodni mavjud API release jarayoni orqali joylash.
2. Avval `OISHA_CRM_PARALLEL_ENABLED=1`,
   `OISHA_CRM_PARALLEL_WRITEBACK=0` bilan faqat o'qishni yoqish.
3. Sotuvchilar xaritasi sotuvchi paneli bilan umumiy: `OISHA_CRM_SELLER_ENUM_MAP_JSON`.
   Yangi sozlama kerak emas.
4. API service'ni restart qilib `parallel_crm` router lifespan workerini tekshirish (logda
   `Parallel CRM worker started`). Oraliq: `OISHA_CRM_PARALLEL_INTERVAL_SEC` (default 900, eng kami 60).
   Faqat nusxani toʻxtatish kerak boʻlsa: `OISHA_CRM_PARALLEL_WORKER=0`.
   Lokal userbot ishga tushirilmaydi.
5. Source/ichki yozuvlar, kontakt aloqalari, vazifalar, voronkalarni solishtirish.
   UI'dagi loaded_total source jami degani emas; joriy nusxadagi mos yozuvlar soni.
6. Aniq belgilangan sintetik bitimda tekshiruv, so'ng
   `OISHA_CRM_PARALLEL_WRITEBACK=1` bilan editni yoqish.
7. Yangi sahifadan nom/bosqich o'zgartirib, source va outbox read-back'ni
   tekshirish. Aloqa uzilishi, parallel edit va restartni ham tekshirish.
8. Rollback: writeback flagini 0 qilish, service restart, sending/uncertain
   operatsiyalarni read-back qilish. Flag o'chishi avval yuborilgan PATCHni bekor qilmaydi.

## Hali ko'chirishdan oldin tugatiladigan ishlar

- Yangi bitim/kontakt yaratish, vazifa tahriri va izoh yozish bu versiyada yo'q.
  Bu amallar amoCRM orqali davom etadi; keyin source ID'li alohida oqimlar qo'shiladi.
- O'chirishlar mirror qilinmaydi. Source'da o'chirilgan tarixiy yozuv nusxada qolishi
  mumkin. Read-before-write 404'ni conflictga aylantiradi, lekin deletion feed/tombstones
  qo'shilmaguncha barcha o'chirishlar aks etdi deb bo'lmaydi.
- Qo'ng'iroq audiosi va to'liq chat tarixi bu versiyada ko'chirilmaydi.
  Instagram, Telegram/WhatsApp, telefon, Meta, sayt va CAPI mavjud amoCRM oqimida qoladi.
- amoCRM webhook (`/webhook/amocrm`) bitim, kontakt, kompaniya, vazifa yoki izoh
  haqida kelsa, `runtime.nudge()` worker'ni darhol uyg'otadi (15 daqiqani kutmaydi).
  Webhook mazmuni saqlanmaydi: u faqat "o'zgarish bor" degan signal, worker amoCRM'ni
  odatdagi checkpoint bilan o'qiydi. Hodisalar `OISHA_CRM_PARALLEL_WAKE_DELAY_SEC`
  (default 10, 1–120) ichida bitta tortishga birlashadi. Faqat amoCRM yuborayotgan
  hodisalar ishlaydi; yangi hodisa turi amoCRM sozlamasidan yoqiladi.
- `watch.check()` har worker aylanishidan keyin ishlaydi: nusxa
  `OISHA_CRM_PARALLEL_STALE_SEC` (default 3600, 900–86400) dan ko'p yangilanmasa
  (`ready`/`partial` holat bo'lmasa), egasiga (`CRM_MIRROR_REPORT_CHAT_ID` yoki `OWNER_ID`)
  bitta Telegram ogohlantirish, tiklanganda bitta xabar ketadi. 23:00–07:00 da kutadi.
  Jarayonning o'zi to'xtasa bu xabar ketmaydi: u holatni watchdog va kunlik hisobot ushlaydi.
- Izoh va qo'ng'iroqlar (`/api/v4/leads/notes`) va kompaniyalar (`/api/v4/companies`)
  ham nusxalanadi. Izohdan faqat matn, qo'ng'iroq davomiyligi va holati saqlanadi
  (`remote.safe_note`): yozuv havolasi, telefon va widget ma'lumoti tashlanadi.
  Kartada nusxadagi so'nggi 50 ta izoh ko'rsatiladi; birinchi to'liq tortishgacha
  (`checked_notes` yo'q) amoCRM'dan jonli o'qiladi.
  Sotuvchi uchun izohdan oldin bitim egasi amoCRM'da qayta tekshiriladi: bitim
  boshqa sotuvchiga o'tgan bo'lsa 404, amoCRM javob bermasa 503.
  Vazifalarda ochiqlar birinchi; 100 dan ortiq bo'lsa cheklov ko'rsatiladi.
- API'da remote atomic compare-and-swap yo'q. GET va PATCH orasida boshqa
  tizim tahrir kiritsa tor race qoladi. Shu sababli pul va murakkab
  custom field'larni writeback qilish ochilmagan.
- Kunlik rescan yangi copy yaratadi, lekin backup/restore testi o'rnini bosmaydi.
- Mustaqil CRMga o'tishdan oldin source jamlari, aloqalar, maxsus maydonlar,
  tarix/audio, integratsiyalar, seller access va restore tekshiruvi yakunlanadi.
  amoCRM shundan keyingina o'chiriladi.

API kontrakti: [amoCRM bitimlar API](https://www.amocrm.ru/developers/content/crm_platform/leads-api),
[vazifalar API](https://www.amocrm.ru/developers/content/crm_platform/tasks-api).

## CRM cutover checks (2026-12-18)

- Daily, weekly and period reports read the Oisha mirror when all six relevant
  checkpoints are at most 30 minutes old and sync is ready. Otherwise they use
  the existing amoCRM reader. Call counts use lead call notes in mirror mode.
- With parallel writeback on, phone and standalone creation persist intake
  before publishing. Existing active deals still follow the reuse policy.
  Identical verified submissions reuse the remote ID for five minutes.
  New intake is synchronous and separate from the quiet-hours edit queue.
- Investigate stale sending and uncertain intake with a private DB connection.
  Group by state and age first. Never replay an ambiguous POST. Check the
  remote deal and contact before resolving a specific fingerprint. Verified
  rows drop the payload. Unverified rows can contain personal information.
- The console supports one note or task per operation. Only user managers
  can assign an active amoCRM user. This does not change the Sotuvchi field.
  A failed activity readback requires manual review. No automatic second POST.
- Roll back the release to revert the report reader. Disabling writeback stops
  console edits and restores direct publishing in the existing lead clients.
