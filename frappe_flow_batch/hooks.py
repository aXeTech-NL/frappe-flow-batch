app_name = "frappe_flow_batch"
app_title = "Flow Batch"
app_publisher = "aXeTech"
app_description = "Run Flow triggers on selected Desk documents"
app_email = ""
app_license = "Apache-2.0"

after_app_build = "frappe_flow_batch.build.build_flow"
update_website_context = "frappe_flow_batch.flow_ui.update_context"

app_include_js = ["flow_batch_desk.bundle.js"]
app_include_css = ["flow_batch_desk.bundle.css"]
_item = "frappe_flow_batch.flow_batch.doctype.flow_batch_item.flow_batch_item"
has_permission = {"Flow Batch Item": _item + ".has_permission"}
permission_query_conditions = {"Flow Batch Item": _item + ".query_conditions"}
scheduler_events = {"cron": {"* * * * *": ["frappe_flow_batch.dispatch.dispatch"]}}
after_install = "frappe_flow_batch.setup.install"
after_migrate = "frappe_flow_batch.setup.install"
before_uninstall = "frappe_flow_batch.setup.uninstall"
# Recompute on Desk reload even if Frappe reuses the user's cached boot payload.
extend_bootinfo = "frappe_flow_batch.api.boot_session"
doctype_js = {"Flow Trigger": "public/js/flow_trigger.js"}
extend_doctype_class = {"Flow Trigger": ["frappe_flow_batch.events.FlowTriggerEventsMixin"]}
doc_events = {
    "Flow Run": {"on_update": "frappe_flow_batch.dispatch.on_run_update"},
    "*": {
        event: "frappe_flow_batch.events.dispatch_extra"
        for event in ("after_insert", "on_update", "on_submit", "on_cancel", "on_trash")
    },
}
