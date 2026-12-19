"use strict";
let receiptVersion = 0;

function resetReceiptReview(snapshot) {
  receiptVersion++;
  const box = $("meta-receipts");
  box.hidden = !snapshot.can_manage || snapshot.seller_view || !snapshot.meta_delivery_oldest_at;
  box.open = false;
  $("check-receipts").disabled = false;
  $("receipt-result").textContent = "";
  $("receipt-list").replaceChildren();
}

document.getElementById("check-receipts").onclick = async () => {
  const version = ++receiptVersion;
  const result = $("receipt-result"), list = $("receipt-list");
  $("check-receipts").disabled = true;
  list.replaceChildren();
  result.textContent = "Arizalar tekshirilmoqda.";
  try {
    const review = await request("/meta-receipts");
    if (version !== receiptVersion) return;
    const reasons = {ambiguous:"Telefon bir nechta kontakt yoki bitimda. Mijozni aniqlang", no_channel:"Aloqa maʼlumoti yaroqsiz", failed:"CRMga yozilmadi", pending:"Tasdiq kutilmoqda"};
    result.textContent = !review.fresh ? "Nusxa eskirgan yoki tekshiruv tugamagan. Natijalar dastlabki." :
      review.more ? "Eng eski 50 ta ariza koʻrsatilgan." :
      review.items.length ? "Qayta yuborishdan oldin asl arizani tekshiring." : "Tasdiqlanmagan ariza qolmadi.";
    for (const item of review.items) {
      const match = item.deals ? item.deals+" ta bitim topildi. Qayta yubormang." :
        "Oisha nusxasida shu ariza raqami bilan bitim topilmadi.";
      list.append(el("li", "#"+item.receipt+" - "+time(item.first_seen)+" - "+reasons[item.reason]+". "+match));
    }
  } catch {
    if (version === receiptVersion) result.textContent = "Arizalarni tekshirib boʻlmadi.";
  } finally {
    if (version === receiptVersion) $("check-receipts").disabled = false;
  }
};
