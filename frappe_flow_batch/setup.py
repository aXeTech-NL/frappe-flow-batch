from frappe.custom.doctype.custom_field.custom_field import (
    create_custom_fields,
    delete_custom_fields,
)

OPT_IN = "custom_flow_batch_allow_manual"


def install():
    create_custom_fields(
        {
            "Flow Trigger": [
                {
                    "fieldname": OPT_IN,
                    "fieldtype": "Check",
                    "label": "Allow manual runs from Desk",
                    "description": (
                        "Also allow manual runs on selected documents. The normal event stays active. "
                        "Trigger sessions auto-approve tools."
                    ),
                    "default": "0",
                    "insert_after": "doc_event",
                    "depends_on": "eval:doc.event === 'DocType Event' && doc.doc_event !== 'on_trash'",
                }
            ]
        }
    )


def uninstall():
    delete_custom_fields({"Flow Trigger": [OPT_IN]})
