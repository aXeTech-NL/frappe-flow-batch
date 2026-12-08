"""Site-wide admission control for manual batch runs. No worker waits for an agent."""

from functools import partial
from time import monotonic, sleep

import frappe
from redis.exceptions import RedisError

from . import api, history
from .flow_batch.doctype.flow_batch_settings.flow_batch_settings import SETTINGS, limits

TERMINAL = {"Completed", "Denied", "Failed"}


def on_run_update(doc, method=None):
    """Flow records a finished turn with Flow Run.save(); a pause still occupies a slot."""
    if doc.source == "Trigger" and doc.status in TERMINAL and doc.has_value_changed("status"):
        frappe.db.after_commit.add(partial(_wake_if_reserved, doc.name))


def _wake_if_reserved(run_name):
    # Inspect the committed receipt, not the callback's pre-sync DB snapshot. No
    # slot is released here: the normal dispatcher owns admission under its gate.
    if frappe.db.exists(history.ITEM, {"slot_held": 1, "run_name": run_name}):
        try:
            frappe.enqueue("frappe_flow_batch.dispatch.dispatch")
        except RedisError, frappe.QueueOverloaded:
            # Completion is already durable; the scheduler can pick up the backlog.
            frappe.logger().warning("Could not queue Flow Batch refill for %s", run_name, exc_info=True)


def _lock_admission():
    frappe.db.get_value("DocType", SETTINGS, "name", for_update=True)


@frappe.whitelist(methods=["POST"])
def cancel_batch(batch: str):
    """Cancel unreserved work only. Never interrupt a session or free an uncertain slot."""
    doc = history.owned_batch(batch)
    _lock_admission()
    # The same gate guards Waiting -> Starting. A repeated request is a no-op;
    # legacy RQ jobs also check delivery under a row lock before moving Queued -> Waiting.
    frappe.db.set_value(
        history.ITEM,
        {
            "batch": doc.name,
            "delivery": ["in", ["Waiting", "Queued"]],
            "slot_held": 0,
            "run_name": ["is", "not set"],
        },
        "delivery",
        "Cancelled",
    )


def claim_one():
    """Lock one site-local gate, reclaim finished slots, then reserve one waiting receipt.

    Callers commit before contacting Flow. Locking reads see the current reservations even
    when another dispatcher committed while this transaction was waiting for the gate.
    """
    _lock_admission()
    item = frappe.qb.DocType(history.ITEM)
    held = (
        frappe.qb.from_(item)
        .select(item.name, item.run_name)
        .where(item.slot_held == 1)
        .for_update()
        .run(as_dict=True)
    )
    refs = [row.run_name for row in held if row.run_name]
    ended = (
        set(
            frappe.get_all(
                "Flow Run",
                filters={"name": ["in", refs], "status": ["in", list(TERMINAL)]},
                pluck="name",
                limit=0,
            )
        )
        if refs
        else set()
    )
    busy = len(held)
    for row in held:
        if row.run_name in ended:
            frappe.db.set_value(history.ITEM, row.name, "slot_held", 0, update_modified=False)
            busy -= 1
    if busy >= limits().max_parallel_runs:
        return None
    rows = (
        frappe.qb.from_(item)
        .select(item.name)
        .where(item.delivery == "Waiting")
        .orderby(item.creation, item.batch, item.position)
        .limit(1)
        .for_update()
        .run()
    )
    if rows:
        name = rows[0][0]
        frappe.db.set_value(history.ITEM, name, {"delivery": "Starting", "slot_held": 1})
        return name


def start_claimed(name):
    """Internal worker only. Never accept execution identity or trigger version from a client."""
    from frappe.flow.triggers import fire

    row = frappe.get_doc(history.ITEM, name, for_update=True)
    if row.delivery != "Starting" or not row.slot_held:
        return
    batch = frappe.get_doc(history.BATCH, row.batch)
    prior = frappe.session.user
    attempted = False
    try:
        frappe.set_user(batch.owner)
        api._check_trigger(batch.trigger_name, batch.target_doctype, batch.trigger_revision, lock=True)
        attempted = True
        run = fire(
            trigger=batch.trigger_name, target_doctype=batch.target_doctype, target_name=row.target_name
        )
        frappe.db.set_value(
            history.ITEM,
            name,
            {
                "delivery": "Started" if run else "Skipped",
                "run_name": run,
                "slot_held": int(bool(run)),
            },
        )
    except Exception:  # noqa: BLE001 -- persist an uncertain start and log the worker traceback
        frappe.db.rollback()
        # If fire contacted the daemon before failing, retrying or freeing capacity could
        # overbook the model. Never replay an ambiguous launch automatically.
        frappe.db.set_value(
            history.ITEM,
            name,
            {
                "delivery": "Unknown" if attempted else "Failed",
                "slot_held": int(attempted),
            },
        )
        frappe.log_error(title="Flow Batch start failed", reference_doctype=history.ITEM, reference_name=name)
    finally:
        frappe.set_user(prior)


def reserve():
    """Retry only admission, never an external start. Each retry gets a fresh DB snapshot."""
    for attempt in range(5):
        try:
            name = claim_one()
            frappe.db.commit()
            return name
        except frappe.QueryDeadlockError, frappe.QueryTimeoutError:
            frappe.db.rollback()
            if attempt == 4:
                raise
            sleep(0.05 * (attempt + 1))


def dispatch():
    # Submission kicks this immediately; the site scheduler refills freed capacity, even
    # with all browsers closed. Keep each default-queue job short and each claim durable.
    until = monotonic() + 45
    while monotonic() < until:
        name = reserve()
        if not name:
            return
        start_claimed(name)
        frappe.db.commit()


def release_uncertain(item_name: str):
    """Bench operator recovery ONLY after stopping workers and ruling out a live daemon run."""
    row = frappe.get_doc(history.ITEM, item_name, for_update=True)
    if row.slot_held and not row.run_name and row.delivery in {"Unknown", "Starting"}:
        frappe.db.set_value(history.ITEM, row.name, {"slot_held": 0, "delivery": "Failed"})
    else:
        frappe.throw("Not an unlinked, uncertain batch start.")
