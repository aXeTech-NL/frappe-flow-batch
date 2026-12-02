import frappe
from frappe import _
from frappe.model.document import Document

SETTINGS = "Flow Batch Settings"


def limits():
    # Use DocType defaults even before the singleton has been saved for the first time.
    doc = frappe.get_doc(SETTINGS)
    doc.validate()
    return frappe._dict(max_selection=int(doc.max_selection), max_parallel_runs=int(doc.max_parallel_runs))


class FlowBatchSettings(Document):
    def validate(self):
        for field in ("max_selection", "max_parallel_runs"):
            if (
                not str(self.get(field)).isascii()
                or not str(self.get(field)).isdecimal()
                or int(self.get(field)) < 1
            ):
                frappe.throw(_("{0} must be a positive integer.").format(_(self.meta.get_label(field))))
