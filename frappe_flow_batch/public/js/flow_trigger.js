/* global frappe, __ */
(() => {
    const manual = "custom_flow_batch_allow_manual";
    const extra = "custom_flow_batch_extra_events";
    const picker = "custom_flow_batch_event_picker";
    const options = ["manual", "after_insert", "on_update", "on_submit", "on_cancel", "on_trash"]
        .map(value => ({ value, label: value === "manual" ? __("Manual") : value, description: "" }));

    function render(frm) {
        if (!frm.fields_dict[picker]) return;
        frm.set_df_property("doc_event", "hidden", 1);
        frm.set_df_property("doc_event", "mandatory_depends_on", null);
        frm.toggle_reqd("doc_event", false);
        const parent = frm.fields_dict[picker].$wrapper.empty();
        if (frm.doc.event !== "DocType Event") return;
        const selected = [frm.doc[manual] ? "manual" : "", frm.doc.doc_event,
            ...(frm.doc[extra] || "").split(",")].filter(Boolean);
        const locked = frm.doc.is_system_generated || (!frm.is_new() && !frm.perm[0]?.write);
        const control = frappe.ui.form.make_control({
            parent, render_input: true,
            df: { fieldtype: locked ? "Read Only" : "MultiSelectList", fieldname: "doc_events",
                label: __("Doc events"), reqd: 1, options, placeholder: __("Select…") },
        });
        if (locked) {
            control.set_value(selected.map(v => options.find(o => o.value === v)?.label).join(", "));
            return;
        }
        control.set_options();
        control.set_value(selected);
        control.df.onchange = () => {
            const values = control.get_value();
            const automatic = values.filter(v => v !== "manual");
            const primary = automatic.shift() || "";
            const more = automatic.join(",");
            const allowManual = Number(values.includes("manual"));
            if (primary === (frm.doc.doc_event || "") && more === (frm.doc[extra] || "") &&
                allowManual === Number(frm.doc[manual] || 0)) return;
            return frm.set_value({doc_event: primary, [extra]: more, [manual]: allowManual});
        };
    }
    frappe.ui.form.on("Flow Trigger", {refresh: render, event: render});
})();
