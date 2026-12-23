<script>
	// Installer (ou mettre à jour) l'extension : le tutoriel, et le téléchargement dessous.
	import { addToast } from '#lib/stores.js';
	import { ZIP_URL } from '#lib/extension.js';
	import Sheet from '../ui/Sheet.svelte';
	import Icon from '../ui/Icon.svelte';

	let { update = false, onClose } = $props();
	const PAGE = 'chrome://extensions';

	// Un site n'a pas le droit d'ouvrir une page chrome:// : on copie l'adresse.
	async function copy() {
		try { await navigator.clipboard.writeText(PAGE); addToast('Adresse copiée', 'success'); }
		catch { addToast(`Tape ${PAGE} dans la barre d'adresse`, 'info'); }
	}
</script>

{#snippet address()}
	<button class="rv-pill sm copy" type="button" onclick={copy}><Icon name="clip" size={16} />Copier {PAGE}</button>
{/snippet}

<Sheet title={update ? "Mettre à jour l'extension" : "Installer l'extension"} sub="Sur ordinateur, avec Chrome, Edge ou Brave" {onClose}>
	{#if update}
		<ol>
			<li><b>Télécharge</b> la nouvelle version avec le bouton ci-dessous.</li>
			<li><b>Décompresse-la</b> dans le dossier de l'ancienne, en remplaçant les fichiers.</li>
			<li>
				<b>Ouvre la page des extensions</b> : colle cette adresse dans un nouvel onglet.
				{@render address()}
			</li>
			<li><b>Clique sur la flèche ronde</b> de SongSurf Clip, puis recharge YouTube Music.</li>
		</ol>
	{:else}
		<ol>
			<li><b>Télécharge</b> l'extension avec le bouton ci-dessous.</li>
			<li><b>Décompresse le fichier</b> dans un dossier que tu gardes : si tu le supprimes, l'extension disparaît.</li>
			<li>
				<b>Ouvre la page des extensions</b> : colle cette adresse dans un nouvel onglet.
				{@render address()}
			</li>
			<li>
				<b>Active le mode développeur</b>, en haut à droite.
				<img src="/help/extension-mode.webp" alt="L'interrupteur « Mode développeur », activé" width="220" height="48" />
			</li>
			<li>
				<b>Clique sur « Charger l'extension non empaquetée »</b> et choisis le dossier.
				<img src="/help/extension-charger.webp" alt="Le bouton « Charger l'extension non empaquetée », en haut à gauche" width="270" height="48" />
			</li>
			<li><b>Ouvre YouTube Music</b> : sur un titre, un album ou un artiste, le bouton « + SongSurf » apparaît en bas à droite.</li>
		</ol>
	{/if}
	<p class="why">À chaque ajout, l'extension envoie ta connexion YouTube (cookies) au serveur de SongSurf. Il s'en sert pour télécharger tes titres.</p>

	{#snippet foot()}
		<div class="sheet-foot one">
			<a class="rv-pill gel big with-ico" href={ZIP_URL} download><Icon name="down" />Télécharger l'extension</a>
		</div>
	{/snippet}
</Sheet>

<style>
	ol { margin: 0; padding: 0; list-style: none; counter-reset: step; display: flex; flex-direction: column; gap: var(--s4); }
	li { counter-increment: step; position: relative; padding-left: 40px; min-height: 28px; line-height: 1.5; padding-top: 2px; }
	li::before {
		content: counter(step); position: absolute; left: 0; top: 0; width: 28px; height: 28px;
		display: grid; place-items: center; border-radius: 50%; border: var(--rv-line-w) solid var(--rv-ink); font-weight: 700; font-size: 14px;
	}
	.copy { display: flex; width: fit-content; gap: 6px; margin-top: var(--s2); }
	img { display: block; max-width: 100%; height: auto; margin-top: var(--s2); border: 1px solid var(--rv-line); border-radius: var(--rv-radius-xs, 6px); }
	.with-ico { display: inline-flex; align-items: center; justify-content: center; gap: 8px; }
</style>
