# JonBranding · Vazifa berish va nazorat qilish reglamenti

Ichki ishlar uchun. Har bir vazifada bitta ijrochi va natijani qabul qiladigan bitta rahbar bor. Oisha qayd yuritadi. Rahbar talabni tushuntiradi, toʻsiqlarni olib tashlaydi va natijani tekshiradi. Vaqt Toshkent boʻyicha.

## Oisha bilan shaxsiy chatda

1. **Rahbar** /vazifa orqali jamoa kalitlarini koʻradi. Maqsad va kerakli natijani, resurs yoki havolani, muddatni va tekshiriladigan mezonni yozadi. Uzun brifni kirishi cheklangan havolada beradi. Katta ishni alohida topshiriladigan qismlarga ajratadi.
2. **Ijrochi** xabarni olganini `/v ID ol` bilan bildiradi. Tushunmagan joyini `/v ID savol ...` orqali soʻraydi. Rahbar `/v ID izoh ...` bilan javob beradi.
3. **Ijrochi** `/v ID tushundim ...` bilan qanday natija chiqarishini, mezon va rejasini oʻz soʻzlari bilan yozadi. Rahbar farqni koʻrsa shu yerda aniqlik kiritadi. Muddat va resurs yetarli boʻlsa ijrochi `/v ID roziman` deb majburiyat oladi. Ulgurmasa sabab va yangi muddatni taklif qiladi. Faqat rahbar `/v ID muddat YYYY-MM-DD HH:MM` bilan muddatni oʻzgartiradi. Kelishuv takrorlanadi.
4. **Ijrochi** `/v ID boshladim ...` bilan birinchi amaliy qadamni yozadi. Ish toʻxtasa kutmay `/v ID tosiq ...` orqali sababni, muddatga taʼsirini va kimdan nima kerakligini bildiradi. Yechilgach `boshladim` bilan davom etadi.
5. **Ijrochi** `/v ID topshirdim ...` orqali natija havolasi yoki tekshirish mumkin boʻlgan dalilni beradi. **Rahbar** faylni ochadi va har bir mezonni tekshiradi. Kamchilikni `/v ID qaytar ...` bilan aniq yozadi yoki `/v ID qabul ...` bilan tekshiruv xulosasini qayd etib yopadi. Qaytarilganda tushunishdan boshlab qayta kelishiladi. Bot dalil mazmunini tekshirmaydi.
6. **Rahbar** yangi usul jamoada ishlayotganini keyingi ishda tekshiradi. Masalan, yangi shablon keyingi mijoz taqdimotida ishlatilganini koʻradi. Zarur boʻlsa buning uchun alohida vazifa beradi va ijrochidan nima qulay yoki qiyin boʻlganini soʻraydi.

## Nazorat

Ish boshida va yakunida /nazorat ni oching. /v ID kartada oxirgi toʻrtta qaydni koʻrsatadi. ⚠️ muddati oʻtgan ishni bildiradi. Avval topshiriq yetib borganini, tushunilganini, ustuvorlik va resursni tekshiring. Tekshiruv rahbarda qolgan boʻlsa, kechikishni ijrochiga yuklamang.

Oisha dushanba–shanba 09:00–19:00 da har 10 daqiqada tekshiradi. Ishda bosqichidan boshqa ochiq bosqich ikki soat oʻzgarmasa yoki muddat tugasa, rahbarga eslatadi. Savol, toʻsiq va tekshiruvdan boshqa holatlarda ijrochiga ham eslatadi. Har bir oʻzgarmagan holatga kuniga bir urinish. Ikki soat oddiy taqvim vaqti. Yetkazish tasdiqlanmasa, rahbar aloqani tekshiradi. Ijrochi botni ochib /start va /nazorat orqali vazifani topadi. Xabar yuborilishi oʻqilganini isbotlamaydi.

## Shartli misol

Kalit va ID oʻrniga botdagi qiymatlarni qoʻying. Har qator alohida xabar.

```text
/vazifa dizayner | 2027-01-15 16:00 | Uchrashuv uchun logotip taqdimoti | PDF ochiladi, oq va qora fonda misollar bor
/v 17 ol
/v 17 tushundim Logotipni ikki fonda koʻrsataman, PDFni ochib tekshiraman
/v 17 roziman
/v 17 boshladim Oq fondagi sahifani tayyorladim
/v 17 topshirdim Loyiha papkasida Logo-v2.pdf, 2 va 3-betlar
/v 17 qabul PDF ochildi, ikkala fonda ham belgi aniq
```

Ushbu tartib /vazifa orqali berilgan ishlar uchun. Mavjud CRM vazifalari va oddiy yozishmalar avtomatik koʻchirilmaydi.

## Tasdiqsiz ichki topshiriqlar

Codex Oisha botining 8343217526 raqamli chatiga /vazifa, /nazorat va /v ID buyruqlarini qoʻshimcha tugmasiz yuboradi. Egaga xabarnoma boradi. Masʼulni faol roʻyxatdan tanlang. Avval ochiq vazifalarni tekshiring. Yuborgach karta raqami va yetkazish holatini tekshiring. Boshqa chatlar va buyruqlar uchun mavjud ruxsatlar saqlanadi.

Mashq uchun natija matnini SINOV-7 va boʻsh joy bilan boshlang. Mezon aynan quyidagicha yoziladi.

Kartadagi muddatni YYYY-MM-DD HH:MM shaklida yozing

Ijrochi bosqichlardan oʻtib, topshirdim buyrugʻida joriy muddatni toʻgʻri qaytarsa, Oisha avto-qabulni alohida qayd etadi. Xato javobda ish ochiq qoladi. Oddiy ish natijasini rahbar tekshiradi.
