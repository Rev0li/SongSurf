<script>
	// Historique des ajouts, gardé sur le serveur : par jour, un album = une ligne.
	// Action principale : relancer les échecs.
	import { closeSheetAndGo } from '#lib/ui/sheets.js';
	import { confirmAction } from '#lib/stores.js';
	import { dlHistory, groupHistory, retryHistory, deleteHistory, historyLabel, albumOf } from '#lib/downloads.js';
	import { tree, findAlbum, albumUrl } from '#lib/library/data.js';
	import Sheet from '../ui/Sheet.svelte';
	import Icon from '../ui/Icon.svelte';
	import Cover from '../ui/Cover.svelte';

	let { onClose } = $props();
	let busy = $state(false);

	const dayKey = (iso) => iso.slice(0, 10);
	function dayLabel(iso) {
		const d = new Date(iso);
		const today = new Date();
		const yesterday = new Date();
		yesterday.setDate(today.getDate() - 1);
		if (d.toDateString() === today.toDateString()) return "Aujourd'hui";
		if (d.toDateString() === yesterday.toDateString()) return 'Hier';
		return d.toLocaleDateString('fr-FR', { weekday: 'long', day: 'numeric', month: 'long' });
	}

	let days = $derived.by(() => {
		const out = [];
		for (const h of $dlHistory) {
			const k = dayKey(h.created_at);
			if (out.at(-1)?.key !== k) out.push({ key: k, label: dayLabel(h.created_at), items: [] });
			out.at(-1).items.push(h);
		}
		return out.map((d) => ({ ...d, groups: groupHistory(d.items).map((g) => ({ ...g, path: albumOf(g) })) }));
	});
	let failed = $derived($dlHistory.filter((h) => h.status === 'error' && h.can_retry));

	async function retryAll() {
		busy = true;
		await retryHistory(failed);
		busy = false;
	}

	async function clearAll() {
		const ok = await confirmAction({
			title: "Vider l'historique ?",
			message: 'La liste est effacée, y compris les échecs à relancer.\nTa musique ne bouge pas.',
			confirmLabel: 'Vider', danger: true,
		});
		if (ok) deleteHistory('all');
	}
</script>

<Sheet title="Historique" sub="Tes derniers ajouts" tall {onClose}>
	{#if $dlHistory.length === 0}
		<div class="empty"><h2>Rien pour l'instant</h2><p>Tes ajouts apparaîtront ici.</p></div>
	{/if}
	{#each days as day (day.key)}
		<section>
			<h3 class="group-title">{day.label}</h3>
			<ul class="hist">
				{#each day.groups as g (g.key)}
					<li>
						<Cover label={g.album || g.items[0].title} size={40} />
						<div class="txt">
							<div class="t">{g.items.length > 1 ? g.album : g.items[0].title}</div>
							<div class="s">{g.artist}</div>
							<div class="s {g.status === 'error' ? 'error' : 'ok'}">{historyLabel(g)}</div>
						</div>
						{#if g.path && findAlbum($tree, g.path)}
							<button class="rv-pill sm" type="button" onclick={() => closeSheetAndGo(albumUrl(g.path))}>Voir</button>
						{/if}
					</li>
				{/each}
			</ul>
		</section>
	{/each}
	{#if $dlHistory.length > 0}
		<button class="link-btn clear" type="button" onclick={clearAll}>Vider l'historique</button>
	{/if}

	{#snippet foot()}
		{#if failed.length > 0}
			<div class="sheet-foot one">
				<button type="button" class="rv-pill solid big with-ico" onclick={retryAll} disabled={busy}>
					<Icon name="retry" />Relancer {failed.length > 1 ? `les ${failed.length} échecs` : "l'échec"}
				</button>
			</div>
		{/if}
	{/snippet}
</Sheet>

<style>
	h3 { margin: 0 0 4px; }
	.hist { list-style: none; margin: 0; padding: 0; }
	.hist li { display: grid; grid-template-columns: auto 1fr auto; gap: var(--s3); align-items: center; padding: 8px 0; border-bottom: 1px solid var(--rv-line); }
	.hist li:last-child { border-bottom: 0; }
	.txt { min-width: 0; }
	.t { font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
	.s { font-size: 13px; color: var(--rv-muted); }
	.s.error { color: var(--rv-danger-ink); }
	.s.ok { color: var(--rv-success-ink); }
	.clear { align-self: center; font-size: 13px; }
	.with-ico { display: inline-flex; align-items: center; justify-content: center; gap: 8px; }
</style>
