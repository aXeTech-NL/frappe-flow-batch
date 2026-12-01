/* global frappe, __ */
(() => {
    let summary = {};
    frappe.listview_settings["Flow Batch"] = {
        formatters: {
            item_count(value, df, doc) {
                const counts = summary[doc.name];
                if (!counts) return String(Number(value));
                return frappe.utils.escape_html(Object.entries(counts).map(([s,n]) => `${n} ${__(s)}`).join(" · "));
            },
        },
        async refresh(list) {
            const ticket = Symbol();
            list.batchSummaryRequest = ticket;
            const names = list.data.map(d => d.name);
            const current = {};
            for (let i = 0; i < names.length; i += 100) {
                const { message } = await frappe.call("frappe_flow_batch.history.summaries", { names: names.slice(i, i + 100) });
                if (list.batchSummaryRequest !== ticket) return;
                Object.assign(current, message);
            }
            summary = current;
            if (names.length && list.parent === frappe.container.page) list.render();
        },
    };
})();
