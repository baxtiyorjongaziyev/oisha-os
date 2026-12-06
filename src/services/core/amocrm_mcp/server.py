"""Read-only amoCRM MCP server (streamable HTTP, bearer-secret auth).

Tools only read. Writing to amoCRM stays with HunterWriter; any future write
tool must come in a separate change with an approval step.
"""

from __future__ import annotations

import hmac
import time
from typing import Any, Dict, List, Optional

from src.services.core.amocrm_mcp.client import AmoReadError, ReadOnlyAmoClient
from src.services.core.crm.amocrm.phone_format import normalize_amocrm_phone

PUBLIC_HOST = "oisha.jonbranding.uz"
_PIPELINE_TTL = 600.0


def _ts(value: Any) -> Optional[str]:
    if not value:
        return None
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.gmtime(int(value) + 5 * 3600))
    except (TypeError, ValueError):
        return None


def _custom_fields(entity: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for field in entity.get("custom_fields_values") or []:
        name = field.get("field_name") or field.get("field_code") or str(field.get("field_id"))
        values = [v.get("value") for v in field.get("values") or [] if v.get("value") not in (None, "")]
        if values:
            out[name] = values[0] if len(values) == 1 else values
    return out


class AmoCRMReadService:
    def __init__(self, client: ReadOnlyAmoClient) -> None:
        self.client = client
        self._pipelines: Optional[Dict[int, Dict[str, Any]]] = None
        self._pipelines_at = 0.0

    async def pipelines(self) -> Dict[int, Dict[str, Any]]:
        if self._pipelines is not None and time.monotonic() - self._pipelines_at < _PIPELINE_TTL:
            return self._pipelines
        data = await self.client.get("/api/v4/leads/pipelines")
        result: Dict[int, Dict[str, Any]] = {}
        for p in data.get("_embedded", {}).get("pipelines", []):
            statuses = {
                int(s["id"]): s.get("name", "")
                for s in p.get("_embedded", {}).get("statuses", [])
            }
            result[int(p["id"])] = {"name": p.get("name", ""), "statuses": statuses}
        self._pipelines, self._pipelines_at = result, time.monotonic()
        return result

    async def _lead_summary(self, lead: Dict[str, Any]) -> Dict[str, Any]:
        pipes = await self.pipelines()
        pipe = pipes.get(int(lead.get("pipeline_id") or 0), {})
        status = pipe.get("statuses", {}).get(int(lead.get("status_id") or 0))
        contacts = lead.get("_embedded", {}).get("contacts", []) or []
        return {
            "id": lead.get("id"),
            "name": lead.get("name"),
            "price": lead.get("price"),
            "pipeline": pipe.get("name") or lead.get("pipeline_id"),
            "status": status or lead.get("status_id"),
            "responsible_user_id": lead.get("responsible_user_id"),
            "created_at": _ts(lead.get("created_at")),
            "updated_at": _ts(lead.get("updated_at")),
            "closed_at": _ts(lead.get("closed_at")),
            "contact_ids": [c.get("id") for c in contacts],
        }

    async def list_pipelines(self) -> List[Dict[str, Any]]:
        pipes = await self.pipelines()
        return [
            {
                "id": pid,
                "name": p["name"],
                "statuses": [{"id": sid, "name": name} for sid, name in p["statuses"].items()],
            }
            for pid, p in pipes.items()
        ]

    async def search_leads(self, query: str = "", status_id: Optional[int] = None,
                           pipeline_id: Optional[int] = None, limit: int = 20) -> List[Dict[str, Any]]:
        params: List[tuple] = [("limit", max(1, min(int(limit), 50))), ("with", "contacts"),
                               ("order[updated_at]", "desc")]
        if query.strip():
            params.append(("query", query.strip()))
        if status_id and not pipeline_id:
            # amoCRM status filter needs its pipeline; resolve it from the cache.
            pipes = await self.pipelines()
            owners = [pid for pid, p in pipes.items() if int(status_id) in p["statuses"]]
            if not owners:
                raise AmoReadError("unknown status_id")
            pipeline_id = owners[0]
        if status_id and pipeline_id:
            params += [("filter[statuses][0][pipeline_id]", int(pipeline_id)),
                       ("filter[statuses][0][status_id]", int(status_id))]
        elif pipeline_id:
            params.append(("filter[pipeline_id]", int(pipeline_id)))
        data = await self.client.get("/api/v4/leads", params)
        return [await self._lead_summary(l) for l in data.get("_embedded", {}).get("leads", [])]

    async def get_lead(self, lead_id: int) -> Dict[str, Any]:
        lead = await self.client.get(f"/api/v4/leads/{int(lead_id)}", {"with": "contacts"})
        summary = await self._lead_summary(lead)
        summary["fields"] = _custom_fields(lead)
        summary["tags"] = [t.get("name") for t in lead.get("_embedded", {}).get("tags", []) or []]
        return summary

    async def find_contact_by_phone(self, phone: str) -> List[Dict[str, Any]]:
        digits = "".join(ch for ch in normalize_amocrm_phone(phone) if ch.isdigit())
        if len(digits) < 7:
            raise AmoReadError("phone too short")
        tail = digits[-9:]
        data = await self.client.get("/api/v4/contacts", {"query": tail, "with": "leads", "limit": 10})
        out = []
        for c in data.get("_embedded", {}).get("contacts", []):
            fields = _custom_fields(c)
            # amoCRM query is full-text; keep only contacts whose phone really ends with the tail.
            phone_values = []
            for f in c.get("custom_fields_values") or []:
                if f.get("field_code") == "PHONE":
                    phone_values += [str(v.get("value") or "") for v in f.get("values") or []]
            if phone_values and not any(
                "".join(ch for ch in p if ch.isdigit()).endswith(tail) for p in phone_values
            ):
                continue
            out.append({
                "id": c.get("id"),
                "name": c.get("name"),
                "phones": fields.get("Телефон") or fields.get("PHONE") or fields.get("Phone"),
                "fields": fields,
                "lead_ids": [l.get("id") for l in c.get("_embedded", {}).get("leads", []) or []],
                "updated_at": _ts(c.get("updated_at")),
            })
        return out

    async def get_lead_notes(self, lead_id: int, limit: int = 20) -> List[Dict[str, Any]]:
        data = await self.client.get(
            f"/api/v4/leads/{int(lead_id)}/notes",
            {"limit": max(1, min(int(limit), 50)), "order[updated_at]": "desc"},
        )
        notes = []
        for n in data.get("_embedded", {}).get("notes", []):
            params = n.get("params") or {}
            notes.append({
                "id": n.get("id"),
                "type": n.get("note_type"),
                "text": params.get("text") or params.get("service") or None,
                "call": {k: params.get(k) for k in ("duration", "phone", "call_status") if k in params} or None,
                "created_by": n.get("created_by"),
                "created_at": _ts(n.get("created_at")),
            })
        return notes

    async def get_lead_tasks(self, lead_id: int, include_completed: bool = False) -> List[Dict[str, Any]]:
        params: Dict[str, Any] = {
            "filter[entity_type]": "leads",
            "filter[entity_id]": int(lead_id),
            "limit": 50,
        }
        if not include_completed:
            params["filter[is_completed]"] = 0
        data = await self.client.get("/api/v4/tasks", params)
        return [
            {
                "id": t.get("id"),
                "text": t.get("text"),
                "complete_till": _ts(t.get("complete_till")),
                "is_completed": t.get("is_completed"),
                "responsible_user_id": t.get("responsible_user_id"),
                "result": (t.get("result") or {}).get("text"),
            }
            for t in data.get("_embedded", {}).get("tasks", [])
        ]


def build_mcp(service: AmoCRMReadService) -> Any:
    from mcp.server.fastmcp import FastMCP
    from mcp.server.transport_security import TransportSecuritySettings

    mcp = FastMCP(
        "oisha-amocrm",
        instructions=(
            "Read-only access to the Jon Branding amoCRM (jonbranding). "
            "Tools never change CRM data. Times are Asia/Tashkent."
        ),
        stateless_http=True,
        json_response=True,
        streamable_http_path="/mcp",
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[PUBLIC_HOST, "127.0.0.1:*", "localhost:*"],
            allowed_origins=[f"https://{PUBLIC_HOST}", "https://claude.ai", "http://127.0.0.1:*"],
        ),
    )

    async def _run(coro):
        try:
            return await coro
        except AmoReadError as exc:
            return {"error": str(exc)}

    @mcp.tool()
    async def list_pipelines() -> Any:
        """List amoCRM pipelines (voronkalar) with their status ids and names."""
        return await _run(service.list_pipelines())

    @mcp.tool()
    async def search_leads(query: str = "", status_id: Optional[int] = None,
                           pipeline_id: Optional[int] = None, limit: int = 20) -> Any:
        """Search leads by free text (name, phone, email) and/or pipeline/status. Newest first, max 50."""
        return await _run(service.search_leads(query, status_id, pipeline_id, limit))

    @mcp.tool()
    async def get_lead(lead_id: int) -> Any:
        """Get one lead with pipeline, status, custom fields, tags and contact ids."""
        return await _run(service.get_lead(lead_id))

    @mcp.tool()
    async def find_contact_by_phone(phone: str) -> Any:
        """Find contacts by phone number (matched on the last 9 digits) with their lead ids."""
        return await _run(service.find_contact_by_phone(phone))

    @mcp.tool()
    async def get_lead_notes(lead_id: int, limit: int = 20) -> Any:
        """Latest notes on a lead (text notes, call notes, system notes). Max 50."""
        return await _run(service.get_lead_notes(lead_id, limit))

    @mcp.tool()
    async def get_lead_tasks(lead_id: int, include_completed: bool = False) -> Any:
        """Tasks on a lead; open tasks only unless include_completed is true."""
        return await _run(service.get_lead_tasks(lead_id, include_completed))

    return mcp


class BearerAuth:
    """ASGI guard: ``Authorization: Bearer <secret>`` or ``/k/<secret>/mcp`` path.

    The path form exists for clients that cannot send custom headers
    (claude.ai custom connectors). nginx must not log those URLs.
    """

    def __init__(self, app: Any, secret: str) -> None:
        if len(secret) < 32:
            raise RuntimeError("AMOCRM_MCP_TOKEN must be at least 32 characters")
        self.app = app
        self._secret = secret.encode()

    def _ok(self, candidate: str) -> bool:
        return hmac.compare_digest(candidate.encode(), self._secret)

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        if path == "/healthz":
            return await _plain(send, 200, b"ok")
        authorized = False
        if path.startswith("/k/"):
            parts = path.split("/", 3)
            if len(parts) == 4 and self._ok(parts[2]) and parts[3] == "mcp":
                scope = dict(scope, path="/mcp", raw_path=b"/mcp")
                authorized = True
        else:
            headers = dict(scope.get("headers") or [])
            auth = headers.get(b"authorization", b"").decode("latin-1")
            if auth.lower().startswith("bearer ") and self._ok(auth[7:].strip()):
                authorized = True
        if not authorized:
            return await _plain(send, 401, b"unauthorized")
        await self.app(scope, receive, send)


async def _plain(send: Any, status: int, body: bytes) -> None:
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"text/plain"), (b"cache-control", b"no-store")]})
    await send({"type": "http.response.body", "body": body})


def build_app(secret: str, service: Optional[AmoCRMReadService] = None) -> Any:
    service = service or AmoCRMReadService(ReadOnlyAmoClient())
    return BearerAuth(build_mcp(service).streamable_http_app(), secret)
