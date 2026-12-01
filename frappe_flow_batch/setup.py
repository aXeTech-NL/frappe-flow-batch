import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields, delete_custom_fields

# Preserve the preview's manual opt-in values on upgrade.
OPT_IN = "custom_flow_batch_allow_manual"
EXTRA = "custom_flow_batch_extra_events"
PICKER = "custom_flow_batch_event_picker"


def install():
    meta = frappe.get_meta("Flow Trigger")
    if meta.has_field(OPT_IN) and not meta.has_field(EXTRA):
        # The checkbox preview ignored these opt-ins; do not activate them on upgrade.
        frappe.db.set_value("Flow Trigger", {OPT_IN: 1, "doc_event": "on_trash"}, OPT_IN, 0)
        frappe.db.set_value("Flow Trigger", {OPT_IN: 1, "event": "Scheduled"}, OPT_IN, 0)
    create_custom_fields(
        {
            "Flow Trigger": [
                {
                    "fieldname": OPT_IN,
                    "fieldtype": "Check",
                    "label": "Allow manual runs from Desk",
                    "default": "0",
                    "hidden": 1,
                    "insert_after": "doc_event",
                },
                {
                    "fieldname": EXTRA,
                    "fieldtype": "Data",
                    "label": "Additional Doc events",
                    "hidden": 1,
                    "insert_after": OPT_IN,
                },
                {
                    "fieldname": PICKER,
                    "fieldtype": "HTML",
                    "label": "Doc events",
                    "insert_after": EXTRA,
                    "depends_on": "eval:doc.event === 'DocType Event'",
                },
            ]
        }
    )


def uninstall():
    delete_custom_fields({"Flow Trigger": [PICKER, EXTRA, OPT_IN]})
