import json
from unittest.mock import patch

import frappe
from frappe.flow.doctype.flow_agent.flow_agent import FlowAgent
from frappe.flow.triggers import dispatch
from frappe.tests import IntegrationTestCase

from frappe_flow_batch import api, history
from frappe_flow_batch.events import DOC_EVENTS, dispatch_extra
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
            for call, name in zip(enqueue.call_args_list, self.docs, strict=True):
                args = call.kwargs.copy()
                self.assertTrue(args.pop("enqueue_after_commit"))
                self.assertEqual(args.pop("job_id"), history.job_id(args["item_name"]))
                self.assertEqual(history.run_tracked_item(**args), "mock-run")
                self.assertEqual(run.call_args.args[0], f"Review {name}")
                self.assertEqual(run.call_args.kwargs["reference_name"], name)
                self.assertEqual(run.call_args.kwargs["source"], "Trigger")

    def test_separate_receipts_and_native_run_progress(self):
        with patch("frappe.enqueue") as jobs:
            first = api.enqueue_selection(names=self.docs, **self.args)["batch"]
            second = api.enqueue_selection(names=self.docs[:1], **self.args)["batch"]
        self.assertNotEqual(first, second)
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
        args = jobs.call_args_list[0].kwargs.copy()
        for k in ("enqueue_after_commit", "job_id"):
            args.pop(k)
        session = frappe.get_doc(doctype="Flow Session", agent=self.trigger.agent).insert(
            ignore_permissions=True
        )
        run = frappe.get_doc(
            doctype="Flow Run", session=session.name, source="Trigger", status="Running"
        ).insert(ignore_permissions=True)
        with patch.object(FlowAgent, "run", return_value=run) as start:
            history.run_tracked_item(**args)
            history.run_tracked_item(**args)
            start.assert_called_once()
        self.assertEqual(history.progress(first)["rows"][0]["run"], run.name)
        self.assertEqual(badges()[self.docs[0]], {"batch": first, "status": "Running"})
        frappe.db.set_value("Flow Run", run.name, "status", "Completed")
        self.assertEqual(
            history.summaries([first, second]), {first: {"Completed": 1, "Queued": 1}, second: {"Skipped": 1}}
        )
        with patch("frappe_flow_batch.api.run_item", return_value=None):
            args["item_name"] = jobs.call_args_list[1].kwargs["item_name"]
            history.run_tracked_item(**args)
        self.assertEqual(history.progress(first)["counts"], {"Completed": 1, "Skipped": 1})
        self.assertEqual(badges()[self.docs[0]], {"batch": second, "status": "Skipped"})

    def test_failed_start_survives_worker_rollback(self):
        with patch("frappe.enqueue") as jobs:
            batch = api.enqueue_selection(names=self.docs[:1], **self.args)["batch"]
        args = jobs.call_args.kwargs.copy()
        for k in ("job_id", "enqueue_after_commit"):
            args.pop(k)
        # In production the receipt was committed in the HTTP request. Model a
        # separate worker transaction with a savepoint, without committing fixtures.
        frappe.db.savepoint("worker_start")
        rollback = frappe.db.rollback
        with (
            patch.object(frappe.db, "rollback", side_effect=lambda: rollback(save_point="worker_start")),
            patch.object(frappe.db, "commit"),
            patch("frappe_flow_batch.api.run_item", side_effect=ValueError("private agent error")),
            self.assertRaises(ValueError),
        ):
            history.run_tracked_item(**args)
        row = history.progress(batch)["rows"][0]
        self.assertEqual(row["status"], "Failed")
        self.assertIsNone(row["run"])
        self.assertNotIn("private agent error", str(row))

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
                dispatch(target, event)
                dispatch_extra(target, event)
            enqueue.assert_not_called()
            self.assertEqual(api.enqueue_selection(names=[target.name], **self.args)["queued"], 1)

    def test_mixed_events_match_exactly_once_and_can_be_removed(self):
        self.trigger.set(EXTRA, "on_submit,on_trash")
        self.trigger.save()
        target = frappe.get_doc("ToDo", self.docs[0])
        for event in DOC_EVENTS:
            with self.subTest(event=event), patch("frappe.enqueue") as enqueue:
                dispatch(target, event)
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
            self.assertIsNone(history.progress(batch)["rows"][0]["target"])
            self.assertEqual(history.row_statuses("ToDo", self.docs), {})
            frappe.set_user("Administrator")
            self.assertEqual(history.summaries([batch]), {})
            self.assertEqual(history.row_statuses("ToDo", self.docs), {})
            with self.assertRaises(frappe.PermissionError):
                history.progress(batch)
            frappe.set_user("Guest")
            with self.assertRaises(frappe.PermissionError):
                api.enqueue_selection(names=self.docs[:1], **self.args)
            enqueue.assert_called_once()

    def test_worker_rechecks_trigger_and_native_condition(self):
        args = dict(**self.args, requested_by=frappe.session.user, target_name=self.docs[0])
        frappe.db.set_value(
            "Flow Trigger",
            self.trigger.name,
            "condition",
            "False",
            update_modified=False,
        )
        with patch.object(FlowAgent, "run") as run:
            self.assertIsNone(api.run_item(**args))
            run.assert_not_called()
        frappe.db.set_value("Flow Trigger", self.trigger.name, OPT_IN, 0)
        with self.assertRaises(frappe.PermissionError):
            api.run_item(**args)
