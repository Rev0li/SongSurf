<script>
	// Barre commune du site (SSF-21) : le même modèle que dans le portail, tiré de la
	// vitrine MyCss (.rv-nav, .rv-seg, .rv-menu). Toute retouche du style se fait dans
	// MyCss ; toute retouche du contenu, dans les deux applications (rev0auth :
	// lib/AppNav.svelte). Les onglets de SongSurf sont dessous (Tabs) ou en bas (TabBar).
	import { user, theme } from '#lib/stores.js';
	import Icon from '../ui/Icon.svelte';

	let open = $state(false);
	let imageFailed = $state(false);
	let account = $state(null);

	let pseudo = $derived(($user?.pseudo ?? $user?.sub ?? '').trim());
	let dark = $derived($theme === 'dark');
	// Espace membre du portail ; /logout y redirige aussi (ancre comprise) tant que
	// l'identité n'est pas chargée. Le portail répond aux ancres du menu.
	let home = $derived($user?.home_url || '/logout');
	let avatar = $derived(URL.canParse($user?.home_url) && pseudo ? new URL(`/members/avatar/${encodeURIComponent(pseudo)}`, $user.home_url).href : null);

	// Vers le portail (autre adresse) : la page s'efface avant que le navigateur
	// change de site, l'autre côté apparaît en fondu (app.css).
	function leave(e) {
		if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
		if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
		e.preventDefault();
		const { href } = e.currentTarget;
		document.documentElement.classList.add('page-leaving');
		setTimeout(() => { location.href = href; }, 180);
	}
</script>

<!-- Retour arrière depuis le cache du navigateur : la page revient telle qu'on l'a quittée (effacée) -->
<svelte:window
	onpageshow={(e) => { if (e.persisted) document.documentElement.classList.remove('page-leaving'); }}
	onclick={(e) => { if (open && !account?.contains(e.target)) open = false; }}
	onkeydown={(e) => { if (e.key === 'Escape') open = false; }}
/>

<header class="rv-nav">
	<a class="rv-brand" href={home} onclick={leave}>rev0li</a>
	<nav class="rv-seg" aria-label="Applications">
		<a href={home} onclick={leave}>Mon espace</a>
		<a href="/" aria-current="page">SongSurf</a>
	</nav>
	<div class="rv-nav-end" bind:this={account}>
		<button class="rv-icon-btn" type="button" onclick={() => theme.set(dark ? 'light' : 'dark')}
			aria-label={dark ? 'Passer en thème clair' : 'Passer en thème sombre'} title={dark ? 'Thème clair' : 'Thème sombre'}>
			<Icon name={dark ? 'sun' : 'moon'} size={20} />
		</button>
		<button class="rv-avatar" type="button" aria-label="Mon compte ({pseudo || 'inconnu'})" aria-expanded={open} onclick={() => { open = !open; }}>
			{#if avatar && !imageFailed}<img src={avatar} alt="" onerror={() => { imageFailed = true; }} />{:else}{pseudo.charAt(0).toUpperCase() || '?'}{/if}
		</button>
		<div class="rv-menu" hidden={!open}>
			<a href="{home}#mot-de-passe" onclick={leave}>Mot de passe</a>
			<a href="{home}#avatar" onclick={leave}>Avatar</a>
			{#if $user?.role === 'admin'}<a href="{home}#console" onclick={leave}>Console</a>{/if}
			<a href="{home}#deconnexion" onclick={leave}>Déconnexion</a>
			<hr />
			<a class="danger" href="{home}#supprimer" onclick={leave}>Supprimer le compte</a>
		</div>
	</div>
</header>

<style>
	.rv-icon-btn { color: var(--rv-ink); }
</style>
