# Meta recovery verification — 2026-11-17

Source: Codex direct Hetzner/Meta Graph API reads and authenticated Meta browser UI. Times are Asia/Tashkent unless specified. No secret values are recorded.

## Completed Meta-to-AmoCRM reconciliation — 14:51

This later live reconciliation supersedes the earlier checkpoint-only coverage snapshot below.

Of the 795 API-visible Meta submissions, **792 have an exact Meta submission ID in a live AmoCRM lead field or note**. **Three have no matching current CRM record found.** A same-phone contact or an old processed marker was not accepted as proof.

The audit paginated 2,812 CRM leads and 5,737 contacts, read notes on 660 candidate leads, then independently scanned 7,427 account-wide lead notes updated from 2026-09-12 19:00:41 UTC through 2026-11-17 09:50:08 UTC. Note API errors: zero. The account-wide pass found five of the eight submissions that the candidate-only pass had not linked.

A final proof pass completed at 14:54:15: 7,431 global notes through 09:53:17 UTC were read, and the result remained 792 exact / 3 unmatched. The private report now records exact CRM associations and matching note IDs separately from phone/name candidate IDs. Local artifact validation confirmed 795 unique source IDs, 792 nonempty exact association sets, and three unmatched rows.

Unmatched source submissions (all in form `1973180183373812`):

| Meta submission ID | Submitted UTC | Result |
| --- | --- | --- |
| `2516389825495936` | 2026-09-24 18:59:30 | No exact ID, phone or corroborated submission match found |
| `1061786506474308` | 2026-09-17 18:02:23 | No exact ID, phone or corroborated submission match found |
| `1745944953406251` | 2026-09-14 02:23:55 | No exact ID or phone match; broad name candidates do not establish submission linkage |

All three have a phone field in Meta. This audit cannot establish whether they were never delivered, later deleted/merged, or recorded without their source identifier. No CRM lead/contact was created, edited, deleted or force-replayed by the reconciliation.

Per-submission evidence is stored privately on Hetzner at `/home/deploy/oisha-os/data/meta_crm_reconciliation_2026-11-17.json` (mode 600), with a local copy and CSV under `C:/Users/baxti/Documents/Oisha Reports/`. These contain source/CRM IDs and evidence categories, not token values or source phone/name payloads. The global notes method is documented in [AmoCRM's notes API reference](https://www.amocrm.ru/developers/content/crm_platform/events-and-notes).

## Runtime and webhook

- Restored Page token, Page/Instagram/App IDs, Graph v25.0 and App Secret. Graph token debug: valid PAGE token, leads_retrieval present, expires_at=0; data access expires 2027-01-18 UTC. This does not guarantee the token cannot be revoked.
- Set a private webhook verification value on Hetzner and matched the callback configuration in Meta. Page leadgen webhook field shows subscribed. Existing Catalog callback verification value was also aligned with the runtime value; its field subscriptions were preserved.
- Page subscribed_apps read initially lacked Oisha leadgen. Added leadgen while preserving any existing fields; POST returned HTTP200 success=true and subsequent GET confirmed Oisha subscribed.
- Public and loopback webhook GET challenge probes returned HTTP200 with the exact challenge. No synthetic lead was submitted to operational CRM.
- 14:38:38 readiness: ready=true, status=ready; meta_config configured=true, missing_keys=[]; database=ok, userbot=authorized, amocrm=connected. A real post-configuration webhook event has not yet been observed.
- Earlier unauthenticated GET HTTP403 was expected without the verification query, and alone did not prove a broken public endpoint. Initial Meta verification attempts failed because the browser transfer returned a masked placeholder; the actual value was subsequently transferred and confirmed.

## Historical lead coverage

All pages of all 12 returned forms were read successfully. All forms returned ACTIVE. Meta returned 795 unique submissions, dated 2026-09-12 19:00:41 UTC through 2026-11-03 19:21:52 UTC. This establishes coverage of the API-visible forms/submissions, not deleted or inaccessible forms or a guaranteed 90-day archive.

Snapshot completed 14:38:54 while the existing production polling worker continued processing:

| Evidence | Count |
| --- | ---: |
| Meta unique submissions | 795 |
| Durable delivery checkpoint present | 136 |
| Checkpoint says CRM delivered | 136 |
| Checkpoint says Sheets delivered | 136 |
| Checkpoint says Telegram delivered | 116 |
| All three checkpoint channels delivered | 116 |
| No checkpoint, but legacy processed marker present | 642 |
| Neither checkpoint nor legacy processed marker | 17 |

The three categories 136 + 642 + 17 total 795. The processed-marker store contains 778 Meta IDs: checkpoint and marker sets overlap, and must not be added together. Counts change as the worker runs.

For the 17 without either marker: CRM free-text lookup by Meta ID returned HTTP204 for each. This is not proof of absence from CRM. Exact normalized phone lookup found contacts linked to leads for 16; one submission had no recognizable phone. Same-phone matches do not prove that the original submission was recorded. No contacts/leads were manually created or force-routed by this audit. All 17 were older than 2026-10-24.

At this earlier snapshot the 642 legacy markers had not yet been reconciled. The completed live reconciliation above supersedes that uncertainty for all but the three explicitly unmatched submissions. The production worker demonstrably resumed routing leads; no claim of universal historical delivery is made.

## Remaining verification

1. Investigate the three unmatched source submissions above before any recovery write; preserve dedup state and distinguish a deleted/merged record from a never-delivered submission.
2. Meta ID reconciliation is complete for the 795 API-visible submissions; inaccessible/deleted source forms and all-time historical delivery are outside the observed dataset.
3. Reconcile the checkpoint channel difference (20 Telegram deliveries pending at the snapshot).
4. Observe a real Meta webhook delivery after configuration. Meta UI warns that the app is unpublished and production webhook delivery is restricted; publishing requires separate app requirements, not just a token.

Application code unchanged; no commit/push/PR. Existing shared working changes preserved.
