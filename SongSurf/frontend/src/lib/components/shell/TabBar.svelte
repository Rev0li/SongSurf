<script>
	// Onglets du bas (mobile). Toucher « Ma musique » quand on y est déjà ramène
	// à l'accueil de la bibliothèque, comme dans une appli de musique.
	import { page } from '$app/state';
	import Icon from '../ui/Icon.svelte';
	import { tabInk } from '$lib/ui/motion.js';

	let onLibrary = $derived(page.url.pathname.startsWith('/library'));
</script>

<nav class="tabbar" aria-label="Navigation" use:tabInk={{ selector: '[aria-current="page"]', key: onLibrary }}>
	<span class="ink" aria-hidden="true"></span>
	<a href="/" aria-current={onLibrary ? undefined : 'page'}><Icon name="plus" size={24} />Ajouter</a>
	<a href="/library" aria-current={onLibrary ? 'page' : undefined}><Icon name="music" size={24} />Ma musique</a>
</nav>

<style>
	.tabbar {
		position: fixed; left: 0; right: 0; bottom: 0; z-index: 200;
		display: grid; grid-template-columns: 1fr 1fr;
		height: calc(var(--tabbar-h) + var(--safe-b)); padding-bottom: var(--safe-b);
		background: color-mix(in srgb, var(--rv-bg) 94%, transparent); backdrop-filter: blur(10px);
		border-top: 1px solid var(--rv-line);
	}
	a {
		display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 2px;
		font-size: 11.5px; font-weight: 600; color: var(--text-3); text-decoration: none;
	}
	a[aria-current='page'] { color: var(--rv-ink); }
	a[aria-current='page'] :global(.ico) { color: var(--rv-turq-ink); }
	/* Trait turquoise au-dessus de l'onglet courant, qui glisse d'un onglet à l'autre (lib/ui/motion.js) */
	.ink { position: absolute; left: 0; top: 0; pointer-events: none; }
	.ink::before { content: ''; position: absolute; top: -1px; left: 50%; width: 36px; margin-left: -18px; height: 3px; border-radius: 0 0 3px 3px; background: var(--rv-turq-ink); }
	.ink:global([data-ready]) { transition: transform .45s cubic-bezier(.3, .7, .2, 1); }
	@media (prefers-reduced-motion: reduce) { .ink:global([data-ready]) { transition: none; } }
	@media (min-width: 900px) { .tabbar { display: none; } }
</style>
