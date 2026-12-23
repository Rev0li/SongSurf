<script>
	// « En cours » (SSF-13) : une ligne par ajout — un album = une seule ligne
	// « 3 / 12 titres » avec sa barre —, puis les échecs (Réessayer) et les
	// terminés des dernières 24 h, regroupés par album ; tout le reste dans « Historique ».
	import { goto } from '$app/navigation';
	import { confirmAction } from '#lib/stores.js';
	import { myDownloads, dlHistory, groupHistory, albumKey, albumOf, historyLabel, isVideo, retryHistory, deleteHistory, cancelDownload } from '#lib/downloads.js';
	import { albumUrl } from '#lib/library/data.js';
	import { openSheet } from '#lib/ui/sheets.js';
	import { primaryArtist } from '#lib/utils.js';
	import Icon from '../ui/Icon.svelte';
	import Cover from '../ui/Cover.svelte';

	const MAX_GROUPS = 5;             // par type ; le reste est dans l'historique
	const RECENT_MS = 24 * 3600 * 1000;

	let d = $derived($myDownloads);
	// Un album encore en cours n'apparaît pas aussi dans les terminés
	let busyAlbums = $derived(new Set(d.jobs.filter((j) => j.isAlbum).map((j) => albumKey(j.artist, j.album))));
	let failed = $derived($dlHistory.filter((h) => h.status === 'error'));
	let retriable = $derived(failed.filter((h) => h.can_retry));
	let allErrors = $derived(groupHistory(failed));
	let errors = $derived(allErrors.slice(0, MAX_GROUPS));
	let done = $derived(groupHistory($dlHistory.filter((h) => h.status !== 'error'
		&& Date.now() - new Date(h.created_at).getTime() < RECENT_MS
		&& !busyAlbums.has(albumKey(h.artist, h.album)))).slice(0, MAX_GROUPS));
	let hasAny = $derived(d.active || errors.length > 0 || done.length > 0);

	let retrying = $state(false);
	async function retry(items) {
		if (retrying) return;
		retrying = true;
		await retryHistory(items);
		retrying = false;
	}

	async function stop(j) {
		if (j.isAlbum) {
			const ok = await confirmAction({
				title: `Arrêter « ${j.album || j.title} » ?`,
				message: 'Les titres déjà téléchargés restent dans Ma musique.',
				confirmLabel: 'Arrêter', cancelLabel: 'Continuer', danger: true,
			});
			if (!ok) return;
		}
		cancelDownload(j.jobId);
	}

	function see(g) {
		const album = albumOf(g);
		goto(album ? albumUrl(album) : '/library');
	}

	function waitLabel(j, i) {
		if (j.done > 0) return d.waitingOther ? 'En pause : un autre membre passe avant' : 'Titre suivant…';
		return i === 0 && !d.running && !d.waitingOther ? 'Le prochain' : 'En attente';
	}
</script>

{#if hasAny}
	<section class="dl" aria-labelledby="dl-title">
		<h2 class="sec-title" id="dl-title">
			En cours {#if d.count > 0}<span class="count-pill">{d.count}</span>{/if}
			{#if $dlHistory.length > 0}<button class="link-btn small right" type="button" onclick={() => openSheet('history')}>Historique</button>{/if}
		</h2>

		{#if d.waitingOther}
			<p class="note">Un autre membre utilise SongSurf. Tes titres partent juste après{d.songsBefore > 0 ? ` (ton tour dans ${d.songsBefore} titre${d.songsBefore > 1 ? 's' : ''})` : ''}.</p>
		{/if}

		<ul class="qlist">
			{#each d.jobs as j, i (j.key)}
				<li class="qitem">
					<Cover label={j.album || j.title} size={44} />
					<div class="txt">
						<div class="t">{j.isAlbum ? j.album || j.title : j.title}</div>
						<div class="s">{primaryArtist(j.artist)}{j.isAlbum ? ` · ${j.done} / ${j.total} titres` : ''}</div>
						{#if j.active}
							{#if j.isAlbum && j.currentTitle}<div class="s now">{j.currentTitle}</div>{/if}
						{:else}
							<div class="s">{waitLabel(j, i)}</div>
						{/if}
						{#if j.active || j.done > 0}
							<div class="bar" aria-hidden="true"><i style="width:{j.percent}%"></i></div>
						{/if}
					</div>
					<div class="end">
						{#if j.active || j.done > 0}<span class="pct">{Math.floor(j.percent)} %</span>{/if}
						<button class="rv-icon-btn" type="button" onclick={() => stop(j)} aria-label="Arrêter {j.isAlbum ? j.album || j.title : j.title}"><Icon name="close" size={16} /></button>
					</div>
				</li>
			{/each}
			{#each errors as g (g.key)}
				{@const many = g.items.length > 1}
				<li class="qitem">
					<Cover label={g.album || g.items[0].title} size={44} />
					<div class="txt">
						<div class="t">{many ? g.album : g.items[0].title}</div>
						<div class="s">{many ? g.items.map((h) => h.title).join(', ') : g.artist}</div>
						<div class="s error">{historyLabel(g)}</div>
						<div class="acts">
							{#if g.items.some((h) => h.can_retry)}
								<button class="rv-pill sm with-ico" type="button" onclick={() => retry(g.items)} disabled={retrying}>
									<Icon name="retry" size={16} />{many ? 'Tout réessayer' : 'Réessayer'}
								</button>
							{/if}
							<button class="rv-pill sm" type="button" onclick={() => deleteHistory(g.items)}>{g.items.some((h) => h.can_retry) ? 'Annuler' : 'Retirer'}</button>
						</div>
					</div>
				</li>
			{/each}
			{#each done as g (g.key)}
				{@const many = g.items.length > 1}
				<li class="qitem">
					<Cover label={g.album || g.items[0].title} size={44} />
					<div class="txt">
						<div class="t">{many ? g.album : g.items[0].title}</div>
						<div class="s">{g.artist}</div>
						<div class="s ok">{historyLabel(g)}</div>
					</div>
					{#if !isVideo(g)}<button class="rv-pill sm" type="button" onclick={() => see(g)}>Voir</button>{/if}
				</li>
			{/each}
		</ul>
		{#if allErrors.length > 1 && retriable.length > 0}
			<button class="rv-pill with-ico self-start" type="button" onclick={() => retry(retriable)} disabled={retrying}>
				<Icon name="retry" size={16} />{retriable.length > 1 ? `Relancer les ${retriable.length} échecs` : "Relancer l'échec"}
			</button>
		{/if}
	</section>
{:else if $dlHistory.length > 0}
	<button class="link-btn small center" type="button" onclick={() => openSheet('history')}>Voir l'historique</button>
{/if}

<style>
	.dl { display: flex; flex-direction: column; gap: 6px; }
	.right { margin-left: auto; }
	.small { font-size: 13px; }
	.qlist { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; }
	.qitem { display: grid; grid-template-columns: auto 1fr auto; gap: var(--s3); align-items: center; padding: 8px 0; border-bottom: 1px solid var(--rv-line); }
	.qitem:last-child { border-bottom: 0; }
	.txt { min-width: 0; display: flex; flex-direction: column; gap: 1px; }
	.t { font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
	.s { font-size: 13px; color: var(--rv-muted); }
	.s.error { color: var(--rv-danger-ink); }
	.s.ok { color: var(--rv-success-ink); }
	.s.now { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
	.bar { margin-top: 6px; }
	.end { display: flex; align-items: center; gap: 4px; }
	.self-start { align-self: flex-start; margin-top: 6px; }
	.center { align-self: center; }
	.acts { display: flex; align-items: center; gap: var(--s2); margin-top: 6px; }
	.with-ico { display: inline-flex; align-items: center; gap: 6px; }
</style>
