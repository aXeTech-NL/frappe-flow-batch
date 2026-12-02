"""Count in-flight v0.1.0 receipts against capacity on upgrade, without launching work."""

import frappe


def execute():
    item, run = [frappe.qb.DocType(dt) for dt in ("Flow Batch Item", "Flow Run")]
    active = frappe.qb.from_(run).select(run.name).where(run.status.isin(["Running", "Paused"]))
    frappe.qb.update(item).set(item.slot_held, 1).where(
        (item.delivery == "Started") & item.run_name.isin(active)
    ).run()
