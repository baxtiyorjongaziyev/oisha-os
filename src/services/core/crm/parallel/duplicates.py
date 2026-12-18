"""Phone overlap is a warning only. Scope leads before matching contacts."""
import re
from collections import defaultdict

from ..amocrm.phone_format import has_phone_syntax, normalize_amocrm_phone


def digits(value):
    if not has_phone_syntax(value):
        return ""
    number = re.sub(r"[^0-9]", "", normalize_amocrm_phone(value))
    if len(number) == 9:
        number = "998" + number
    return number if 10 <= len(number) <= 15 else ""


async def phone_index(store, scope):
    contacts, deals, _, _ = await phone_snapshot(store, scope)
    return contacts, deals


async def phone_snapshot(store, scope):
    clause, params = store._field_clause("l.payload", scope)
    # One statement keeps assignment and phone data on the same SQLite snapshot.
    # The clause uses a fixed column name with bound field and enum IDs.
    visible = """WITH visible AS MATERIALIZED (
             SELECT l.id AS lead_id, json_extract(l.payload,'$.pipeline_id') AS pipeline_id,
                    json_extract(link.value,'$.id') AS contact_id
             FROM parallel_crm_entities l, json_each(l.payload,'$._embedded.contacts') link
             WHERE l.kind='leads' AND NOT COALESCE(json_extract(l.payload,'$.is_deleted'),0)
             AND json_extract(l.payload,'$.status_id') NOT IN (142,143)
             """
    phones = """)
           SELECT c.id, visible.lead_id, visible.pipeline_id, json_extract(v.value,'$.value') AS phone
           FROM parallel_crm_entities c
           LEFT JOIN visible ON visible.contact_id=c.id
           CROSS JOIN json_each(c.payload,'$.custom_fields_values') f
           CROSS JOIN json_each(f.value,'$.values') v
           WHERE c.kind='contacts' AND NOT COALESCE(json_extract(c.payload,'$.is_deleted'),0)
           AND (? OR visible.lead_id IS NOT NULL)
           AND json_extract(f.value,'$.field_code')='PHONE'"""
    rows = await store.sql(visible + clause + phones, [*params, int(scope is None)])
    contacts, deals = defaultdict(set), defaultdict(set)
    pipelines = {}
    linked_leads = defaultdict(set)
    for row in rows:
        number = digits(row["phone"])
        if number:
            contacts[number].add(row["id"])
            if row["lead_id"] is not None:
                deals[number].add(row["lead_id"])
                linked_leads[row["id"]].add(row["lead_id"])
                if type(row["pipeline_id"]) is int:
                    pipelines[row["lead_id"]] = row["pipeline_id"]
            else:
                deals.setdefault(number, set())
    common = {
        number for number, ids in deals.items()
        if len(ids) > 1 and any(ids <= linked_leads[cid] for cid in contacts[number])
    }
    return contacts, deals, pipelines, common
