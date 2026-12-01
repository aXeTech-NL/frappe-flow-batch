"""Durable selection receipts. Flow, not this app, owns the state of a running agent."""

from collections import Counter

import frappe
from frappe import _
from redis.exceptions import RedisError

BATCH = "Flow Batch"
ITEM = "Flow Batch Item"


def record_selection(target_doctype, trigger, names):
    batch = frappe.get_doc(
        doctype=BATCH, trigger_name=trigger, target_doctype=target_doctype, item_count=len(names)
    ).insert(ignore_permissions=True)
    items = []
    for index, name in enumerate(names, 1):
        item = frappe.get_doc(
            doctype=ITEM, batch=batch.name, position=index, target_name=name, delivery="Queued"
        ).insert(ignore_permissions=True)
        items.append(item)
    return batch.name, items


def job_id(item_name):
    return f"flow-batch-{item_name}"


def run_tracked_item(*, item_name, **kwargs):
    # The receipt and all items were committed before RQ could start. A retry of
    # an already acknowledged item must never create a second Flow Run.
    from frappe_flow_batch.api import run_item

    row = frappe.get_doc(ITEM, item_name, for_update=True)
    if row.delivery != "Queued":
        return row.run_name
    try:
        run = run_item(**kwargs)
    except (
        frappe.QueryDeadlockError,
        frappe.QueryTimeoutError,
        frappe.db.InternalError,
        frappe.RetryBackgroundJobError,
    ):
        raise  # Frappe handles retry; the RQ status covers exhausted retries.
    except Exception:
        # Do not commit partial Flow work. Persist a safe failure marker, then let
        # the worker log the traceback normally; never expose it in the receipt.
        frappe.db.rollback()
        frappe.db.set_value(ITEM, row.name, "delivery", "Failed")
        frappe.db.commit()
        raise
    frappe.db.set_value(ITEM, row.name, {"delivery": "Started" if run else "Skipped", "run_name": run})
    return run


def _status(row, runs):
    if row.run_name:
        return runs.get(row.run_name, "Unavailable")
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
    refs = [row.run_name for row in rows if row.run_name]
    runs = (
        dict(
            frappe.get_list(
                "Flow Run", filters={"name": ["in", refs]}, fields=["name", "status"], as_list=True, limit=0
            )
        )
        if refs
        else {}
    )
    for row in rows:
        status = _status(row, runs)
        counts[row.batch][status] += 1
        if detail:
            dt = batches[row.batch]
            readable = frappe.db.exists(dt, row.target_name) and frappe.has_permission(
                dt, "read", row.target_name
            )
            details.append(
                {
                    "position": row.position,
                    "target": row.target_name if readable else None,
                    "status": status,
                    "run": row.run_name if readable and row.run_name in runs else None,
                }
            )
    return counts, details


@frappe.whitelist()
def progress(batch: str):
    doc = frappe.get_doc(BATCH, batch)
    doc.check_permission("read")
    if doc.owner != frappe.session.user:
        frappe.throw(_("This batch belongs to another user."), frappe.PermissionError)
    counts, rows = _projection({doc.name: doc.target_doctype}, detail=True)
    return {"counts": counts[doc.name], "rows": rows}


@frappe.whitelist()
def summaries(names):
    names = frappe.parse_json(names)
    if (
        not isinstance(names, list)
        or not 1 <= len(names) <= 100
        or not all(isinstance(n, str) for n in names)
    ):
        frappe.throw(_("Invalid batch selection."))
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
