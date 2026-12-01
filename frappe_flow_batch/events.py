"""Keep the first lifecycle event native; dispatch only additional selected events here."""

import frappe
from frappe import _
from frappe.flow.triggers.triggers import CACHE_PREFIX, DOC_EVENTS
from frappe.flow.utils.system_generated import validate_immutable

from .setup import EXTRA, OPT_IN


class FlowTriggerEventsMixin:
    def _validate_event_fields(self):
        if not self.meta.has_field(EXTRA):
            return super()._validate_event_fields()
        validate_immutable(self, (EXTRA, OPT_IN))
        if self.event != "DocType Event":
            self.set(EXTRA, "")
            self.set(OPT_IN, 0)
            return super()._validate_event_fields()

        extra = self.get(EXTRA) or ""
        events = extra.split(",") if extra else []
        if events and (
            not self.doc_event
            or set(events) - DOC_EVENTS
            or self.doc_event in events
            or len(set(events)) != len(events)
        ):
            frappe.throw(_("Invalid additional Doc events."))
        if not self.doc_event and self.get(OPT_IN):
            if not self.target_doctype:
                frappe.throw(_("Select a Target DocType for a manual trigger."))
            # No native lifecycle event matches an empty doc_event. All other Flow
            # validations (agent, run_as, template, condition, ownership) still run.
            return
        return super()._validate_event_fields()


def _subscriptions():
    if not frappe.get_meta("Flow Trigger").has_field(EXTRA):
        return {}
    result = {}
    for row in frappe.get_all(
        "Flow Trigger",
        filters={"enabled": 1, "event": "DocType Event", EXTRA: ["is", "set"]},
        fields=["name", "doc_event", "target_doctype", "owner", "run_as", EXTRA],
    ):
        for event in set((row.get(EXTRA) or "").split(",")) & DOC_EVENTS:
            if event != row.doc_event:
                result.setdefault((row.target_doctype, event), []).append(row)
    return result


def dispatch_extra(doc, method=None):
    if method not in DOC_EVENTS or doc.doctype in {
        "Flow Run",
        "Flow Trigger",
        "Flow Agent",
        "Flow Tool",
        "Flow Model",
    }:
        return
    if frappe.flags.in_install or frappe.flags.in_install_db or frappe.flags.in_migrate:
        return
    # FlowTrigger.on_change/on_trash clears this prefix, including after commit/rollback.
    index = frappe.client_cache.get_value(CACHE_PREFIX + "flow_batch::extra", generator=_subscriptions)
    for trigger in index.get((doc.doctype, method), ()):
        if frappe.has_permission(doc.doctype, "read", doc, user=trigger.run_as or trigger.owner):
            frappe.enqueue(
                "frappe.flow.triggers.fire",
                enqueue_after_commit=True,
                trigger=trigger.name,
                target_doctype=doc.doctype,
                target_name=doc.name,
                deleted_doc=doc.as_dict() if method == "on_trash" else None,
            )
