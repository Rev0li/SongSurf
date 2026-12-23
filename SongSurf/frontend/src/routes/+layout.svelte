<script>
	import '#lib/styles/design-system.css';
	import '#lib/styles/components.css';
	import '#lib/styles/layouts.css';
	import '#lib/styles/app.css';

	import { onMount, onDestroy } from 'svelte';
	import { api } from '#lib/api.js';
	import { user, downloadStatus, theme, addToast } from '#lib/stores.js';
	import { ingestStatus } from '#lib/downloads.js';
	import { refreshLibrary } from '#lib/library/data.js';
	import Toast from '#lib/components/Toast.svelte';
	import ConfirmModal from '#lib/components/ConfirmModal.svelte';
	import TopBar from '#lib/components/shell/TopBar.svelte';
	import Tabs from '#lib/components/shell/Tabs.svelte';
	import TabBar from '#lib/components/shell/TabBar.svelte';
	import MiniBar from '#lib/components/shell/MiniBar.svelte';
	import SheetHost from '#lib/components/sheets/SheetHost.svelte';
	import { page } from '$app/state';
	import { fadeIn } from '#lib/ui/motion.js';
	/**
	 * @typedef {Object} Props
	 * @property {import('svelte').Snippet} [children]
	 */

	/** @type {Props} */
	let { children } = $props();
	// Ajouter ⇄ Ma musique : le nouveau contenu entre en fondu (les barres ne bougent pas).
	let section = $derived(page.url.pathname.startsWith('/library') ? 'library' : 'add');

	let pollInterval;
	let unsubTheme;
	let libraryRefresh = null;

	async function pollStatus() {
		try {
			const st = await api.getStatus();
			downloadStatus.set(st);

			// Titre terminé → « Ma musique » se met à jour (regroupé : un album = une
			// rafale de titres). Échec (cookies, âge…) → message + « Réessayer » dans « En cours ».
			const { completed, failed } = await ingestStatus(st);
			if (completed.length && !libraryRefresh) {
				libraryRefresh = setTimeout(() => { libraryRefresh = null; refreshLibrary(); }, 2500);
			}
			if (failed.length === 1) addToast(`« ${failed[0].title} » : ${failed[0].error}`, 'error', 8000);
			else if (failed.length) addToast(`${failed.length} ajouts en échec : ${failed[0].error}`, 'error', 8000);
		} catch {
			// ignore transient errors
		}
	}

	onMount(async () => {
		// Thème : posé par app.html avant le rendu, partagé avec le portail par cookie
		theme.set(document.documentElement.dataset.theme);
		const applyTheme = (t) => {
			// data-theme : lu par les tokens MyCss (SSF-07)
			document.documentElement.dataset.theme = t === 'dark' ? 'dark' : 'light';
			document.querySelector('meta[name="theme-color"]')?.setAttribute('content', t === 'dark' ? '#121113' : '#EEECE8');
		};
		unsubTheme = theme.subscribe((t) => {
			const html = document.documentElement;
			// Pas de changement = pas d'écriture : tant que rien n'est choisi, on suit le système
			if (html.dataset.theme === t) return;
			// Cookie sur le domaine du portail : les sous-domaines ne partagent pas localStorage
			const shared = location.protocol === 'https:' ? `; Domain=${location.hostname.replace(/^songsurf\./, '')}; Secure` : '';
			document.cookie = `rv_theme=${t}; Path=/; Max-Age=31536000; SameSite=Lax${shared}`;
			// Clair ⇄ sombre : fondu enchaîné de toute la page (app.css, .vt-theme)
			// au lieu d'une bascule sèche des couleurs.
			if (!document.startViewTransition || matchMedia('(prefers-reduced-motion: reduce)').matches) {
				applyTheme(t);
				return;
			}
			html.classList.add('vt-theme');
			document.startViewTransition(() => applyTheme(t)).finished.finally(() => html.classList.remove('vt-theme'));
		});

		// Load user identity
		try {
			const me = await api.me();
			user.set(me);
		} catch {
			// DEV_MODE or unauthenticated — user stays null
		}

		pollStatus();
		pollInterval = setInterval(pollStatus, 1500);
	});

	// Changé entre-temps dans le portail ou un autre onglet
	function syncTheme() {
		const saved = document.cookie.match(/(?:^|; )rv_theme=(dark|light)/)?.[1];
		if (saved) theme.set(saved);
	}

	onDestroy(() => {
		clearInterval(pollInterval);
		clearTimeout(libraryRefresh);
		unsubTheme?.();
	});
</script>

<svelte:head>
	<link rel="preload" href="/fonts/jgs_font-webfont.woff2" as="font" type="font/woff2" crossorigin="anonymous" />
</svelte:head>

<svelte:window onpageshow={syncTheme} />
<svelte:document onvisibilitychange={syncTheme} />

<Toast />
<ConfirmModal />

<TopBar />
<Tabs />
<main class="shell-main">
	{#key section}<div in:fadeIn>{@render children?.()}</div>{/key}
	{#if $user?.version}<footer class="why version">SongSurf {$user.version}</footer>{/if}
</main>
<MiniBar />
<TabBar />
<SheetHost />
