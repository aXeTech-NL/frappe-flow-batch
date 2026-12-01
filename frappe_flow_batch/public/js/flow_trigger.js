/* global frappe, __, $ */
(() => {
    const manual = "custom_flow_batch_allow_manual";
    const extra = "custom_flow_batch_extra_events";
    const picker = "custom_flow_batch_event_picker";
    const events = ["manual", "after_insert", "on_update", "on_submit", "on_cancel", "on_trash"];

    function render(frm) {
        if (!frm.fields_dict[picker]) return;
        frm.set_df_property("doc_event", "hidden", 1);
        frm.set_df_property("doc_event", "mandatory_depends_on", null);
        frm.toggle_reqd("doc_event", false);
        const root = frm.fields_dict[picker].$wrapper.empty();
        if (frm.doc.event !== "DocType Event") return;
        const group = $("<fieldset>").appendTo(root);
        $("<legend>").addClass("control-label").text(__("Doc events")).appendTo(group);
        const selected = new Set([frm.doc.doc_event, ...(frm.doc[extra] || "").split(",")]);
        if (frm.doc[manual]) selected.add("manual");
        for (const event of events) {
            const label = $("<label>").addClass("mr-3").appendTo(group);
            $("<input type='checkbox'>").val(event).prop("checked", selected.has(event))
                .prop("disabled", !!frm.doc.is_system_generated || !frm.perm[0]?.write && !frm.is_new())
                .appendTo(label);
            label.append(document.createTextNode(" " + (event === "manual" ? __("Manual") : event)));
        }
        group.on("change", "input", () => {
            const values = group.find("input:checked").map((_, el) => el.value).get();
            const automatic = values.filter(v => v !== "manual");
            return frm.set_value({doc_event: automatic.shift() || "", [extra]: automatic.join(","),
                [manual]: Number(values.includes("manual"))});
        });
    }
    frappe.ui.form.on("Flow Trigger", {refresh: render, event: render});
})();
