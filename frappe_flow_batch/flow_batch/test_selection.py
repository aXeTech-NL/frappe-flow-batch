import json
from unittest.mock import patch

import frappe
from frappe.flow.doctype.flow_agent.flow_agent import FlowAgent
from frappe.flow.triggers import dispatch as dispatch_event
from frappe.tests import IntegrationTestCase

from frappe_flow_batch import api, dispatch, history
from frappe_flow_batch.events import DOC_EVENTS, dispatch_extra
from frappe_flow_batch.flow_batch.doctype.flow_batch_settings.flow_batch_settings import SETTINGS, limits
from frappe_flow_batch.setup import EXTRA, OPT_IN


class TestSelection(IntegrationTestCase):
    def setUp(self):
        self.docs = [
            frappe.get_doc(doctype="ToDo", description=text).insert().name for text in ("one", "two")
        ]
        self.model = frappe.get_doc(
            doctype="Flow Model",
            title="Batch test model",
            model_id="openai/gpt-4o-mini",
            enabled=1,
        ).insert()
        agent = frappe.get_doc(
            doctype="Flow Agent",
            title="Batch test agent",
            model=self.model.name,
            instructions="Review.",
            enabled=1,
        ).insert()
        self.trigger = frappe.get_doc(
            {
                "doctype": "Flow Trigger",
                "title": "Batch test trigger",
                "agent": agent.name,
                "enabled": 1,
                "event": "DocType Event",
                "doc_event": "on_update",
                "target_doctype": "ToDo",
                "prompt_template": "Review {{ doc.name }}",
                OPT_IN: 1,
            }
        ).insert()
        self.args = {
            "trigger": self.trigger.name,
            "target_doctype": "ToDo",
            "expected_modified": str(self.trigger.modified),
        }

    def tearDown(self):
        frappe.set_user("Administrator")
        frappe.db.rollback()

    def test_selected_documents_reach_native_flow(self):
        choices = api.choices("ToDo")
        self.assertIn(self.trigger.name, [t["name"] for t in choices])
        with patch("frappe.enqueue") as enqueue:
            receipt = api.enqueue_selection(names=json.dumps([*self.docs, self.docs[0]]), **self.args)
            self.assertEqual(receipt["queued"], 2)
            self.assertEqual(history.progress(receipt["batch"])["counts"], {"Queued": 2})
        with patch.object(FlowAgent, "run", return_value=frappe._dict(name="mock-run")) as run:
            enqueue.assert_called_once_with("frappe_flow_batch.dispatch.dispatch", enqueue_after_commit=True)
            for name in self.docs:
                item = dispatch.claim_one()
                dispatch.start_claimed(item)
                self.assertEqual(frappe.db.get_value(history.ITEM, item, "run_name"), "mock-run")
                self.assertEqual(run.call_args.args[0], f"Review {name}")
                self.assertEqual(run.call_args.kwargs["reference_name"], name)
                self.assertEqual(run.call_args.kwargs["source"], "Trigger")

    def test_separate_receipts_and_native_run_progress(self):
        with patch("frappe.enqueue"):
            first = api.enqueue_selection(names=self.docs, **self.args)["batch"]
            second = api.enqueue_selection(names=self.docs[:1], **self.args)["batch"]
        self.assertNotEqual(first, second)
        index = history.sidebar_index()["batches"]
        self.assertEqual([(r.name, r.item_count) for r in index[:2]], [(second, 1), (first, 2)])
        self.assertEqual(index[0].trigger_name, self.trigger.name)
        overview = history.overview("ToDo")["batches"]
        self.assertEqual([r.name for r in overview[:2]], [second, first])
        self.assertEqual(overview[0].counts, {"Queued": 1})
        self.assertNotIn(first, [r.name for r in history.overview("User")["batches"]])

        def badges():
            return history.row_statuses("ToDo", self.docs + ["not-selected"])

        self.assertEqual(
            badges(),
            {
                self.docs[0]: {"batch": second, "status": "Queued"},
                self.docs[1]: {"batch": first, "status": "Queued"},
            },
        )
        # An older active batch outranks a newer, already skipped submission.
        frappe.db.set_value(history.ITEM, {"batch": second}, "delivery", "Skipped")
        self.assertEqual(badges()[self.docs[0]], {"batch": first, "status": "Queued"})
        item = dispatch.claim_one()
        session = frappe.get_doc(doctype="Flow Session", agent=self.trigger.agent).insert(
            ignore_permissions=True
        )
        run = frappe.get_doc(
            doctype="Flow Run", session=session.name, source="Trigger", status="Running"
        ).insert(ignore_permissions=True)
        with patch.object(FlowAgent, "run", return_value=run) as start:
            dispatch.start_claimed(item)
            dispatch.start_claimed(item)
            start.assert_called_once()
        linked, waiting = history.progress(first)["rows"]
        self.assertEqual((linked["run"], linked["session"]), (run.name, session.name))
        self.assertIsNone(waiting["session"])
        has_permission = frappe.has_permission
        with patch.object(
            frappe,
            "has_permission",
            side_effect=lambda dt, *args, **kwargs: (
                False if dt == "Flow Session" else has_permission(dt, *args, **kwargs)
            ),
        ):
            linked = history.progress(first)["rows"][0]
            self.assertEqual(linked["run"], run.name)
            self.assertIsNone(linked["session"])
        self.assertEqual(badges()[self.docs[0]], {"batch": first, "status": "Running"})
        frappe.db.set_value("Flow Run", run.name, "status", "Completed")
        self.assertEqual(
            history.summaries([first, second]), {first: {"Completed": 1, "Queued": 1}, second: {"Skipped": 1}}
        )
        with patch("frappe.flow.triggers.fire", return_value=None):
            dispatch.start_claimed(dispatch.claim_one())
        self.assertEqual(history.progress(first)["counts"], {"Completed": 1, "Skipped": 1})
        self.assertEqual(badges()[self.docs[0]], {"batch": second, "status": "Skipped"})

    def test_failed_start_survives_worker_rollback(self):
        with patch("frappe.enqueue"):
            batch = api.enqueue_selection(names=self.docs[:1], **self.args)["batch"]
        item = dispatch.claim_one()
        # In production the receipt was committed in the HTTP request. Model a
        # separate worker transaction with a savepoint, without committing fixtures.
        frappe.db.savepoint("worker_start")
        rollback = frappe.db.rollback
        with (
            patch.object(frappe.db, "rollback", side_effect=lambda: rollback(save_point="worker_start")),
            patch("frappe.flow.triggers.fire", side_effect=ValueError("private agent error")),
        ):
            dispatch.start_claimed(item)
        row = history.progress(batch)["rows"][0]
        self.assertEqual(row["status"], "Unknown")
        self.assertEqual(frappe.db.get_value(history.ITEM, item, "slot_held"), 1)
        dispatch.release_uncertain(item)
        self.assertEqual(frappe.db.get_value(history.ITEM, item, "slot_held"), 0)
        self.assertIsNone(row["run"])
        self.assertNotIn("private agent error", str(row))

    def test_limits_are_site_settings_and_shared_across_batches(self):
        settings = frappe.get_doc(SETTINGS)
        for invalid in (0, -1):
            settings.max_parallel_runs = invalid
            with self.assertRaises(frappe.ValidationError):
                settings.validate()
        settings.max_selection, settings.max_parallel_runs = 1000, 1
        settings.save()
        names = [str(n) for n in range(1000)]
        self.assertEqual(api._selection(names), names)
        with self.assertRaises(frappe.ValidationError):
            api._selection(names + ["extra"])
        with patch("frappe.enqueue"):
            first = api.enqueue_selection(names=self.docs[:1], **self.args)["batch"]
            second = api.enqueue_selection(names=self.docs[1:], **self.args)["batch"]
        item = dispatch.claim_one()
        self.assertEqual(frappe.db.get_value(history.ITEM, item, "batch"), first)
        self.assertIsNone(dispatch.claim_one())  # reserved before launch
        session = frappe.get_doc(doctype="Flow Session", agent=self.trigger.agent).insert(
            ignore_permissions=True
        )
        run = frappe.get_doc(
            doctype="Flow Run", session=session.name, source="Trigger", status="Running"
        ).insert(ignore_permissions=True)
        with patch.object(FlowAgent, "run", return_value=run):
            dispatch.start_claimed(item)
        self.assertIsNone(dispatch.claim_one())  # worker finished; agent still running
        frappe.db.set_value("Flow Run", run.name, "status", "Paused")
        self.assertIsNone(dispatch.claim_one())
        frappe.db.set_value("Flow Run", run.name, "status", "Completed")
        self.assertEqual(frappe.db.get_value(history.ITEM, dispatch.claim_one(), "batch"), second)
        self.assertEqual(limits().max_parallel_runs, 1)

    def test_reject_entire_invalid_selection(self):
        with patch("frappe.enqueue") as enqueue:
            for names in ([], self.docs * 13, [1]):
                with self.assertRaises(frappe.ValidationError):
                    api.enqueue_selection(names=names, **self.args)
            with self.assertRaises(frappe.DoesNotExistError):
                api.enqueue_selection(names=[self.docs[0], "not-a-real-todo"], **self.args)
            enqueue.assert_not_called()

    def test_deny_unapproved_mismatched_and_cross_user_triggers(self):
        for field, value in [
            (OPT_IN, 0),
            ("target_doctype", "User"),
            ("run_as", "somebody@example.com"),
            ("enabled", 0),
            ("event", "Scheduled"),
        ]:
            with self.subTest(field=field), patch("frappe.enqueue") as enqueue:
                frappe.db.set_value(
                    "Flow Trigger",
                    self.trigger.name,
                    field,
                    value,
                    update_modified=False,
                )
                with self.assertRaises(frappe.PermissionError):
                    api.enqueue_selection(names=self.docs, **self.args)
                enqueue.assert_not_called()
                frappe.db.set_value(
                    "Flow Trigger",
                    self.trigger.name,
                    field,
                    self.trigger.get(field),
                    update_modified=False,
                )

    def test_manual_only_never_matches_lifecycle_events(self):
        self.trigger.doc_event = ""
        self.trigger.save()
        self.args["expected_modified"] = str(self.trigger.modified)
        target = frappe.get_doc("ToDo", self.docs[0])
        with patch("frappe.enqueue") as enqueue:
            for event in DOC_EVENTS:
                dispatch_event(target, event)
                dispatch_extra(target, event)
            enqueue.assert_not_called()
            self.assertEqual(api.enqueue_selection(names=[target.name], **self.args)["queued"], 1)

    def test_mixed_events_match_exactly_once_and_can_be_removed(self):
        self.trigger.set(EXTRA, "on_submit,on_trash")
        self.trigger.save()
        target = frappe.get_doc("ToDo", self.docs[0])
        for event in DOC_EVENTS:
            with self.subTest(event=event), patch("frappe.enqueue") as enqueue:
                dispatch_event(target, event)
                dispatch_extra(target, event)
                self.assertEqual(enqueue.call_count, int(event in ("on_update", "on_submit", "on_trash")))
                if event == "on_trash":
                    self.assertEqual(enqueue.call_args.kwargs["deleted_doc"]["name"], target.name)
        self.trigger.set(EXTRA, "")
        self.trigger.save()
        with patch("frappe.enqueue") as enqueue:
            dispatch_extra(target, "on_submit")
            enqueue.assert_not_called()
        self.trigger.doc_event = ""
        self.trigger.set(OPT_IN, 0)
        with self.assertRaises(frappe.ValidationError):
            self.trigger.save()

    def test_requester_must_have_flow_access_and_read_every_record(self):
        user = (
            frappe.get_doc(
                {
                    "doctype": "User",
                    "email": "batch-reader@example.invalid",
                    "first_name": "Reader",
                    "send_welcome_email": 0,
                    "roles": [{"role": "Flow User"}],
                }
            )
            .insert()
            .name
        )
        frappe.db.set_value("ToDo", self.docs[0], "allocated_to", user)
        frappe.db.set_value(
            "Flow Trigger", self.trigger.name, {"owner": user, "run_as": user}, update_modified=False
        )
        frappe.set_user(user)
        with patch("frappe.enqueue") as enqueue:
            with self.assertRaises(frappe.PermissionError):
                api.enqueue_selection(names=self.docs, **self.args)
            enqueue.assert_not_called()
            receipt = api.enqueue_selection(names=self.docs[:1], **self.args)
            self.assertEqual(receipt["queued"], 1)
            batch = receipt["batch"]
            self.assertEqual(history.progress(batch)["rows"][0]["target"], self.docs[0])
            frappe.db.set_value("ToDo", self.docs[0], "allocated_to", None)
            hidden = history.progress(batch)["rows"][0]
            self.assertIsNone(hidden["target"])
            self.assertIsNone(hidden["label"])
            self.assertIsNone(hidden["session"])
            self.assertEqual(history.row_statuses("ToDo", self.docs), {})
            frappe.set_user("Administrator")
            item = dispatch.claim_one()
            with patch.object(FlowAgent, "run") as run:
                dispatch.start_claimed(item)
                run.assert_not_called()  # revoked owner access, despite Administrator worker
            self.assertEqual(frappe.db.get_value(history.ITEM, item, "delivery"), "Skipped")
            self.assertEqual(frappe.session.user, "Administrator")
            self.assertNotIn(batch, [b.name for b in history.sidebar_index()["batches"]])
            self.assertEqual(history.summaries([batch]), {})
            self.assertEqual(history.row_statuses("ToDo", self.docs), {})
            with self.assertRaises(frappe.PermissionError):
                history.progress(batch)
            frappe.set_user("Guest")
            with self.assertRaises(frappe.PermissionError):
                api.enqueue_selection(names=self.docs[:1], **self.args)
            enqueue.assert_called_once()

    def test_worker_rechecks_trigger_and_native_condition(self):
        with patch("frappe.enqueue"):
            api.enqueue_selection(names=self.docs, **self.args)
        frappe.db.set_value(
            "Flow Trigger",
            self.trigger.name,
            "condition",
            "False",
            update_modified=False,
        )
        with patch.object(FlowAgent, "run") as run:
            item = dispatch.claim_one()
            dispatch.start_claimed(item)
            self.assertEqual(frappe.db.get_value(history.ITEM, item, "delivery"), "Skipped")
            run.assert_not_called()
        frappe.db.set_value("Flow Trigger", self.trigger.name, OPT_IN, 0)
        item = dispatch.claim_one()
        frappe.db.savepoint("before_rejected")
        rollback = frappe.db.rollback
        with patch.object(frappe.db, "rollback", side_effect=lambda: rollback(save_point="before_rejected")):
            dispatch.start_claimed(item)
        self.assertEqual(frappe.db.get_value(history.ITEM, item, ["delivery", "slot_held"]), ("Failed", 0))
