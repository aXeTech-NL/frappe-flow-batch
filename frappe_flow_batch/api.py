"""Desk selects the documents; native Flow renders, evaluates and runs the trigger."""

import json

import frappe
from frappe import _

from .setup import OPT_IN

MAX_SELECTED = 25
# A deleted-document snapshot cannot be reconstructed by selecting a live row.
LIVE_EVENTS = ("after_insert", "on_update", "on_submit", "on_cancel")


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
        "doc_event": ["in", LIVE_EVENTS],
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
        and doc.doc_event in LIVE_EVENTS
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
    if not isinstance(names, list) or not 1 <= len(names) <= MAX_SELECTED:
        frappe.throw(_("Select between 1 and {0} documents.").format(MAX_SELECTED))
    if any(not isinstance(n, str) or not n.strip() for n in names):
        frappe.throw(_("Invalid document selection."))
    return list(dict.fromkeys(names))


@frappe.whitelist(methods=["POST"])
def enqueue_selection(trigger: str, target_doctype: str, names, expected_modified: str):
    names = _selection(names)
    _check_trigger(trigger, target_doctype, expected_modified)
    if len(names) > 1 and not frappe.db.get_value("User", frappe.session.user, "bulk_actions"):
        frappe.throw(_("Bulk actions are not enabled for your user."), frappe.PermissionError)
    # Reject the entire request before scheduling any document if one is inaccessible.
    for name in names:
        frappe.get_doc(target_doctype, name).check_permission("read")
    for name in names:
        frappe.enqueue(
            "frappe_flow_batch.api.run_item",
            enqueue_after_commit=True,
            trigger=trigger,
            target_doctype=target_doctype,
            target_name=name,
            expected_modified=expected_modified,
            requested_by=frappe.session.user,
        )
    return {"queued": len(names)}


def run_item(*, trigger, target_doctype, target_name, expected_modified, requested_by):
    # Frappe's job runner restores the submitting user. Never accept a client-supplied run_as.
    if frappe.session.user != requested_by:
        frappe.throw(_("Unexpected job user."), frappe.PermissionError)
    _check_trigger(trigger, target_doctype, expected_modified, lock=True)
    # fire() rechecks the target read permission, applies field-level permissions,
    # evaluates the condition and sets the Flow Run reference to this exact record.
    from frappe.flow.triggers import fire

    return fire(trigger=trigger, target_doctype=target_doctype, target_name=target_name)
