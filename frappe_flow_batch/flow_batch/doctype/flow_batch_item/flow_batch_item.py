from frappe.model.document import Document


class FlowBatchItem(Document):
    pass


# Internal records hold submitted names even if access is revoked later. Expose
# progress through the permission-checked projection, not the generic Desk APIs.
def has_permission(doc, user=None, permission_type=None, **kwargs):
    return False


def query_conditions(user=None, **kwargs):
    return "1=0"
