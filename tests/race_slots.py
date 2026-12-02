"""Opt-in regression, from bench/sites with the Bench interpreter. Disposable idle site ONLY.

Usage: ../env/bin/python ../apps/frappe_flow_batch/tests/race_slots.py TEST_SITE
Requires allow_tests, paused/disabled scheduler, idle workers and the default two slots.
Creates and removes a synthetic 1000-item receipt. Never invokes a trigger or enqueues a job.
"""

import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import frappe
from frappe_flow_batch import dispatch, history
from frappe_flow_batch.flow_batch.doctype.flow_batch_settings.flow_batch_settings import limits


def main(site):
    def connect():
        frappe.init(site=site, sites_path=str(Path.cwd()))
        frappe.connect()
        frappe.set_user("Administrator")

    barrier = Barrier(8)

    def race(_):
        connect()
        try:
            frappe.db.count(history.ITEM)  # open a snapshot before the other sessions claim
            barrier.wait(timeout=20)
            return dispatch.reserve()
        finally:
            frappe.destroy()

    connect()
    try:
        if not (
            frappe.conf.allow_tests
            and (
                frappe.conf.pause_scheduler
                or not frappe.db.get_single_value("System Settings", "enable_scheduler")
            )
        ):
            raise RuntimeError("Use a disposable test site with scheduler disabled")
        if (
            limits().max_parallel_runs != 2
            or frappe.db.exists(history.ITEM, {"slot_held": 1})
            or frappe.db.exists(history.ITEM, {"delivery": "Waiting"})
        ):
            raise RuntimeError("Expected an idle test site with two slots")
        batch = history.record_selection(
            "ToDo", "TEST-NO-TRIGGER", [f"fake-{i}" for i in range(1000)], "test"
        )
        frappe.db.commit()
        try:
            with ThreadPoolExecutor(8) as pool:
                claims = list(pool.map(race, range(8)))
            assert len(set(filter(None, claims))) == sum(map(bool, claims)) == 2, claims
            assert frappe.db.count(history.ITEM, {"batch": batch, "delivery": "Waiting"}) == 998
            print("PASS: eight simultaneous admissions, two slots held, 998 documents waiting")
        finally:
            frappe.db.delete(history.ITEM, {"batch": batch})
            frappe.db.delete(history.BATCH, {"name": batch})
            frappe.db.commit()
    finally:
        frappe.destroy()


if __name__ == "__main__":
    main(sys.argv[1])
