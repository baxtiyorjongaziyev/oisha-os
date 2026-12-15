# Second brain ulagichi (claude.ai) — Hetzner serverda

Ilgari "Jonbranding MCP" egasining kompyuterida ishlardi (Cloudflare tunnel,
`brain-mcp/remote_server.py`) va kompyuter yoki skript toʻxtasa uzilardi.
Endi xuddi shu 7 ta vosita Oisha serverida ishlaydi.

- Manzil: `https://oisha.jonbranding.uz/brain/mcp` (nginx → `127.0.0.1:8796`).
- Kirish: amoCRM va Telegram ulagichlari kabi OAuth, egasi @jonairobot'da tasdiqlaydi.
- Eslatmalar: GitHub `second-brain` (master) nusxasi `data/brain-vault`, har 2 daqiqada yangilanadi.
- GitHub kaliti: birinchi deployda `data/brain_vault_key` yaratiladi; uning ochiq qismi deploy
  logida chiqadi. Egasi uni second-brain → Settings → Deploy keys'ga "Allow write access" bilan qoʻshadi.
  Kalit qoʻshilguncha vositalar "eslatmalar hali yuklanmagan" deydi, servis oʻzi qayta urinadi.

## Yozish qoidalari (kompyuter bilan toʻqnashmaslik uchun)

| Vosita | Qayerga yozadi |
|---|---|
| `brain_write` | `00-Inbox/Bulut AI/<nom>.md` (faqat yangi; mavjudini ustidan yozmaydi) |
| `brain_append` | `00-Inbox/Bulut AI/Qoʻshimchalar/<nota>.md` (`brain_read` asosiy nota ostida koʻrsatadi) |
| `brain_log` | `90-AI/Activity Log (bulut).md` |
| `brain_memory_proposal` | `90-AI/Memory Proposals (bulut).md` |

Kompyuter bu fayllarni tahrirlamaydi, shuning uchun ikkala tomon bir vaqtda yozsa ham
git toʻqnashuvi boʻlmaydi. Arxiv, eksport va yashirin papkalar oʻqilmaydi; `Context`,
`Agent Protocol`, `Decisions` faqat proposal orqali; parol/token/kalitga oʻxshash matn rad etiladi.

## Buyruqlar

```bash
./venv/bin/python scripts/run_brain_mcp.py --sync-once   # nusxani bir marta yangilash
./venv/bin/python scripts/run_brain_mcp.py --revoke-all  # claude.ai'ga berilgan barcha kirishni bekor qilish
```
