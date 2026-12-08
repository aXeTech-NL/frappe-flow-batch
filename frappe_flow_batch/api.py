"""Desk selects the documents; native Flow renders, evaluates and runs the trigger."""

import json

import frappe
from frappe import _

from . import history
from .flow_batch.doctype.flow_batch_settings.flow_batch_settings import limits
from .flow_ui import island_assets
from .setup import OPT_IN


def _actor_allowed():
    user = frappe.session.user
    return user != "Guest" and bool({"System Manager", "Flow User"}.intersection(frappe.get_roles(user)))


def _choices(target_doctype=None):
    if not _actor_allowed() or not frappe.get_meta("Flow Trigger").has_field(OPT_IN):
        return []
    filters = {
        OPT_IN: 1,
        "enabled": 1,
        "event": "DocType Event",
    }
    if target_doctype:
        filters["target_doctype"] = target_doctype
    rows = frappe.get_list(
        "Flow Trigger",
        filters=filters,
        fields=[
            "name",
            "title",
            "target_doctype",
            "agent",
            "owner",
            "run_as",
            "modified",
        ],
        order_by="name asc",
        limit_page_length=0,
    )
    return [
        r
        for r in rows
        if (r.run_as or r.owner) == frappe.session.user
        and frappe.has_permission("Flow Agent", "read", r.agent)
    ]


def boot_session(bootinfo):
    bootinfo.flow_batch_doctypes = sorted({r.target_doctype for r in _choices() if r.target_doctype})
    bootinfo.flow_batch_in_flow = bool(frappe.has_permission("Flow Session", "read") and all(island_assets()))
    bootinfo.flow_batch_status_doctypes = []
    if _actor_allowed() and frappe.db.table_exists(history.BATCH):
        bootinfo.flow_batch_status_doctypes = frappe.get_list(
            history.BATCH,
            filters={"owner": frappe.session.user},
            pluck="target_doctype",
            group_by="target_doctype",
            order_by="target_doctype asc",
            limit=0,
        )


@frappe.whitelist()
def selection_limits():
    if not _actor_allowed():
        frappe.throw(_("Not permitted to run Flow triggers."), frappe.PermissionError)
    return limits()


@frappe.whitelist()
def choices(target_doctype: str):
    result = []
    for r in _choices(target_doctype):
        agent = frappe.get_doc("Flow Agent", r.agent)
        if agent.enabled:
            result.append(
                {
                    "name": r.name,
                    "title": r.title,
                    "agent": r.agent,
                    "skills": [s["name"] for s in agent.visible_skills()],
                    "modified": str(r.modified),
                }
            )
    return result


def _check_trigger(trigger, target_doctype, expected_modified, *, lock=False):
    if not _actor_allowed() or not frappe.db.get_value("User", frappe.session.user, "enabled"):
        frappe.throw(_("Not permitted to run Flow triggers."), frappe.PermissionError)
    doc = frappe.get_doc("Flow Trigger", trigger, for_update=lock)
    doc.check_permission("read")
    if not (
        doc.enabled
        and doc.get(OPT_IN)
        and doc.event == "DocType Event"
        and doc.target_doctype == target_doctype
        and (doc.run_as or doc.owner) == frappe.session.user
    ):
        frappe.throw(
            _("This trigger is not available for this selection."),
            frappe.PermissionError,
        )
    frappe.has_permission("Flow Agent", "read", doc.agent, throw=True)
    if str(doc.modified) != expected_modified:
        frappe.throw(_("The trigger changed. Review it before starting a new run."))


def _selection(names):
    if isinstance(names, str):
        try:
            names = json.loads(names)
        except json.JSONDecodeError:
            frappe.throw(_("Invalid document selection."))
    maximum = limits().max_selection
    if not isinstance(names, list) or not 1 <= len(names) <= maximum:
        frappe.throw(_("Select between 1 and {0} documents.").format(maximum))
    if any(not isinstance(n, str) or not n.strip() for n in names):
        frappe.throw(_("Invalid document selection."))
    return list(dict.fromkeys(names))


@frappe.whitelist()
def preview_retry(batch: str):
    doc = history.owned_batch(batch)
    counts, _rows = history._projection({doc.name: doc.target_doctype})
    count = history.retry_count(counts[doc.name])
    if doc.retry_batch or not count:
        frappe.throw(_("There are no failed items available to retry."))
    trigger = next((t for t in choices(doc.target_doctype) if t["name"] == doc.trigger_name), None)
    if not trigger:
        frappe.throw(_("This trigger is no longer available."), frappe.PermissionError)
    return {
        "count": count,
        "trigger": trigger["name"],
        "agent": trigger["agent"],
        "revision": trigger["modified"],
        "changed": trigger["modified"] != doc.trigger_revision,
    }


@frappe.whitelist(methods=["POST"])
def retry_failed(batch: str, expected_modified: str):
    # Serialize repeat confirmations from multiple tabs. The original items and
    # run links are immutable; the new receipt and both links commit together.
    doc = history.owned_batch(batch, lock=True)
    if doc.retry_batch:
        return {"batch": doc.retry_batch, "queued": 0}
    counts, rows = history._projection({doc.name: doc.target_doctype}, detail=True)
    if not history.retry_count(counts[doc.name]):
        frappe.throw(_("There are no failed items available to retry."))
    names = [row["target"] for row in rows if row["status"] == "Failed"]
    if None in names:
        frappe.throw(_("One or more failed documents are no longer accessible."), frappe.PermissionError)
    receipt = enqueue_selection(doc.trigger_name, doc.target_doctype, names, expected_modified)
    frappe.db.set_value(history.BATCH, doc.name, "retry_batch", receipt["batch"])
    frappe.db.set_value(history.BATCH, receipt["batch"], "retry_of", doc.name)
    return receipt


@frappe.whitelist(methods=["POST"])
def enqueue_selection(trigger: str, target_doctype: str, names, expected_modified: str):
    names = _selection(names)
    _check_trigger(trigger, target_doctype, expected_modified)
    if len(names) > 1 and not frappe.db.get_value("User", frappe.session.user, "bulk_actions"):
        frappe.throw(_("Bulk actions are not enabled for your user."), frappe.PermissionError)
    # Reject the entire request before scheduling any document if one is inaccessible.
    for name in names:
        frappe.get_doc(target_doctype, name).check_permission("read")
    batch = history.record_selection(target_doctype, trigger, names, expected_modified)
    frappe.enqueue("frappe_flow_batch.dispatch.dispatch", enqueue_after_commit=True)
    return {"queued": len(names), "batch": batch}
