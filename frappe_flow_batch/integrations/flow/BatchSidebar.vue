<template>
	<nav :aria-label="__('Batch history')" class="text-sm">
		<button type="button" class="flex h-8 w-full items-center gap-2 rounded-5 px-2 text-sm-medium hover:bg-surface-gray-2" :aria-expanded="open" @click="toggle">
			<span class="lucide-layers size-4" aria-hidden="true" />{{ __('Batches') }}
			<span :class="open ? 'lucide-chevron-down' : 'lucide-chevron-right'" class="ml-auto size-4" aria-hidden="true" />
		</button>
		<div v-if="open" class="max-h-[40vh] overflow-y-auto px-2 pb-2">
			<RouterLink to="/batches" class="block py-1 text-ink-gray-6 underline" @click="emit('navigate')">{{ __('View all batches') }}</RouterLink>
			<details v-for="[doctype, triggers] in groups" :key="doctype" @toggle="closeBranch($event)">
				<summary class="cursor-pointer truncate py-1" :title="doctype">{{ doctype }}</summary>
				<details v-for="[trigger, batches] in triggers" :key="trigger" class="ml-2" @toggle="closeBranch($event)">
					<summary class="cursor-pointer truncate py-1" :title="trigger">{{ trigger }}</summary>
					<div v-for="batch in batches" :key="batch.name" class="ml-2">
						<button type="button" class="flex w-full items-center gap-1 py-1 text-left" :aria-expanded="selected === batch.name" :title="batch.name" @click="selected = selected === batch.name ? null : batch.name">
							<span :class="selected === batch.name ? 'lucide-chevron-down' : 'lucide-chevron-right'" class="size-3 flex-none" aria-hidden="true" />
							<span class="truncate">{{ batch.started_at.slice(0, 16) }} · {{ batch.item_count }}</span>
						</button>
						<BatchSidebarRows v-if="selected === batch.name" :batch="batch.name" @navigate="emit('navigate')" />
					</div>
				</details>
			</details>
			<p v-if="busy" role="status">{{ __('Loading…') }}</p>
			<p v-else-if="error" role="alert">{{ error }} <button class="underline" @click="load(nextStart)">{{ __('Retry') }}</button></p>
			<p v-else-if="!entries.length">{{ __('No batches found.') }}</p>
			<button v-else-if="more" class="py-1 underline" @click="load(nextStart)">{{ __('Load older batches') }}</button>
		</div>
	</nav>
</template>

<script setup>
import { computed, ref } from 'vue';
import { RouterLink } from 'vue-router';
import { __ } from '@flow/ui-core/translate.js';
import { call } from '../api/frappe.js';
import BatchSidebarRows from './BatchSidebarRows.vue';

const emit = defineEmits(['navigate']);
const open = ref(false), selected = ref(null), entries = ref([]), more = ref(false), busy = ref(false), error = ref('');
const nextStart = ref(0);
const groups = computed(() => {
	const types = new Map();
	for (const batch of entries.value) {
		if (!types.has(batch.target_doctype)) types.set(batch.target_doctype, new Map());
		const triggers = types.get(batch.target_doctype);
		if (!triggers.has(batch.trigger_name)) triggers.set(batch.trigger_name, []);
		triggers.get(batch.trigger_name).push(batch);
	}
	return types;
});
function closeBranch(event) {
	if (!event.target.open && event.target.querySelector('button[aria-expanded="true"]')) selected.value = null;
}
function toggle() {
	open.value = !open.value;
	if (open.value) { selected.value = null; load(0); }
}
async function load(start) {
	if (busy.value) return;
	if (!start) { entries.value = []; nextStart.value = 0; }
	busy.value = true; error.value = '';
	try {
		const result = await call('frappe_flow_batch.history.sidebar_index', { start });
		const known = new Set(entries.value.map(b => b.name));
		entries.value.push(...result.batches.filter(b => !known.has(b.name)));
		nextStart.value = start + result.batches.length;
		more.value = result.has_more;
	} catch (e) { error.value = e.message; }
	finally { busy.value = false; }
}
</script>
