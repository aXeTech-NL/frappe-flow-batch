"""Durable selection receipts. Flow, not this app, owns the state of a running agent."""

from collections import Counter

import frappe
from frappe import _
from redis.exceptions import RedisError

BATCH = "Flow Batch"
ITEM = "Flow Batch Item"


def record_selection(target_doctype, trigger, names, revision):
    batch = frappe.get_doc(
        doctype=BATCH,
        trigger_name=trigger,
        target_doctype=target_doctype,
        item_count=len(names),
        trigger_revision=revision,
    ).insert(ignore_permissions=True)
    now, owner = frappe.utils.now_datetime(), frappe.session.user
    frappe.db.bulk_insert(
        ITEM,
        fields=[
            "name",
            "owner",
            "modified_by",
            "creation",
            "modified",
            "batch",
            "position",
            "target_name",
            "delivery",
            "slot_held",
        ],
        values=(
            (frappe.generate_hash(length=20), owner, owner, now, now, batch.name, i, name, "Waiting", 0)
            for i, name in enumerate(names, 1)
        ),
    )
    return batch.name


def job_id(item_name):
    return f"flow-batch-{item_name}"


def run_tracked_item(*, item_name, requested_by, expected_modified, **kwargs):
    """Consume already enqueued v0.1.0 jobs without letting them bypass admission."""
    row = frappe.get_doc(ITEM, item_name, for_update=True)
    if row.delivery != "Queued":
        return row.run_name
    batch = frappe.get_doc(BATCH, row.batch, for_update=True)
    if not (
        batch.owner == requested_by == frappe.session.user
        and batch.trigger_name == kwargs["trigger"]
        and batch.target_doctype == kwargs["target_doctype"]
        and row.target_name == kwargs["target_name"]
        and (not batch.trigger_revision or batch.trigger_revision == expected_modified)
    ):
        frappe.throw(_("Invalid batch job."), frappe.PermissionError)
    frappe.db.set_value(BATCH, batch.name, "trigger_revision", expected_modified, update_modified=False)
    frappe.db.set_value(ITEM, row.name, "delivery", "Waiting")
    # The scheduled dispatcher will pick up these old jobs, without one RQ job per item.


def _status(row, runs):
    if row.run_name:
        return runs[row.run_name].status if row.run_name in runs else "Unavailable"
    if row.delivery == "Waiting":
        return "Queued"  # durable backlog, deliberately not an RQ job per document
    if row.delivery != "Queued":
        return row.delivery
    # Detect abandoned jobs / queue delivery failures rather than showing Queued
    # forever. Allow a short window for enqueue_after_commit and job startup.
    if frappe.utils.time_diff_in_seconds(frappe.utils.now_datetime(), row.creation) < 60:
        return "Queued"
    from frappe.utils.background_jobs import get_job_status

    try:
        state = get_job_status(job_id(row.name))
    except RedisError:
        return "Unknown"
    if state in ("failed", "stopped", "canceled"):
        return "Failed"
    if state == "started":
        return "Starting"
    return "Queued" if state in ("queued", "scheduled", "deferred") else "Unknown"


def _readable_runs(rows, *, with_session=False):
    refs = {row.run_name for row in rows if row.run_name}
    if not refs:
        return {}
    fields = ["name", "status", "session"] if with_session else ["name", "status"]
    return {
        run.name: run
        for run in frappe.get_list("Flow Run", filters={"name": ["in", list(refs)]}, fields=fields, limit=0)
    }


def _names(names):
    names = frappe.parse_json(names)
    if (
        not isinstance(names, list)
        or not 1 <= len(names) <= 100
        or not all(isinstance(n, str) and n for n in names)
    ):
        frappe.throw(_("Invalid selection."))
    return list(dict.fromkeys(names))


@frappe.whitelist()
def row_statuses(target_doctype: str, names):
    """One badge per readable row: newest active own batch, otherwise newest own batch."""
    from frappe.query_builder import Order
    from pypika.analytics import RowNumber

    names = _names(names)
    frappe.has_permission(BATCH, "read", throw=True)
    frappe.has_permission(target_doctype, "read", throw=True)
    item, batch, run = [frappe.qb.DocType(dt) for dt in (ITEM, BATCH, "Flow Run")]
    rank = (
        RowNumber()
        .over(item.target_name)
        .orderby(batch.creation, order=Order.desc)
        .orderby(batch.name, order=Order.desc)
    )
    ranked = (
        frappe.qb.from_(item)
        .join(batch)
        .on(batch.name == item.batch)
        .left_join(run)
        .on(run.name == item.run_name)
        .select(
            item.name,
            item.target_name,
            item.batch,
            item.creation,
            item.delivery,
            item.run_name,
            rank.as_("recency"),
            run.status.as_("native_status"),
        )
        .where(
            (batch.owner == frappe.session.user)
            & (batch.target_doctype == target_doctype)
            & item.target_name.isin(names)
        )
    ).as_("ranked")
    # Use run state only to narrow candidates. The status actually displayed is
    # projected below through the same Flow permissions as the history view.
    rows = (
        frappe.qb.from_(ranked)
        .select(ranked.star)
        .where(
            (ranked.recency == 1)
            | ranked.delivery.isin(["Queued", "Waiting", "Starting"])
            | ranked.native_status.isin(["Running", "Paused"])
        )
        .orderby(ranked.recency)
    ).run(as_dict=True)
    if not rows:
        return {}
    batches = set(
        frappe.get_list(BATCH, filters={"name": ["in", list({r.batch for r in rows})]}, pluck="name", limit=0)
    )
    readable = {
        n
        for n in {r.target_name for r in rows}
        if frappe.db.exists(target_doctype, n) and frappe.has_permission(target_doctype, "read", n)
    }
    rows = [r for r in rows if r.batch in batches and r.target_name in readable]
    runs = _readable_runs(rows)
    result = {}
    active = {"Queued", "Starting", "Running", "Paused"}
    for r in rows:
        current = result.get(r.target_name)
        if current and current["status"] in active:
            continue
        status = _status(r, runs)
        if r.recency == 1 or status in active:
            result[r.target_name] = {"batch": r.batch, "status": status}
    return result


def _projection(batches, *, detail=False):
    counts = {name: Counter() for name in batches}
    details = []
    if not batches:
        return counts, details
    rows = frappe.get_all(
        ITEM,
        filters={"batch": ["in", list(batches)]},
        fields=["name", "batch", "creation", "delivery", "run_name", "target_name", "position"],
        order_by="position asc",
        limit=0,
    )
    runs = _readable_runs(rows, with_session=detail)
    sessions = set()
    if detail and runs and frappe.has_permission("Flow Session", "read"):
        sessions.update(
            frappe.get_list(
                "Flow Session",
                filters={"name": ["in", list({r.session for r in runs.values()})]},
                pluck="name",
                limit=0,
            )
        )
    for row in rows:
        status = _status(row, runs)
        counts[row.batch][status] += 1
        if detail:
            dt = batches[row.batch]
            readable = frappe.db.exists(dt, row.target_name) and frappe.has_permission(
                dt, "read", row.target_name
            )
            run = runs.get(row.run_name) if readable else None
            details.append(
                {
                    "position": row.position,
                    "target": row.target_name if readable else None,
                    "status": status,
                    "run": run.name if run else None,
                    "session": run.session if run and run.session in sessions else None,
                }
            )
    return counts, details


def _document_labels(doctype, rows):
    """Use visible display fields, not another app's tables or linked records."""
    from frappe.model import get_permitted_fields

    names = [row["target"] for row in rows if row["target"]]
    if not names:
        return {}
    meta = frappe.get_meta(doctype)
    if meta.issingle or meta.is_virtual:
        return {}
    permitted = set(get_permitted_fields(doctype))
    fields = []
    for key in (f"{frappe.scrub(doctype)}_code", "code", meta.title_field):
        field = meta.get_field(key) if key else None
        if (
            field
            and key in permitted
            and key not in fields
            and not field.is_virtual
            and field.fieldtype in ("Data", "Link", "Small Text", "Text")
        ):
            fields.append(key)
    if not fields:
        return {}
    labels = {}
    for doc in frappe.get_list(doctype, filters={"name": ["in", names]}, fields=["name", *fields], limit=0):
        labels[doc.name] = " · ".join(dict.fromkeys(str(doc.get(f))[:140] for f in fields if doc.get(f)))
    return labels


def owned_batch(batch: str, *, lock=False):
    doc = frappe.get_doc(BATCH, batch, for_update=lock)
    doc.check_permission("read")
    if doc.owner != frappe.session.user:
        frappe.throw(_("This batch belongs to another user."), frappe.PermissionError)
    return doc


def retry_count(counts):
    # Never infer a terminal outcome from an invisible run or an ambiguous start.
    return (
        counts.get("Failed", 0)
        if counts.keys() <= {"Failed", "Completed", "Denied", "Skipped", "Cancelled"}
        else 0
    )


@frappe.whitelist()
def progress(batch: str):
    doc = owned_batch(batch)
    counts, rows = _projection({doc.name: doc.target_doctype}, detail=True)
    labels = _document_labels(doc.target_doctype, rows)
    for row in rows:
        row["label"] = labels.get(row["target"]) or row["target"]
    return {
        "counts": counts[doc.name],
        "rows": rows,
        "retry_count": 0 if doc.retry_batch else retry_count(counts[doc.name]),
        "retry_of": doc.retry_of,
        "retry_batch": doc.retry_batch,
        "name": doc.name,
        "target_doctype": doc.target_doctype,
        "trigger_name": doc.trigger_name,
        "started_at": doc.started_at,
    }


def _batch_page(target_doctype, start):
    if start < 0:
        frappe.throw(_("Invalid page."))
    filters = {"owner": frappe.session.user}
    if target_doctype:
        filters["target_doctype"] = target_doctype
    rows = frappe.get_list(
        BATCH,
        filters=filters,
        fields=["name", "target_doctype", "trigger_name", "started_at", "item_count"],
        order_by="creation desc, name desc",
        start=start,
        limit=21,
    )
    return rows[:20], len(rows) > 20


@frappe.whitelist()
def sidebar_index(start: int = 0):
    """Lightweight personal history; don't scan batch items to render collapsed groups."""
    page, more = _batch_page("", start)
    return {"batches": page, "has_more": more}


@frappe.whitelist()
def overview(target_doctype: str = "", start: int = 0):
    """The signed-in user's history; counts use the same permission-aware projection as detail."""
    page, more = _batch_page(target_doctype, start)
    counts, _rows = _projection({r.name: r.target_doctype for r in page})
    for r in page:
        r.counts = counts[r.name]
    return {"batches": page, "has_more": more}


@frappe.whitelist()
def summaries(names):
    names = _names(names)
    batches = dict(
        frappe.get_list(
            BATCH,
            filters={"name": ["in", names], "owner": frappe.session.user},
            fields=["name", "target_doctype"],
            as_list=True,
            limit=100,
        )
    )
    return _projection(batches)[0]
