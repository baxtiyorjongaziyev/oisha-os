# CRM privacy exclusions

Owner-requested personal contacts must be excluded from incoming and outgoing
Telegram forwarding before automatic contact linking or media upload.

The runtime policy is `data/crm_privacy_exclusions.json` (gitignored). Override
the path with `CRM_PRIVACY_EXCLUSIONS_PATH` if needed. Supported keys are
`user_ids`, `phones`, `usernames`, `lead_ids`, and `contact_ids`, each a list.
Keep actual private identities only on the server, never in source control.
Use verified Telegram user IDs when available; usernames and phones can change.

Policy reloads on each check. Replace it atomically, preserve existing entries,
and verify both directions using mocked events that forbid CRM/media calls.
A missing default file means no exclusions; an explicitly configured missing
file or malformed/unreadable file fails closed for CRM forwarding.

The shared non-client guard also checks the policy before cached decisions.
This prevents guarded enrichment/import jobs from reprocessing excluded leads
or senders. Historical CRM chat deletion is a separate operation. Other channel
providers (for example Instagram) require their own exclusion settings.
