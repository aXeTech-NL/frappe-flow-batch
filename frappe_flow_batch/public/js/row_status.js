/* global frappe, __, $ */
import { batchLink } from "./batch_links";

const active = new Set(["Queued", "Starting", "Running", "Paused"]);
const colors = { Queued: "gray", Starting: "blue", Running: "blue", Paused: "orange", Completed: "green",
    Denied: "red", Failed: "red", Skipped: "gray" };
let state, busy = false;

function paint(list, data) {
    const names = new Set();
    const height = document.documentElement.clientHeight;
    for (const row of list.$result[0].querySelectorAll(".list-row")) {
        const box = row.querySelector(".list-row-checkbox");
        const name = box && list.get_checkbox_docname($(box));
        const slot = row.querySelector(".level-right");
        if (!slot) continue;
        let badge = slot.querySelector("[data-flow-batch-badge]");
        const item = data.get(name);
        if (badge && (badge.dataset.target !== name || badge.dataset.flowBatchBadge !== item?.batch ||
            badge.dataset.status !== item?.status)) {
            badge.remove(); // virtual rows are recycled for different documents
            badge = null;
        }
        const rect = row.getBoundingClientRect();
        if (!name || !rect.height || rect.bottom < 0 || rect.top > height) continue;
        names.add(name);
        if (!item || badge) continue;
        const title = __("Your Flow batch {0}: {1}", [item.batch, __(item.status)]);
        $("<a>").addClass(`indicator-pill ${colors[item.status] || "gray"} mr-2`)
            .attr({ href: batchLink(item.batch, list.doctype), title,
                "aria-label": title, "data-flow-batch-badge": item.batch, "data-target": name, "data-status": item.status })
            .append(frappe.utils.icon("bot", "sm"), $("<span>").addClass("flow-batch-status-text").text(__(item.status)))
            .on("click", e => e.stopPropagation()).prependTo(slot);
    }
    return [...names];
}

async function update() {
    const list = window.cur_list;
    const dt = list?.doctype;
    if (document.hidden || !list?.$result?.[0] || list.parent !== frappe.container?.page ||
        !list.get_checkbox_docname || ![...(frappe.boot.flow_batch_doctypes || []),
            ...(frappe.boot.flow_batch_status_doctypes || [])].includes(dt)) return;
    if (!list.$result.hasClass("flow-batch-status-list")) {
        list.$result.addClass("flow-batch-status-list");
        list.sync_right_width?.();
    }
    if (state?.list !== list) state = { list, data: new Map(), next: 0 };
    const current = state;
    const names = paint(list, current.data);
    const key = JSON.stringify(names);
    if (!names.length || busy || (key === current.key && Date.now() < current.next)) return;
    busy = true;
    current.key = key;
    try {
        const data = new Map();
        for (let i = 0; i < names.length; i += 100) {
            const { message } = await frappe.call({ method: "frappe_flow_batch.history.row_statuses",
                args: { target_doctype: dt, names: names.slice(i, i + 100) }, quiet: true });
            for (const entry of Object.entries(message || {})) data.set(...entry);
        }
        if (state !== current || list.parent !== frappe.container.page) return;
        current.data = data;
        current.next = Date.now() + ([...data.values()].some(r => active.has(r.status)) ? 5000 : 45000);
        paint(list, data);
    } catch {
        current.data.clear(); // never keep showing stale progress after a failed lookup
        current.next = Date.now() + 45000;
        if (state === current && list.parent === frappe.container.page) paint(list, current.data);
    } finally { busy = false; }
}

export function selectionQueued() { state = null; update(); }
// A light tick discovers both plain and Split lists and covers redraws/virtual scrolling.
// Hidden tabs, unrelated DocTypes and off-screen rows do not make status requests.
setInterval(update, 1500);
