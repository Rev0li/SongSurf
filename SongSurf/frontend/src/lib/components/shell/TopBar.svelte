<script>
	// Barre du haut : retour au portail, logo, thème, compte. Sur grand écran, elle porte
	// aussi les onglets (sur mobile ils sont en bas, voir TabBar).
	import { page } from '$app/state';
	import { user, theme } from '$lib/stores.js';
	import { openSheet } from '$lib/ui/sheets.js';
	import Icon from '../ui/Icon.svelte';
	import { tabInk } from '$lib/ui/motion.js';

	let initial = $derived(($user?.pseudo ?? $user?.sub ?? '?').trim().charAt(0).toUpperCase() || '?');
	let onLibrary = $derived(page.url.pathname.startsWith('/library'));
	let dark = $derived($theme === 'dark');
</script>

<header class="topbar">
	<div class="left">
		<a class="home" href="/logout" title="Retour au portail">
			<Icon name="back" size={16} /><span class="home-label">Mon espace</span>
		</a>
		<nav class="top-tabs" aria-label="Navigation" use:tabInk={{ selector: '[aria-current="page"]', key: onLibrary }}>
			<span class="ink" aria-hidden="true"></span>
			<a class="rv-nav-link" href="/" aria-current={onLibrary ? undefined : 'page'}><Icon name="plus" size={18} />Ajouter</a>
			<a class="rv-nav-link" href="/library" aria-current={onLibrary ? 'page' : undefined}><Icon name="music" size={18} />Ma musique</a>
		</nav>
	</div>
	<a class="logo" href="/" aria-label="SongSurf, accueil">SongSurf</a>
	<div class="right">
		<!-- Thème clair / sombre : même place que dans rev0auth (futur en-tête commun) -->
		<button class="rv-icon-btn theme" type="button" onclick={() => theme.set(dark ? 'light' : 'dark')}
			aria-label={dark ? 'Passer en thème clair' : 'Passer en thème sombre'} title={dark ? 'Thème clair' : 'Thème sombre'}>
			<Icon name={dark ? 'sun' : 'moon'} size={20} />
		</button>
		<button class="rv-avatar avatar" type="button" onclick={() => openSheet('account')} aria-label="Mon compte ({$user?.pseudo ?? 'inconnu'})">
			{initial}
			{#if $user?.role === 'admin'}<span class="badge-admin">ADMIN</span>{/if}
		</button>
	</div>
</header>

<style>
	.topbar {
		position: sticky; top: 0; z-index: 100; height: var(--topbar-h);
		display: grid; grid-template-columns: 1fr auto 1fr; align-items: center; gap: var(--s2);
		padding: 0 var(--s4); background: color-mix(in srgb, var(--rv-bg) 92%, transparent);
		backdrop-filter: blur(10px); border-bottom: 1px solid var(--rv-line);
	}
	.left { justify-self: start; display: flex; align-items: center; gap: var(--s4); min-width: 0; }
	.home {
		display: inline-flex; align-items: center; gap: 2px;
		font-size: 13px; color: var(--rv-muted); text-decoration: none; padding: 6px 4px; white-space: nowrap;
	}
	.home:hover { color: var(--rv-ink); }
	.logo { font-family: var(--font-logo); font-size: clamp(22px, 7vw, 28px); line-height: 1; letter-spacing: .5px; white-space: nowrap; color: var(--rv-ink); text-decoration: none; }
	.top-tabs { display: none; }
	.right { justify-self: end; display: flex; align-items: center; gap: var(--s1); }
	/* Avatar : .rv-avatar de MyCss (cercle bordé d'encre), lettre au centre ; overflow visible pour le badge */
	.avatar { overflow: visible; display: grid; place-items: center; cursor: pointer; color: var(--rv-ink); font: inherit; font-weight: 700; padding: 0; }
	.badge-admin {
		position: absolute; right: -6px; bottom: -4px; font-size: 9px; font-weight: 700; line-height: 1;
		background: var(--rv-ink); color: var(--rv-bg); border-radius: 6px; padding: 2px 4px;
	}
	/* Très petits écrans (320 px) : la flèche seule, pour laisser le titre au centre. */
	@media (max-width: 359px) { .home-label { display: none; } }
	@media (min-width: 900px) {
		.logo { font-size: 34px; }
		.top-tabs { display: flex; gap: var(--s1); }
		.top-tabs { gap: var(--s3); }
		/* .rv-nav-link de MyCss ; la page courante garde le soulignement turquoise */
		.top-tabs a { gap: 6px; color: var(--rv-muted); }
		.top-tabs a[aria-current='page'] { color: var(--rv-turq-ink); }
		/* Soulignement de la page courante : un seul trait (.ink) qui glisse d'un onglet à l'autre (lib/ui/motion.js) */
		.top-tabs { position: relative; }
		.top-tabs a[aria-current='page'], .top-tabs a[aria-current='page']:hover { border-bottom-color: transparent; }
		.ink { position: absolute; left: 0; top: 0; pointer-events: none; border-bottom: var(--rv-line-w) solid var(--rv-turq-ink); }
		.ink:global([data-ready]) { transition: transform .45s cubic-bezier(.3, .7, .2, 1), width .45s cubic-bezier(.3, .7, .2, 1); }
	}
	@media (min-width: 900px) and (prefers-reduced-motion: reduce) {
		.ink:global([data-ready]) { transition: none; }
	}
</style>
