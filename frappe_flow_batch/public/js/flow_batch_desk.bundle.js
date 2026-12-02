/* global frappe, __, $ */
import { batchLink, openHistory } from "./batch_links";
import { selectionQueued } from "./row_status";

(() => {
    const label = __("Process with Flow");
    const eligible = (dt) => frappe.boot.flow_batch_doctypes?.includes(dt);

    function addHistory(page, dt) {
        // Browsing my history is independent of permission to launch a trigger.
        if (dt !== "Flow Batch" && frappe.model.can_read("Flow Batch")) {
            page.add_menu_item(__("View Flow batches"), () => openHistory(dt));
        }
    }

    async function choose(doctype, names) {
        const { message: limits } = await frappe.call("frappe_flow_batch.api.selection_limits");
        if (!names.length || names.length > limits.max_selection) {
            frappe.msgprint(__("Select between 1 and {0} documents.", [limits.max_selection]));
            return;
        }
        const { message: triggers } = await frappe.call("frappe_flow_batch.api.choices", {
            target_doctype: doctype,
        });
        if (!triggers?.length) {
            frappe.msgprint(__("No manual Flow trigger is available for this DocType and user."));
            return;
        }
        const dialog = new frappe.ui.Dialog({
            title: __("Run Flow trigger on {0} document(s)", [names.length]),
            fields: [
                { fieldname: "trigger", fieldtype: "Select", label: __("Trigger · Agent"), reqd: 1,
                    default: triggers[0].name,
                    options: triggers.map((t) => ({value: t.name, label: frappe.utils.escape_html(`${t.title || t.name} · ${t.agent}`)})),
                    onchange() { showSkills(this.get_value()); } },
                { fieldname: "skills", fieldtype: "HTML" },
                { fieldname: "actor", fieldtype: "Data", label: __("Run as"), read_only: 1,
                    default: frappe.session.user, description: __("Tools run with this user’s permissions and automatic approval. Flow skips documents that do not meet the trigger condition. Up to {0} batch runs can run concurrently on this site.", [limits.max_parallel_runs]) },
            ],
            primary_action_label: __("Queue runs"),
            async primary_action(values) {
                const trigger = triggers.find((t) => t.name === values.trigger);
                dialog.disable_primary_action();
                try {
                    const { message } = await frappe.call({
                        method: "frappe_flow_batch.api.enqueue_selection",
                        args: {trigger: trigger.name, target_doctype: doctype, names,
                            expected_modified: trigger.modified}, freeze: true,
                    });
                    dialog.hide();
                    selectionQueued();
                    frappe.msgprint({ title: __("Batch queued"), indicator: "green",
                        message: __("Queued {0} document(s) for Flow.", [message.queued]),
                        primary_action: { label: __("View progress"), action() {
                            frappe.hide_msgprint();
                            window.location.assign(batchLink(message.batch, doctype));
                        } },
                    });
                } finally {
                    dialog.enable_primary_action();
                }
            },
        });
        function showSkills(name) {
            const skills = triggers.find((t) => t.name === name)?.skills || [];
            dialog.fields_dict.skills.$wrapper.text(__("Available skills: {0}", [skills.join(", ") || __("None")]));
        }
        showSkills(triggers[0].name);
        dialog.show();
    }

    $(document).on("form-refresh.flow_batch", (_event, frm) => {
        addHistory(frm.page, frm.doctype);
        if (eligible(frm.doctype) && !frm.is_new()) {
            frm.page.add_action_item(label, () => {
                if (frm.is_dirty()) return frappe.msgprint(__("Save the document before running Flow."));
                return choose(frm.doctype, [frm.doc.name]);
            }, false, "bot");
        }
    });

    function bindList() {
        const list = window.cur_list;
        // Split and other ListView variants may use their own route (even a Form route).
        // Bind to the visible list page, never a cached list for a different page.
        if (list?.parent === frappe.container?.page && list?.page?.actions &&
            typeof list.get_checked_items === "function") {
            addHistory(list.page, list.doctype);
            if (!eligible(list.doctype)) return;
            // Unlike add_action_item, this does not force the menu open with no selection.
            list.page.add_actions_menu_item(label, () => choose(list.doctype, list.get_checked_items(true)), false, null, "bot");
        }
    }
    $(document).on("page-change.flow_batch", () => setTimeout(() => frappe.after_ajax(bindList), 0));
    $(document).on("change.flow_batch", ".list-row-checkbox, .list-check-all", bindList);
    // Some views rebuild their standard menu after page-change. Populate its item
    // store before Desk snapshots it, also when the menu is opened via keyboard.
    const beforeMenu = event => {
        const button = event.target.closest?.(".menu-btn-group button");
        if (!button) return;
        bindList();
        // A form toolbar can be rebuilt after form-refresh, including an embedded form.
        const frm = window.cur_frm;
        if (frm?.page?.menu_btn_group?.[0]?.contains(button)) addHistory(frm.page, frm.doctype);
    };
    for (const type of ["pointerdown", "keydown", "click"]) document.addEventListener(type, beforeMenu, true);
})();
