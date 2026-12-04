/* eslint-disable no-console -- Local developer smoke test; never enqueue a run. */
const assert = require("node:assert/strict");
const { chromium } = require("playwright");

(async () => {
	const base = new URL(process.env.UI_TEST_URL).origin;
	const dt = process.env.UI_TEST_DOCTYPE || 'ToDo';
	const view = process.env.UI_TEST_VIEW || 'list';
	const url = type => `${base}/desk/${encodeURIComponent(type.toLowerCase().replace(/ /g, '-'))}/view/${view}`;
	assert.ok(['list', 'split'].includes(view), 'Expected UI_TEST_VIEW=list or split');
	const password = process.env.DEV_TEST_FLOW_PASSWORD;
	assert.ok(password, "Set DEV_TEST_FLOW_PASSWORD for an authorized development user");
	const browser = await chromium.launch({ headless: true });
	try {
		const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
		await page.route("**/api/method/frappe_flow_batch.api.enqueue_selection*", route => route.abort());
		await page.route("**/api/method/frappe.model.utils.user_settings.save*", route =>
			route.fulfill({ json: { message: {} } }));
		const login = await page.request.post(`${base}/api/method/login`, { form: {
			usr: process.env.UI_TEST_FLOW_USER || "Administrator", pwd: password,
		} });
		assert.ok(login.ok(), `Login returned HTTP ${login.status()}`);
		const list = page.locator('.frappe-list .result:visible').first();
		const boxes = list.locator('.list-row-checkbox:visible');
		for (const type of [process.env.UI_TEST_OTHER_DOCTYPE, dt].filter(Boolean)) {
			await page.goto(url(type));
			await boxes.first().waitFor();
			assert.equal(await page.locator('script[src*="/flow_batch_desk.bundle."]').count(), 1);
			assert.equal(await page.evaluate(() => cur_list.get_checked_items(true).length), 0);
			await page.locator('.menu-btn-group:visible button:visible').first().click();
			await page.getByText('View Flow batches', { exact: true }).filter({ visible: true }).click();
			await page.getByRole('heading', { name: 'My batches' }).waitFor();
			assert.equal(new URL(page.url()).searchParams.get('doctype'), type);
			await page.getByText(`Target DocType: ${type}`, { exact: true }).waitFor();
			const history = page.locator('section[aria-label="Flow batches"]');
			await history.locator('li a').first().or(history.getByText('No batches found.', { exact: true })).waitFor();
		}
		await page.goto(url(dt));
		await boxes.nth(0).check();
		await boxes.nth(1).check();
		assert.equal(await page.evaluate(() => cur_list.get_checked_items(true).length), 2);
		await page.locator('.actions-btn-group:visible button:visible').first().click();
		const action = page.getByRole('menuitem', { name: 'Process with Flow', exact: true });
		assert.equal(await action.locator('use[href="#icon-bot"]').count(), 1);
		await action.click();
		const dialog = page.locator('.modal:visible');
		await dialog.getByText('Run Flow trigger on 2 document(s)', { exact: true }).waitFor();
		assert.ok(await dialog.locator('[data-fieldname="trigger"] select').inputValue());
		await dialog.locator('.btn-modal-close').click();
		// Exercise row decoration and polling without writing batches to this site.
		const targets = await page.evaluate(() => cur_list.get_checked_items(true));
		let polls = 0;
		await page.route('**/api/method/frappe_flow_batch.history.row_statuses*', route =>
			route.fulfill({ json: { message: { [targets[0]]: { batch: 'FB-UI-TEST', status: ++polls === 1 ? 'Running' : 'Completed' } } } }));
		await page.reload();
		const badge = list.locator('[data-flow-batch-badge="FB-UI-TEST"]');
		await badge.filter({ hasText: 'Running' }).waitFor();
		assert.equal(await badge.getAttribute('data-target'), targets[0]);
		assert.equal(await page.evaluate(() => cur_list.get_checked_items(true).length), 0);
		const railPositions = () => list.evaluate(el => {
			const right = row => row.querySelector('.level-right').getBoundingClientRect().left;
			return [el.querySelector('.list-row-head'), ...el.querySelectorAll('.list-row')].slice(0, 4).map(right);
		});
		const running = await railPositions();
		assert.ok(Math.max(...running) - Math.min(...running) < 2, `Misaligned activity rail: ${running}`);
		await badge.filter({ hasText: 'Completed' }).waitFor({ timeout: 15000 });
		assert.deepEqual(await railPositions(), running);
		assert.equal(await list.locator('[data-flow-batch-badge]').count(), 1);
		await page.route('**/api/method/frappe_flow_batch.history.progress*', r => r.fulfill({ json: { message: {
			name: 'FB-UI-TEST', trigger_name: 'UI preview', target_doctype: dt, counts: { Completed: 1 },
			rows: [{ position: 1, target: targets[0], status: 'Completed', run: null }],
		} } }));
		await badge.click();
		await page.getByRole('heading', { name: 'FB-UI-TEST' }).waitFor();
		await page.getByRole('cell', { name: targets[0], exact: true }).waitFor();
		await page.reload();
		await page.getByRole('button', { name: 'My batches' }).click();
		await page.getByText(`Target DocType: ${dt}`, { exact: true }).waitFor();
		await page.goto(`${base}/flow`);
		await page.route('**/api/method/frappe_flow_batch.history.sidebar_index*', r => r.fulfill({ json: { message: {
			batches: [{ name: 'FB-UI-TEST', target_doctype: dt, trigger_name: 'UI preview', started_at: '2026-01-01 08:00:00', item_count: 1 }], has_more: false,
		} } }));
		await page.route('**/api/method/frappe_flow_batch.history.progress*', r => r.fulfill({ json: { message: {
			counts: { Completed: 1 }, rows: [{ position: 1, target: targets[0], label: 'Review document', run: 'test-run', session: 'test-session', status: 'Completed' }],
		} } }));
		const nav = page.getByRole('navigation', { name: 'Batch history' });
		const batches = nav.getByRole('button', { name: 'Batches', exact: true });
		const sidebar = page.locator('aside').filter({ has: page.locator('nav[aria-label="Batch history"]') });
		await sidebar.waitFor({ state: 'attached' });
		if ((await sidebar.getAttribute('inert')) !== null) await page.getByRole('button', { name: 'Show sidebar' }).click();
		await batches.click();
		await nav.getByText(dt, { exact: true }).click();
		await nav.getByText('UI preview', { exact: true }).click();
		await nav.getByRole('button', { name: '2026-01-01 08:00 · 1' }).click();
		assert.equal(await nav.getByRole('link', { name: 'Review document' }).getAttribute('href'), '/flow/s/test-session');
		await nav.getByRole('link', { name: 'View all batches' }).click();
		assert.ok(await page.evaluate(() => performance.getEntriesByType('resource').some(e =>
			new URL(e.name).pathname.startsWith('/assets/frappe_flow_batch/dist/flow/frappe_flow_batch.chat.island.'))),
			'Full-page Flow should load the app build, not a patched framework asset');
		await page.getByRole('heading', { name: 'My batches' }).waitFor();
		assert.equal(new URL(page.url()).pathname, '/flow/batches');
		console.log('PASS Desk and Flow: scoped history, live row badge, reloadable detail and native Batches entry; no run started');
	} finally {
		await browser.close();
	}
})().catch(error => { console.error(error); process.exitCode = 1; });
