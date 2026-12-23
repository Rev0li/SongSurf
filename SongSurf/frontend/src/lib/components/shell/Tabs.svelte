<script>
	// Ordinateur : logo et onglets de SongSurf, sous la barre commune.
	// Sur mobile, les onglets sont en bas (TabBar) et le logo est inutile.
	import { page } from '$app/state';
	import Icon from '../ui/Icon.svelte';
	import { tabInk } from '#lib/ui/motion.js';

	let onLibrary = $derived(page.url.pathname.startsWith('/library'));
</script>

<div class="app-head">
	<a class="logo" href="/" aria-label="SongSurf, accueil">SongSurf</a>
	<nav aria-label="SongSurf" use:tabInk={{ selector: '[aria-current="page"]', key: onLibrary }}>
		<span class="ink" aria-hidden="true"></span>
		<a class="rv-nav-link" href="/" aria-current={onLibrary ? undefined : 'page'}><Icon name="plus" size={18} />Ajouter</a>
		<a class="rv-nav-link" href="/library" aria-current={onLibrary ? 'page' : undefined}><Icon name="music" size={18} />Ma musique</a>
	</nav>
</div>

<style>
	.app-head { display: none; }
	@media (min-width: 900px) {
		.app-head { display: flex; align-items: center; justify-content: space-between; max-width: var(--content-w); margin: 0 auto; padding: 36px var(--s4) var(--s2); }
	}
	.logo { font-family: var(--font-logo); font-size: 40px; line-height: 1; letter-spacing: .5px; color: var(--rv-ink); text-decoration: none; }
	nav { position: relative; display: flex; gap: var(--s4); }
	nav a { gap: 6px; }
	/* Soulignement de la page courante : un seul trait (.ink) qui glisse d'un onglet à l'autre (lib/ui/motion.js) */
	nav a[aria-current='page'], nav a[aria-current='page']:hover { border-bottom-color: transparent; }
	.ink { position: absolute; left: 0; top: 0; pointer-events: none; border-bottom: var(--rv-line-w) solid var(--rv-turq-ink); }
	.ink:global([data-ready]) { transition: transform .45s cubic-bezier(.3, .7, .2, 1), width .45s cubic-bezier(.3, .7, .2, 1); }
	@media (prefers-reduced-motion: reduce) { .ink:global([data-ready]) { transition: none; } }
</style>
