<template>
	<main class="flex min-w-0 flex-1 flex-col bg-surface-base">
		<PageHeader :title="batch || __('My batches')" icon="lucide-layers">
			<template #actions>
				<a v-if="page.state.boot.batch_settings" href="/desk/flow-batch-settings" class="text-base underline">{{ __('Batch settings') }}</a>
				<Button v-if="batch && data?.retry_count" :disabled="retrying" :label="__('Retry failed ({0})', [data.retry_count])" @click="confirmRetry" />
				<Button v-if="batch && data?.counts?.Queued" theme="red" variant="subtle" :label="__('Cancel batch')" @click="confirmCancel" />
				<Button v-if="batch" variant="ghost" :label="__('My batches')" @click="router.push({ path: '/batches', query: route.query })" />
				<Button variant="ghost" icon="lucide-refresh-cw" :title="__('Refresh')" :disabled="loading" @click="load()" />
			</template>
		</PageHeader>
		<section class="flex-1 overflow-auto border-t border-outline-gray-1 p-4 md:p-6" aria-label="Flow batches">
			<div v-if="filter && !batch" class="mb-4 flex items-center gap-3">
				<span>{{ __('Target DocType') }}: {{ filter }}</span>
				<Button variant="ghost" :label="__('Clear filter')" @click="router.push('/batches')" />
			</div>
			<p v-if="error" role="alert" class="text-ink-red-3">{{ error }}</p>
			<p v-else-if="!data" role="status">{{ __('Loading…') }}</p>
			<template v-else-if="batch">
				<h2 class="text-lg font-semibold">{{ data.trigger_name }}</h2>
				<p class="mb-2 text-ink-gray-6">{{ data.target_doctype }} · {{ data.started_at }}</p>
				<p v-if="data.retry_of" class="mb-2">{{ __('Retry of') }}: <RouterLink class="underline" :to="{ name: 'batches', params: { kind: 'batches', record: data.retry_of } }">{{ data.retry_of }}</RouterLink></p>
				<p v-if="data.retry_batch" class="mb-2">{{ __('Retry batch') }}: <RouterLink class="underline" :to="{ name: 'batches', params: { kind: 'batches', record: data.retry_batch } }">{{ data.retry_batch }}</RouterLink></p>
				<p class="mb-4" role="status">{{ summary(data.counts) }}</p>
				<p v-if="data.rows.some(item => item.session)" class="mb-3 text-ink-gray-6">{{ __('Select a run to open its chat. In trigger chats, tool calls are automatically approved.') }}</p>
				<table class="w-full text-left text-base">
					<thead><tr><th>{{ __('Document') }}</th><th>{{ __('Status') }}</th><th>{{ __('Flow Run') }}</th></tr></thead>
					<tbody><tr v-for="item in data.rows" :key="item.position" class="border-t border-outline-gray-1">
						<td class="py-2 pr-3"><a v-if="item.target" :href="deskLink(data.target_doctype, item.target)" class="underline" :title="item.target">{{ item.label || item.target }}</a><span v-else>{{ __('No longer accessible') }}</span></td>
						<td class="pr-3">{{ __(item.status) }}</td>
						<td>
							<RouterLink v-if="item.session" class="mr-2 underline" :to="{ name: 'session', params: { session: item.session } }" :title="__('Open chat')">{{ item.run }}</RouterLink>
							<a v-if="item.run" :href="deskLink('Flow Run', item.run)" class="underline">{{ item.session ? __('Run log') : item.run }}</a><span v-else>—</span>
						</td>
					</tr></tbody>
				</table>
			</template>
			<template v-else>
				<p v-if="!data.batches.length">{{ __('No batches found.') }}</p>
				<ul v-else>
					<li v-for="item in data.batches" :key="item.name" class="border-b border-outline-gray-1">
						<RouterLink class="block rounded-4 p-3 hover:bg-surface-gray-2" :to="{ name: 'batches', params: { kind: 'batches', record: item.name }, query: route.query }">
							<span class="font-semibold">{{ item.name }} · {{ item.trigger_name }}</span>
							<span class="block text-ink-gray-6">{{ item.target_doctype }} · {{ item.started_at }}</span>
							<span class="block">{{ summary(item.counts) }}</span>
						</RouterLink>
					</li>
				</ul>
				<div v-if="offset || data.has_more" class="mt-4 flex gap-2">
					<Button :disabled="!offset" :label="__('Previous')" @click="paginate(-20)" />
					<Button :disabled="!data.has_more" :label="__('Next')" @click="paginate(20)" />
				</div>
			</template>
		</section>
	</main>
</template>

<script setup>
// Built inside the Flow frontend (pages/) so the view shares its router, permissions,
// API transport, translations and theme. No second application or iframe.
import { computed, inject, onBeforeUnmount, ref, watch } from 'vue';
import { RouterLink, useRoute, useRouter } from 'vue-router';
import { Button, dialog, toast } from 'frappe-ui';
import { __ } from '@flow/ui-core/translate.js';
import PageHeader from './PageHeader.vue';
import { call } from '../api/frappe.js';

const page = inject('flowPage');
const route = useRoute(), router = useRouter();
const batch = computed(() => route.params.record || '');
const filter = computed(() => typeof route.query.doctype === 'string' ? route.query.doctype : '');
const offset = computed(() => Math.max(0, parseInt(route.query.start, 10) || 0));
const data = ref(null), error = ref(''), loading = ref(false);
let ticket = 0, timer;
const retrying = ref(false);
async function confirmRetry() {
	const id = batch.value;
	retrying.value = true;
	try {
		const p = await call('frappe_flow_batch.api.preview_retry', { batch: id });
		if (batch.value !== id) return;
		dialog.confirm({
			title: __('Retry {0} failed items?', [p.count]),
			message: [p.changed ? __('The trigger changed since this batch was queued.') : '',
				__('Start a new batch with {0}, agent {1}, revision {2}? Check for partial work before retrying.', [p.trigger, p.agent, p.revision])].filter(Boolean).join(' '),
			confirmLabel: __('Retry failed'),
			onConfirm: async () => {
				if (batch.value !== id) return;
				const r = await call('frappe_flow_batch.api.retry_failed', { batch: id, expected_modified: p.revision });
				if (batch.value === id) await router.push({ name: 'batches', params: { kind: 'batches', record: r.batch } });
			},
		});
	} catch (e) { toast.error(e.message); }
	finally { retrying.value = false; }
}
function confirmCancel() {
	const id = batch.value;
	dialog.confirm({
		title: __('Cancel batch {0}?', [id]),
		message: __('Waiting items will not start. Items already starting or running will continue.'),
		confirmLabel: __('Cancel batch'), cancelLabel: __('Keep batch'), theme: 'red',
		onConfirm: async () => {
			if (batch.value !== id) return;
			await call('frappe_flow_batch.dispatch.cancel_batch', { batch: id });
			if (batch.value === id) await load();
		},
	});
}
function paginate(by) {
	return router.push({ path: '/batches', query: { ...route.query, start: offset.value + by } });
}
function deskLink(dt, name) {
	return `/desk/${encodeURIComponent(dt.toLowerCase().replace(/ /g, '-'))}/${encodeURIComponent(name)}`;
}
function summary(counts) {
	return Object.entries(counts).map(([state, count]) => `${count} ${__(state)}`).join(' · ');
}
function pending(counts) {
	return ['Queued', 'Starting', 'Running', 'Paused'].some(s => counts[s]);
}
async function load() {
	clearTimeout(timer);
	const own = ++ticket;
	loading.value = true;
	error.value = '';
	try {
		const result = batch.value
			? await call('frappe_flow_batch.history.progress', { batch: batch.value })
			: await call('frappe_flow_batch.history.overview', { target_doctype: filter.value, start: offset.value });
		if (own !== ticket) return;
		data.value = result;
		if (batch.value ? pending(result.counts) : result.batches.some(b => pending(b.counts))) timer = setTimeout(load, 5000);
	} catch (e) {
		if (own === ticket) { data.value = null; error.value = e.message; }
	} finally { if (own === ticket) loading.value = false; }
}
watch(() => route.fullPath, () => { data.value = null; load(); }, { immediate: true });
onBeforeUnmount(() => { ticket++; clearTimeout(timer); });
</script>
