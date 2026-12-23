<script>
	// « Ajouter » (SSF-13) : coller un lien, vérifier la fiche, suivre les téléchargements.
	import AddForm from '#lib/components/add/AddForm.svelte';
	import DownloadList from '#lib/components/add/DownloadList.svelte';
	import { onMount } from 'svelte';
	import { openSheet } from '#lib/ui/sheets.js';
	import { extensionOffer, checkExtension } from '#lib/extension.js';
	import { dailyLeft, myDownloads, dlHistory } from '#lib/downloads.js';

	let idle = $derived(!$myDownloads.active && $dlHistory.length === 0);
	onMount(checkExtension);
</script>

<svelte:head>
	<title>Ajouter — SongSurf</title>
</svelte:head>

<section class="page">
	<div>
		<h1 class="ptitle">Ajouter</h1>
		<p class="psub-top why">Colle un lien YouTube Music : titre, album ou playlist.</p>
	</div>

	<AddForm />

	{#if $dailyLeft !== null}
		<p class="why center">
			{$dailyLeft > 0
				? `Encore ${$dailyLeft} ajout${$dailyLeft > 1 ? 's' : ''} possible${$dailyLeft > 1 ? 's' : ''} aujourd'hui`
				: "Limite du jour atteinte : tu pourras ajouter d'autres titres demain."}
		</p>
	{/if}

	<DownloadList />

	{#if idle}
		<div class="ss-card help">
			<h2>Comment faire ?</h2>
			<ol>
				<li>Ouvre YouTube Music et choisis un titre, un album ou une playlist.</li>
				<li>Appuie sur <b>Partager</b> puis <b>Copier le lien</b>.</li>
				<li>Reviens ici et appuie sur <b>Coller le lien copié</b>.</li>
			</ol>
		</div>
	{/if}

	{#if $extensionOffer}
		<div class="ss-card ext">
			<p>{$extensionOffer === 'update' ? "Une nouvelle version de l'extension est disponible." : 'Ajoute en un clic, directement depuis YouTube Music.'}</p>
			<button class="rv-pill sm" type="button" onclick={() => openSheet('extension', { update: $extensionOffer === 'update' })}>
				{$extensionOffer === 'update' ? "Mettre à jour l'extension" : "Installer l'extension"}
			</button>
		</div>
	{/if}
</section>

<style>
	.psub-top { margin-top: 4px; font-size: 14px; }
	.center { text-align: center; }
	.ext { display: flex; flex-direction: row; align-items: center; justify-content: space-between; gap: var(--s4); }
	.ext p { margin: 0; }
	.help h2 { margin: 0; font-size: 15px; }
	.help ol { margin: 0; padding-left: 20px; display: flex; flex-direction: column; gap: 4px; color: var(--rv-muted); font-size: 14px; }
</style>
