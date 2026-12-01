/* global frappe, __, $ */
frappe.ui.form.on("Flow Batch", {
    refresh(frm) {
        frm.disable_save();
        const root = frm.fields_dict.progress_details.$wrapper;
        const batch = frm.doc.name;
        const ticket = Symbol();
        frm.flowBatchPoll = ticket;
        const active = () => frm.flowBatchPoll === ticket && frm.doc.name === batch &&
            frappe.get_route()[0] === "Form" && frappe.get_route()[2] === batch;
        function link(cell, dt, name) {
            $("<a>").attr("href", frappe.utils.get_form_link(dt, name)).text(name).appendTo(cell);
        }
        async function refreshProgress() {
            if (!active()) return;
            const { message } = await frappe.call("frappe_flow_batch.history.progress", { batch });
            if (!active()) return;
            root.empty();
            $("<p>").text(Object.entries(message.counts).map(([s,n]) => `${n} ${__(s)}`).join(" · ")).appendTo(root);
            const table = $("<table>").addClass("table table-bordered").appendTo(root);
            const header = $("<tr>").appendTo($("<thead>").appendTo(table));
            for (const label of [__("Document"), __("Status"), __("Flow Run")]) $("<th>").text(label).appendTo(header);
            const body = $("<tbody>").appendTo(table);
            for (const item of message.rows) {
                const row = $("<tr>").appendTo(body);
                const doc = $("<td>").appendTo(row);
                if (item.target) link(doc, frm.doc.target_doctype, item.target);
                else doc.text(__("No longer accessible"));
                $("<td>").text(__(item.status)).appendTo(row);
                const run = $("<td>").appendTo(row);
                if (item.run) link(run, "Flow Run", item.run);
                else run.text("—");
            }
            if (["Queued", "Starting", "Running", "Paused"].some(s => message.counts[s])) {
                setTimeout(refreshProgress, 5000);
            }
        }
        return refreshProgress();
    },
});
