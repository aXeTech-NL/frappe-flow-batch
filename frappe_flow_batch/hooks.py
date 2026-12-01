app_name = "frappe_flow_batch"
app_title = "Flow Batch"
app_publisher = "aXeTech"
app_description = "Run Flow triggers on selected Desk documents"
app_email = ""
app_license = "Apache-2.0"

app_include_js = ["/assets/frappe_flow_batch/js/desk.js"]
after_install = "frappe_flow_batch.setup.install"
after_migrate = "frappe_flow_batch.setup.install"
before_uninstall = "frappe_flow_batch.setup.uninstall"
boot_session = "frappe_flow_batch.api.boot_session"
