"""Phone overlap is a warning only. Scope leads before matching contacts."""
import re
from collections import defaultdict

from ..amocrm.phone_format import normalize_amocrm_phone


def digits(value):
    number = re.sub(r"[^0-9]", "", normalize_amocrm_phone(value))
    if len(number) == 9:
        number = "998" + number
    return number if 10 <= len(number) <= 15 else ""


async def phone_index(store, scope):
    field, enum = scope if scope is not None else (None, None)
    links = await store.sql(
        """SELECT l.id AS lead_id, json_extract(c.value,'$.id') AS contact_id
           FROM parallel_crm_entities l, json_each(l.payload,'$._embedded.contacts') c
           WHERE l.kind='leads' AND NOT COALESCE(json_extract(l.payload,'$.is_deleted'),0)
           AND json_extract(l.payload,'$.status_id') NOT IN (142,143)
           AND (? OR EXISTS (
             SELECT 1 FROM json_each(l.payload,'$.custom_fields_values') f,
                           json_each(f.value,'$.values') v
             WHERE json_extract(f.value,'$.field_id')=?
               AND json_extract(v.value,'$.enum_id')=?))""", [int(scope is None), field, enum])
    visible = defaultdict(set)
    for row in links:
        visible[row["contact_id"]].add(row["lead_id"])
    rows = await store.sql(
        """SELECT c.id, json_extract(v.value,'$.value') AS phone
           FROM parallel_crm_entities c, json_each(c.payload,'$.custom_fields_values') f,
                json_each(f.value,'$.values') v
           WHERE c.kind='contacts' AND NOT COALESCE(json_extract(c.payload,'$.is_deleted'),0)
           AND json_extract(f.value,'$.field_code')='PHONE'""")
    contacts, deals = defaultdict(set), defaultdict(set)
    for row in rows:
        cid = row["id"]
        if scope is not None and cid not in visible:
            continue
        number = digits(row["phone"])
        if number:
            contacts[number].add(cid)
            deals[number].update(visible.get(cid, ()))
    return contacts, deals
