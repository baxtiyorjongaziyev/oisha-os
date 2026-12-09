# Target lidlar bilan qo'ng'iroqlar tahlili (2026-09-13 → 2026-12-09)

Tayyorladi: Claude (Opus), 2026-12-09. Faqat o'qish: amoCRM'ga hech narsa yozilmadi.

## Manba va usul

- **Target qachon yoqilgan:** amoCRM'dagi eng birinchi target lidlar 2026-09-13 da tushgan
  (reklama tegi `reklama: brendingizni himoyasiz qoldirmang! ... 2026-09-12`). Bitta lid 2026-07-19 da
  ochilgan, keyin `Target` tegi qo'yilgan, shuning uchun hisobga olinmadi.
- **Target lid deb hisoblandi:** `Lead manbasi = Target` YOKI `Target` tegi YOKI `Meta Lead ID` to'ldirilgan
  YOKI `[ARXIV] Target LEADs` (11295630) voronkasi. Jami **844 lid**.
- **Sotuvchi:** lidning `Sotuvchi` maydoni yoki tegi (Shahnoza / Rayxon / Mumtozmaxal / Baxtiyorjon).
  Hammasi bitta amoCRM user ostida, shuning uchun qo'ng'iroqni amalda boshqa odam qilgan bo'lishi mumkin
  (masalan, Mumtozmaxal lidida "Farangiz" ismli menejer gaplashgan).
- **Qo'ng'iroqlar:** kontakt + lid kartasidagi `call_in`/`call_out` notalari (2 882 ta).
- **Transkript va baho:** mavjud `call_analyses` jadvali (Turso), CallAnalyzer pipeline'i (Gemini STT) yozgan.
  Target lidlar bo'yicha 799 tahlil, 795 tasida transkript bor. Yangi transkripsiya qilinmadi.
- **Birinchi javob tezligi:** lid yaratilgan vaqtdan birinchi qo'ng'iroq notasigacha.
  Ogohlantirish: 13-sentabr 08:07 dagi lidlar ommaviy import qilingan, ularda bu raqam noaniq.
- **Rubrika balli (0-100):** faqat `Mijoz` toifasidagi suhbatlar. 65 ta transkript buzuq chiqqan
  (STT shovqin, ball 0), ular o'rtachani biroz pastga tortadi.
- **Kalit so'z ko'rsatkichlari:** 45 soniyadan uzun mijoz suhbatlarida transkriptda so'z bor-yo'qligi.
  Bu taxminiy signal, qo'lda baholash emas.

## Umumiy jadval

| | Shahnoza | Rayxona | Mumtozmaxal | Baxtiyorjon | Sotuvchisiz |
|---|---|---|---|---|---|
| Target lid | 62 | 244 | 158 | 1 | 375 |
| Qo'ng'iroq qilingan lid | 57 (92%) | 241 (99%) | 152 (96%) | 1 | 183 (49%) |
| 20 s+ gaplashilgan lid | 48 | 207 | 127 | 1 | 135 |
| Jami qo'ng'iroq / shundan chiquvchi | 285 / 248 | 1 072 / 981 | 696 / 654 | 5 / 4 | 596 / 500 |
| Birinchi qo'ng'iroq, mediana | 15,9 soat | 14,0 soat | 13,2 soat | 0 | 40,9 soat |
| 15 daqiqa ichida | 8 | 32 | 26 | 1 | 11 |
| 1 soat ichida | 16 | 57 | 45 | 1 | 28 |
| 24 soat ichida | 33 | 144 | 93 | 1 | 78 |
| Tahlil qilingan mijoz suhbati | 107 | 366 | 165 | 2 | 98 |
| O'rtacha ball | 48,6 | 52,0 | 55,4 | 88 (2 ta suhbat) | 43,2 |
| Salomlashish | 60,7 | 67,8 | 73,2 | 85 | 63,9 |
| Ehtiyojni aniqlash | 44,8 | 51,0 | 53,4 | 75 | 38,4 |
| Qiymat ko'rsatish | 36,5 | 39,2 | 43,0 | 75 | 27,0 |
| E'tirozlar | 51,9 | 53,5 | 57,2 | 100 | 49,5 |
| Yakunlash (keyingi qadam) | 47,4 | 47,0 | 49,6 | 95 | 35,2 |
| Muloqot sifati | 56,2 | 63,7 | 67,5 | 92,5 | 57,4 |
| Holat hozir: won / lost / ochiq | 1 / 19 / 42 | 4 / 179 / 61 | 3 / 66 / 89 | 0 / 0 / 1 | 7 / 360 / 8 |
| Won summasi (amoCRM `price`) | 0 | 7,46 mln | 5,0 mln | 0 | 11,32 mln |

4 ta lidda bir nechta sotuvchi belgilangan, ular jadvalga kiritilmadi.

Kalit so'z signallari (45 s+ mijoz suhbatlari):

| Suhbatda bor | Shahnoza (76) | Rayxona (234) | Mumtozmaxal (121) |
|---|---|---|---|
| Uchrashuvga taklif | 39% | 25% | 15% |
| Biznes/ehtiyoj haqida savol | 41% | 59% | 49% |
| Narx haqida gap | 36% | 54% | 63% |
| Keyingi qadam / vaqt | 58% | 74% | 68% |
| Mijozning ismini so'rash | 4% | 5% | 10% |

## Asosiy xulosalar

1. **Eng katta yo'qotish: sotuvchisiz lidlar.** 375 ta target lid (44%) sotuvchiga biriktirilmagan.
   Ularning yarmiga umuman qo'ng'iroq qilinmagan, qilinganlariga ham mediana 41 soatdan keyin.
   Ballari ham eng past (43,2). 360 tasi `lost`.
2. **Tezlik hammada sust.** Mediana 13-16 soat. 15 daqiqa ichida qo'ng'iroq faqat 8-20% lidda.
   Meta lidlar uchun bu juda kech: mijoz shu vaqtda boshqa agentlikka yozib bo'ladi.
3. **"Qiymat ko'rsatish" eng zaif bo'g'in** (barcha sotuvchida 36-43). Narx aytiladi, lekin nimaga
   shuncha ekanligi tushuntirilmaydi. AI tez-tez yozgan xato: narx bitta qat'iy raqam bilan aytilgan.
4. **Suhbat yakuni aniq emas.** Eng ko'p takrorlangan zaif tomon: aniq keyingi qadam va vaqt kelishilmagan.
5. **Tanishtirish.** Menejer o'z ismi va kompaniyani to'liq aytmasligi, mijozdan ismini so'ramasligi
   (4-10%) tez-tez uchraydi.

## Sotuvchilar bo'yicha

### Shahnoza (62 lid)

- Kuchli tomoni: uchrashuvga taklif boshqalardan ko'p (39%). Yaxshi suhbatlarda (ball 93) o'zini
  tanishtiradi, murojaat manbasini eslatadi, mijozning ismini va faoliyatini so'raydi: *"[ism] aka,
  faoliyatingiz haqida qisqacha aytib bera olasizmi?"*
- Zaif tomoni: o'rtacha ball eng past (48,6), ehtiyoj (44,8) va qiymat (36,5) past. Ko'p
  suhbatlarda salomlashish va tanishtirish tushib qolgan, ba'zi suhbatlar salomlashuvdan nariga o'tmagan.
- Natija: 62 lidning 1 tasi won, summa amoCRM'da kiritilmagan.

Coaching tavsiyalari:
1. Har qo'ng'iroq boshida ism + kompaniya + murojaat sababi. Shablon: "Men Jon Brandingdan Shahnozaman,
   Instagramdagi patent bo'yicha arizangiz bo'yicha qo'ng'iroq qilyapman".
2. Ehtiyoj uchun 3 savol: biznes nima, qachondan beri, nom bilan qanday muammo bor. Faqat keyin narx.
3. Uchrashuvga taklif yaxshi, lekin uni aniq kun va soat bilan yoping, amoCRM'ga vazifa qo'ying.

### Rayxona (244 lid, eng katta hajm)

- Kuchli tomoni: deyarli hamma lidga qo'ng'iroq qilgan (99%), eng ko'p qo'ng'iroq (1 072).
  Ehtiyoj savoli eng ko'p (59%), keyingi qadam signali eng yuqori (74%). Namuna (ball 93):
  *"10:00 ga belgilab qo'yaman uchrashuv"*. Viloyat, faoliyat turi, tayyor logotip bormi deb so'raydi.
- Zaif tomoni: uchrashuv taklifi 25%, qiymat ko'rsatish 39,2. Eng ko'p takrorlangan xato:
  "aniq keyingi qadam va vaqt belgilanmadi", "narx bitta qat'iy raqam sifatida aytildi".
  Past ballli suhbatda mijoz *"Tushunmadim"* degan, menejer vaziyatni tushuntirmasdan keyingi savolga o'tgan.
- Natija: 4 won (7,46 mln), lekin 179 lost — eng ko'p lost.

Coaching tavsiyalari:
1. Narxni "vilka" bilan ayting (masalan, "paketga qarab X dan Y gacha") va har raqamdan oldin
   mijozga nima beradi (himoya, nomni boshqa ishlata olmaslik) ni bir gapda tushuntiring.
2. Har suhbatni aniq vaqtli keyingi qadam bilan tugating ("ertaga 10:00 da onlayn uchrashuv").
   Eng yaxshi suhbatingiz aynan shunday tugagan — buni standartga aylantiring.
3. Lost sabablarini ko'rib chiqing: 179 lost katta raqam, ularning bir qismini Reactivation'ga bering.

### Mumtozmaxal (158 lid)

- Kuchli tomoni: o'rtacha ball eng yuqori (55,4), salomlashish (73,2) va muloqot sifati (67,5) eng yaxshi.
  Yaxshi suhbatda tanishtirish va avvalgi kelishuvni eslatish bor: *"Siz bilan patentlash masalasida
  gaplashgandik, o'n kunlarda xabar oling degandik"*. Tez qo'ng'iroq: mediana 13,2 soat (eng yaxshi).
- Zaif tomoni: uchrashuv taklifi eng kam (15%), narx haqida eng ko'p gapiradi (63%). AI xatolari:
  "qaror qabul qiluvchi va muddat aniqlanmadi", "narx haqida gapirmadi" yoki narx mantiqsiz aytildi.
  Bir past ballli suhbatda mijoz byudjeti 3-4 mln ekanini aytgan, suhbat narxdan nariga o'tmagan.
- Natija: 3 won (5,0 mln), 89 lid hali ochiq — eng ko'p ochiq lid.

Coaching tavsiyalari:
1. Narxdan oldin uchrashuv: telefonda narxni muhokama qilish o'rniga "mutaxassis bilan 15 daqiqalik
   onlayn uchrashuv" taklif qiling.
2. Har suhbatda qaror qiluvchi kim va qachon boshlamoqchi ekanini so'rang.
3. 89 ochiq lidni haftalik ko'rib chiqing: har biriga aniq keyingi qadam va sana qo'ying.

### Baxtiyorjon (katta bitimlar)

Target lidlardan faqat 1 tasi Baxtiyorjonga biriktirilgan (2 ta tahlil, ball 88). Xulosa uchun
ma'lumot yetarli emas.

## Jamoa uchun 3 ta umumiy qadam

1. **Sotuvchisiz lid qolmasin:** target lid tushishi bilan avtomatik taqsimlash (375 lid = 44% egasiz).
2. **15 daqiqa qoidasi:** yangi target lidga 15 daqiqa ichida qo'ng'iroq. Bu haftalik o'lchansin.
3. **Skript:** tanishtirish → 3 ehtiyoj savoli → qiymat → narx vilkasi → aniq vaqtli keyingi qadam.

## Ma'lumot cheklovlari

- Sotuvchi lid darajasida aniqlangan, qo'ng'iroqni amalda kim qilgani tekshirilmagan (bitta amoCRM user).
- 65 ta transkript buzuq (STT shovqin), ular 0 ball bilan o'rtachaga kirgan.
- Transkriptda ba'zan "Menejer" va "Mijoz" yorliqlari almashib ketgan.
- Won/lost hozirgi holat (2026-12-09), target lidlar uchun reja/fakt alohida hisoblanmadi.
- Uchrashuv amalda bo'lgani-bo'lmagani tekshirilmadi, faqat suhbatdagi taklif signali.
