# WhatsApp → amoCRM: bepul ulash (Meta Cloud API)

Pullik integratorlarsiz (Radist.Online va h.k.). Kod tayyor: `src/services/core/crm/wa_amo_bridge/`,
webhook `src/api/routes/whatsapp_routes.py` (PR #1311, #1313).

## Qanday ishlaydi
- Mijoz WhatsApp'da yozadi → Meta webhook → Oisha → amoCRM "Chatlar"ga tushadi (Telegram koʻprigi ishlatadigan amoJo kanali orqali). amoCRM kontakt va "Incoming leads" lidini oʻzi yaratadi.
- Menejer amoCRM chatida javob yozadi → Oisha rasmiy Cloud API orqali WhatsApp'ga yuboradi.
- Oisha oʻzi avtomatik javob **yozmaydi**: har javobni menejer yuboradi.

## Narx
- Mijoz yozgandan keyin 24 soat ichida javob berish (service xabar) — **bepul**.
- 24 soat oʻtgach yoki mijozga birinchi boʻlib yozish faqat tasdiqlangan **shablon** bilan boʻladi va **pullik** (Meta har xabar uchun oladi, karta ulash kerak). Oyna yopiq boʻlsa amoCRMda xato chiqadi: "24 soatlik oyna yopilgan".

## Muhim
- `+998336450097` raqami Cloud API'ga ulangach oddiy WhatsApp / WhatsApp Business ilovasida **ishlamay qoladi**. Kerakli yozishmalarni oldindan saqlab qoʻying, ilovadagi akkauntni oʻchiring.
- Raqam SMS yoki qoʻngʻiroq qabul qila olishi kerak.

## Egasi bajaradigan qadamlar
1. **WhatsApp akkaunti (WABA).** business.facebook.com → JON Branding portfoliosi → Sozlamalar → Hisoblar → WhatsApp hisoblari → Qoʻshish. Displey nomi: brend nomi (Meta tasdiqlaydi).
2. **Raqam.** WhatsApp Manager → Telefon raqamlari → Raqam qoʻshish → `+998336450097` → SMS kodni **oʻzingiz** kiriting. Tasdiqlangach raqam yonidagi **Phone number ID** ni yozib oling.
3. **Meta app.** developers.facebook.com → Instagram uchun ishlatilayotgan app (META_APP_SECRET shu appniki) → "Add product" → WhatsApp → yuqoridagi WABA ni tanlang.
4. **Doimiy token.** Biznes sozlamalari → Foydalanuvchilar → Tizim foydalanuvchilari → (Admin) system user → "Aktivlarni tayinlash": app + WhatsApp hisobi (Full control) → "Token yaratish": muddat **Never**, ruxsatlar `whatsapp_business_messaging`, `whatsapp_business_management`. Tokenni chatga yoki repoga yozmang.
5. **Webhook.** App → WhatsApp → Configuration → Webhook:
   - Callback URL: `https://oisha.jonbranding.uz/api/whatsapp/webhook`
   - Verify token: serverdagi `WHATSAPP_VERIFY_TOKEN` (boʻsh boʻlsa `META_VERIFY_TOKEN`)
   - Webhook fields → `messages` ga obuna boʻling.
   Eslatma: avval 6-qadamni bajaring, aks holda tekshiruv oʻtmaydi. `oisha.jonbranding.uz` hali Hetzner'ga yoʻnaltirilmagan boʻlsa (DNS), webhook ishlamaydi.
6. **Server (Hetzner, `/opt/oisha/.env` yoki prod env fayli):**
   ```
   WA_AMO_BRIDGE_ENABLED=1
   WHATSAPP_PHONE_NUMBER_ID=<2-qadamdagi ID>
   WHATSAPP_ACCESS_TOKEN=<4-qadamdagi token>
   WHATSAPP_VERIFY_TOKEN=<oʻzingiz tanlagan tasodifiy satr>
   ```
   `META_APP_SECRET` allaqachon bor boʻlishi kerak (imzo tekshiruvi usiz hamma soʻrovni rad etadi). Telegram koʻprigi oʻchiq boʻlsa `AMOCRM_AMOJO_ID` ham kerak. Keyin `sudo systemctl restart oisha`.
7. **Sinov.** Boshqa telefondan raqamga yozing → amoCRM "Chatlar"da paydo boʻlishi kerak → amoCRMdan javob yozing → WhatsApp'ga kelishi kerak.

## Agent qila oladigan qism
5–7-qadamlarni (env, restart, sinov loglari) egasi token va ID ni serverga qoʻygach Claude tekshirib bera oladi. 1–4-qadamlar (akkaunt, SMS kod, token) faqat egada.
