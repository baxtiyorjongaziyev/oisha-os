"""Strict HTTP adapter reusing the existing runtime's amoCRM authentication."""
from __future__ import annotations

import asyncio
from typing import Any

import requests

from .schema import RemoteLead

CONTACT_OVERLAP_SECONDS = 4 * 3600
NOTE_OVERLAP_SECONDS = 4 * 3600


class RemoteUnavailable(RuntimeError):
    pass


class RemoteMissing(RemoteUnavailable):
    pass


CALL_TYPES = {"call_in", "call_out"}
CALL_KEYS = ("duration", "call_status", "call_result")
NOTE_KEYS = ("id", "entity_id", "created_by", "responsible_user_id",
             "created_at", "updated_at", "note_type")


def safe_note(note):
    """Keep what the card shows; drop recording links, phones and widget payloads."""
    if not isinstance(note, dict) or not isinstance(note.get("id"), int):
        return note  # left as is so the caller rejects it, never silently skipped
    params = note.get("params") if isinstance(note.get("params"), dict) else {}
    kept = {"text": str(params.get("text") or "")[:10000]}
    if note.get("note_type") in CALL_TYPES:
        kept.update({key: params.get(key) for key in CALL_KEYS})
    return {**{key: note.get(key) for key in NOTE_KEYS}, "params": kept}


class AmoRemote:
    def __init__(self, client):
        self.client = client

    async def request(self, method: str, path: str, **kwargs) -> dict:
        if not path.startswith("/api/v4/"):
            raise ValueError("Unsupported endpoint")
        try:
            response = await self.client._request_with_auth(
                getattr(requests, method), self.client.base_url + path,
                timeout=30, **kwargs,
            )
            if response.status_code == 401:
                refreshed = await asyncio.to_thread(self.client.refresh_token)
                if refreshed:
                    response = await self.client._request_with_auth(
                        getattr(requests, method), self.client.base_url + path,
                        timeout=30, **kwargs,
                    )
            if method == "get" and response.status_code == 204:
                return {"_embedded": {}}
            if response.status_code == 404:
                raise RemoteMissing("amocrm_not_found")
            if response.status_code != 200 and not (method == "post" and response.status_code == 201):
                raise RemoteUnavailable("amocrm_http_" + str(response.status_code))
            data = response.json()
            if not isinstance(data, dict):
                raise RemoteUnavailable("amocrm_invalid_response")
            return data
        except RemoteUnavailable:
            raise
        except Exception as exc:
            raise RemoteUnavailable("amocrm_request_failed") from exc

    async def page(self, kind: str, page: int, start: int, end: int) -> tuple[list, bool]:
        paths = {
            "leads": "/api/v4/leads", "contacts": "/api/v4/contacts",
            "tasks": "/api/v4/tasks", "users": "/api/v4/users",
            "pipelines": "/api/v4/leads/pipelines",
            "companies": "/api/v4/companies", "notes": "/api/v4/leads/notes",
        }
        params: dict[str, Any] = {"page": page, "limit": 250}
        if kind in {"leads", "contacts", "tasks", "companies", "notes"}:
            # No upper bound: edits during pagination must not remove rows from
            # the current collection. The checkpoint remains the scan START.
            # A full scan (start == 0) sends no date filter: amoCRM answers
            # filter[updated_at][from]=0 on tasks and notes with an empty 204,
            # which looked like "amoCRM has 0 rows".
            if start > 0:
                # Contacts can appear hours behind the cursor. Replay by ID
                # without changing the checkpoint or triggering deletion scans.
                overlap = {"contacts": CONTACT_OVERLAP_SECONDS,
                           "notes": NOTE_OVERLAP_SECONDS}.get(kind, 120)
                if start > overlap:
                    params["filter[updated_at][from]"] = start - overlap
            params["order[id]"] = "asc"
        if kind == "leads":
            params["with"] = "contacts"
        data = await self.request("get", paths[kind], params=params)
        embedded = data.get("_embedded")
        if not isinstance(embedded, dict) or (embedded and kind not in embedded):
            raise RemoteUnavailable("amocrm_invalid_collection")
        rows = embedded.get(kind, [])
        if not isinstance(rows, list):
            raise RemoteUnavailable("amocrm_invalid_collection")
        if kind == "notes":
            rows = [safe_note(note) for note in rows]
        return rows, bool(data.get("_links", {}).get("next"))

    async def lead(self, lead_id: int) -> dict:
        data = await self.request("get", f"/api/v4/leads/{lead_id}",
                                  params={"with": "contacts"})
        lead = RemoteLead.model_validate(data)
        if lead.id != lead_id:
            raise RemoteUnavailable("amocrm_lead_id_mismatch")
        return lead.model_dump()

    async def patch(self, lead_id: int, patch: dict) -> None:
        # No automatic retry after a PATCH: a timeout is an ambiguous outcome.
        await self.request("patch", f"/api/v4/leads/{lead_id}", json=patch)

    async def account(self) -> dict:
        return await self.request("get", "/api/v4/account")

    async def notes(self, lead_id: int) -> list:
        data = await self.request("get", f"/api/v4/leads/{lead_id}/notes",
                                  params={"limit": 50, "order[updated_at]": "desc"})
        notes = data.get("_embedded", {}).get("notes", [])
        if not isinstance(notes, list):
            raise RemoteUnavailable("amocrm_invalid_notes")
        # Do not expose recording URLs or widget payloads. The original is linked.
        return [{"id": n["id"], "created_at": n.get("created_at"),
                 "type": n.get("note_type"),
                 "text": n.get("params", {}).get("text", "")[:10000]}
                for n in notes if isinstance(n, dict) and "id" in n]
