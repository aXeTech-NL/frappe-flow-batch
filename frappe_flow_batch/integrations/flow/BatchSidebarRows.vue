<template>
	<div class="ml-2 border-l border-outline-gray-1 pl-2">
		<RouterLink :to="{ name: 'batches', params: { kind: 'batches', record: batch } }" class="block py-1 text-ink-gray-6 underline" @click="emit('navigate')">{{ __('Batch details') }}</RouterLink>
		<p v-if="error" role="alert">{{ error }} <button class="underline" @click="load">{{ __('Retry') }}</button></p>
		<p v-else-if="!rows" role="status">{{ __('Loading…') }}</p>
		<ul v-else>
			<li v-for="item in rows" :key="item.position">
				<RouterLink v-if="item.session" class="block truncate rounded-4 px-1 py-1 hover:bg-surface-gray-2" active-class="bg-surface-gray-2" :title="item.label" :to="{ name: 'session', params: { session: item.session } }" @click="emit('navigate')">{{ item.label }}</RouterLink>
				<span v-else class="block truncate py-1 text-ink-gray-5">{{ item.label || __('No longer accessible') }} · {{ __(item.status) }}</span>
			</li>
		</ul>
	</div>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue';
import { RouterLink } from 'vue-router';
import { __ } from '@flow/ui-core/translate.js';
import { call } from '../api/frappe.js';

const props = defineProps({ batch: { type: String, required: true } });
const emit = defineEmits(['navigate']);
const rows = ref(null), error = ref('');
let timer, disposed = false;
async function load() {
	error.value = '';
	try {
		const data = await call('frappe_flow_batch.history.progress', { batch: props.batch });
		if (disposed) return;
		rows.value = data.rows;
		if (['Queued', 'Starting', 'Running', 'Paused'].some(s => data.counts[s])) timer = setTimeout(load, 5000);
	} catch (e) { rows.value = null; error.value = e.message; }
}
onMounted(load);
onBeforeUnmount(() => { disposed = true; clearTimeout(timer); });
</script>
