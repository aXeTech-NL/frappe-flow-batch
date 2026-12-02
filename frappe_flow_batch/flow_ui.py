"""Select the app-owned island only on this site's full-page Flow route."""

import frappe
from frappe.utils import get_assets_json

ISLAND = "frappe_flow_batch.chat"


def island_assets():
    assets = get_assets_json()
    return assets.get(f"{ISLAND}.island.js"), assets.get(f"{ISLAND}.island.css")


def update_context(context):
    # Frappe has already authenticated the request and prepared its normal Flow boot.
    if not context.get("island_js") or not (boot := (context.get("boot") or {}).get("flow_boot")):
        return
    js, css = island_assets()
    if js and css:
        context.island_js, context.island_css = js, css
        boot["batch_history"] = bool(frappe.has_permission("Flow Batch", "read"))
        boot["batch_settings"] = bool(frappe.has_permission("Flow Batch Settings", "write"))
        boot["batch_events"] = bool(
            frappe.get_meta("Flow Trigger").has_field("custom_flow_batch_extra_events")
        )
