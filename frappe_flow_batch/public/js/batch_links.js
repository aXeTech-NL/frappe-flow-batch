/* global frappe */
// Stock Frappe sites without the Flow frontend integration retain Desk receipts.
export function batchLink(name, doctype) {
    if (!frappe.boot.flow_batch_in_flow) return frappe.utils.get_form_link("Flow Batch", name);
    return `/flow/batches/${encodeURIComponent(name)}?${new URLSearchParams({ doctype })}`;
}

export function openHistory(doctype) {
    if (!frappe.boot.flow_batch_in_flow) {
        return frappe.set_route("List", "Flow Batch", { target_doctype: doctype, owner: frappe.session.user });
    }
    window.location.assign(`/flow/batches?${new URLSearchParams({ doctype })}`);
}
