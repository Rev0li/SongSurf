<script module>
	// Recherche et onglet gardés quand on revient d'une page artiste / album
	import { writable } from 'svelte/store';
	const ui = writable({ seg: 'artists', q: '' });
</script>

<script>
	// Accueil de « Ma musique » (SSF-13) : recherche, Artistes / Albums / Titres,
	// bouton « À remplir », et pour les membres « Récupérer ma musique ».
	import { user } from '#lib/stores.js';
	import { myDownloads } from '#lib/downloads.js';
	import { openSheet } from '#lib/ui/sheets.js';
	import {
		tree, treeLoaded, todo, allAlbums, allSongs, artistUrl, albumUrl, coverUrl, pictureUrl, PLAYLISTS_DIR,
		songTitle, byTitle, plural, countSongs,
	} from '#lib/library/data.js';
	import { trackMenu } from '#lib/library/actions.js';
	import { matcher } from '#lib/utils.js';
	import Icon from '../ui/Icon.svelte';
	import { fadeIn, tabInk } from '#lib/ui/motion.js';
	import { slide } from 'svelte/transition';
	import Cover from '../ui/Cover.svelte';
	import TrackRow from './TrackRow.svelte';

	const PAGE = 200;
	let limit = $state(PAGE);

	let isAdmin = $derived($user?.role === 'admin');
	// Un dossier d'artiste sans album (juste une photo) n'a rien à montrer.
	let artists = $derived(($tree?.artists ?? []).filter((a) => a.albums?.length));
	let albums = $derived(allAlbums($tree));
	let songs = $derived(allSongs($tree).sort((a, b) => byTitle(songTitle(a.song.name), songTitle(b.song.name))));
	let todoCount = $derived(($todo ?? []).length);
	let todoSet = $derived(new Set(($todo ?? []).map((a) => a.path)));

	// Recherche permissive (accents, casse, ponctuation, ordre des mots) : un album
	// se trouve aussi par son artiste, un titre par son artiste ou son album.
	let q = $derived($ui.q.trim());
	let found = $derived.by(() => {
		if (!q) return null;
		const hit = matcher(q);
		return {
			artists: artists.filter((a) => hit(a.name)),
			albums: albums.filter(({ artist, album }) => hit(`${album.name} ${artist?.name ?? ''}`)),
			songs: songs.filter(({ artist, album, song }) => hit(`${song.name} ${artist?.name ?? ''} ${album.name}`)).slice(0, 100),
		};
	});

	const setSeg = (seg) => { ui.update((u) => ({ ...u, seg })); limit = PAGE; };
	const songSub = ({ artist, album }) => `${artist?.name ?? 'Playlist'} · ${album.name}`;
</script>

{#snippet artistGrid(list)}
	<div class="grid-artists">
		{#each list as a (a.path)}
			<a class="tile center" href={artistUrl(a.path)} data-vt="artist:{a.path}">
				<Cover src={a.has_picture ? pictureUrl(a.path) : ''} label={a.name} round />
				<span class="tile-name">{a.name}</span>
				<span class="tile-meta">{plural(a.albums.length, a.path === PLAYLISTS_DIR ? 'playlist' : 'album')}</span>
			</a>
		{/each}
	</div>
{/snippet}

{#snippet albumGrid(list)}
	<div class="grid-albums">
		{#each list as { artist, album } (album.path)}
			<a class="tile" href={albumUrl(album.path)} data-morph={album.path} data-vt="album:{album.path}">
				<Cover src={coverUrl(album.path)} label={album.name} radius={14} />
				{#if todoSet.has(album.path)}<span class="tile-badge" title="Infos à compléter" aria-label="Infos à compléter"></span>{/if}
				<span class="tile-name">{album.name}</span>
				<span class="tile-meta">{artist?.name ?? 'Playlist'} · {plural(album.songs?.length ?? 0, 'titre')}</span>
			</a>
		{/each}
	</div>
{/snippet}

{#snippet songList(list)}
	<ul class="rows">
		{#each list as s (s.song.path)}
			<TrackRow
				title={songTitle(s.song.name)} sub={songSub(s)} coverSrc={coverUrl(s.album.path)} coverLabel={s.album.name}
				onOpen={() => openSheet('editTrack', { path: s.song.path })}
				onMenu={() => trackMenu({ path: s.song.path, title: songTitle(s.song.name), sub: songSub(s), albumPath: s.album.path })}
			/>
		{/each}
	</ul>
{/snippet}

<section class="page">
	<div>
		<h1 class="ptitle">Ma musique</h1>
		{#if $tree}
			<p class="why sub">{isAdmin ? 'Bibliothèque Jellyfin · ' : ''}{plural(artists.length, 'artiste')} · {plural(songs.length, 'titre')}</p>
		{/if}
	</div>

	{#if !$tree && !$treeLoaded}
		<div class="spinner" aria-label="Chargement"></div>
	{:else if songs.length === 0}
		<div class="empty">
			<Icon name="music" size={32} />
			<h2>Ta bibliothèque est vide</h2>
			<p>Ajoute des titres depuis l'onglet Ajouter : ils apparaîtront ici, rangés par artiste et par album.</p>
			<a class="rv-pill gel with-ico" href="/"><Icon name="plus" />Ajouter de la musique</a>
		</div>
	{:else}
		<label class="search">
			<Icon name="search" />
			<input type="search" placeholder="Rechercher un artiste, un album, un titre" autocomplete="off"
				value={$ui.q} oninput={(e) => ui.update((u) => ({ ...u, q: e.currentTarget.value }))} aria-label="Rechercher dans ma musique" />
		</label>

		{#if todoCount > 0 && !q}
			<button type="button" class="todo" transition:slide={{ duration: 300 }} onclick={() => openSheet('fill', {})}>
				<span class="todo-ic"><Icon name="edit" size={16} /></span>
				<span class="todo-txt">
					<b>À remplir</b>
					<small>{plural(todoCount, 'album')} avec des infos manquantes : on les complète ensemble, étape par étape</small>
				</span>
				<Icon name="next" size={16} />
			</button>
		{/if}

		{#if found}
			{#if !found.artists.length && !found.albums.length && !found.songs.length}
				<div class="empty"><h2>Aucun résultat</h2><p>Rien ne correspond à « {$ui.q} ». Vérifie l'orthographe ou cherche un autre mot.</p></div>
			{/if}
			{#if found.artists.length}<div class="group-title">Artistes</div>{@render artistGrid(found.artists)}{/if}
			{#if found.albums.length}<div class="group-title">Albums</div>{@render albumGrid(found.albums)}{/if}
			{#if found.songs.length}<div class="group-title">Titres</div>{@render songList(found.songs)}{/if}
		{:else}
			<div class="seg segs" role="tablist" aria-label="Affichage"
				use:tabInk={{ selector: '[aria-selected="true"]', all: '.rv-key', key: $ui.seg, inset: true, radius: (i, n) => (i === 0 ? '6px 0 0 6px' : i === n - 1 ? '0 6px 6px 0' : '0') }}>
				<span class="ink" aria-hidden="true"></span>
				{#each [['artists', 'Artistes'], ['albums', 'Albums'], ['songs', 'Titres']] as [k, l] (k)}
					<button type="button" class="rv-key" role="tab" aria-selected={$ui.seg === k} onclick={() => setSeg(k)}>{l}</button>
				{/each}
			</div>
			{#key $ui.seg}
				<div class="seg-body" in:fadeIn>
					{#if $ui.seg === 'artists'}
						{@render artistGrid(artists)}
					{:else if $ui.seg === 'albums'}
						{@render albumGrid(albums)}
					{:else}
						{@render songList(songs.slice(0, limit))}
						{#if songs.length > limit}
							<button type="button" class="rv-pill" onclick={() => (limit += PAGE)}>Afficher {Math.min(PAGE, songs.length - limit)} titres de plus</button>
						{/if}
					{/if}
				</div>
			{/key}
		{/if}
	{/if}
</section>

{#if !isAdmin && songs.length > 0}
	<div class="recover-space" aria-hidden="true"></div>
	<div class="recover" class:lifted={$myDownloads.active}>
		<button type="button" class="rv-pill solid big block" onclick={() => openSheet('recover')}>
			<span class="with-ico"><Icon name="down" />Récupérer ma musique</span>
			<small>{plural(songs.length, 'titre')} · ZIP</small>
		</button>
	</div>
{/if}

<style>
	.sub { margin-top: 4px; font-size: 14px; }
	.with-ico { display: inline-flex; align-items: center; gap: 8px; }
	a.rv-pill { text-decoration: none; }
	.tile { text-decoration: none; }
	.search {
		display: flex; align-items: center; gap: 8px; padding: 0 12px; border-radius: 12px;
		background: var(--bg-4); color: var(--rv-muted);
	}
	.search input { flex: 1; min-width: 0; border: 0; background: none; outline: none; padding: 11px 0; color: var(--rv-ink); font: inherit; }
	.segs { display: grid; grid-template-columns: repeat(3, 1fr); }
	/* Touche choisie : une pastille (.ink) glisse sous les touches, devenues transparentes
	   sur le fond du groupe. lib/ui/motion.js */
	.segs { position: relative; isolation: isolate; background: var(--rv-surface); border-radius: var(--rv-radius-sm); }
	/* Pas d'enfoncement ici : seule la couleur passe d'une touche à l'autre. */
	.segs .rv-key { position: relative; z-index: 1; background: transparent; transform: none; box-shadow: 2px 2px 0 var(--rv-hard); }
	.segs .ink { position: absolute; left: 0; top: 0; z-index: 0; pointer-events: none; background: color-mix(in srgb, var(--rv-turq-ink) 22%, var(--rv-turq-soft)); }
	.segs .rv-key[aria-selected='true'] { color: var(--rv-turq-ink); font-weight: 700; }
	.segs .ink:global([data-ready]) { transition: transform .45s cubic-bezier(.3, .7, .2, 1), width .45s cubic-bezier(.3, .7, .2, 1), border-radius .45s; }
	@media (prefers-reduced-motion: reduce) { .segs .ink:global([data-ready]) { transition: none; } }
	.seg-body { display: flex; flex-direction: column; gap: var(--s4); }
	.todo {
		display: flex; align-items: center; gap: 12px; width: 100%; text-align: left; padding: 12px 14px;
		border-radius: 16px; background: var(--rv-warning-soft); border: 0; color: var(--rv-ink); font: inherit; cursor: pointer;
	}
	.todo-ic { width: 36px; height: 36px; border-radius: 50%; background: var(--rv-warning); color: var(--rv-on-accent); display: grid; place-items: center; flex: none; }
	.todo-txt { flex: 1; min-width: 0; display: flex; flex-direction: column; }
	.todo-txt small { color: var(--rv-muted); font-size: 13px; }
	.recover {
		position: fixed; z-index: 150; left: 0; right: 0; bottom: calc(var(--tabbar-h) + var(--safe-b));
		padding: 12px var(--s4); max-width: var(--content-w); margin: 0 auto;
		background: linear-gradient(to top, var(--rv-bg) 70%, transparent);
	}
	.recover .rv-pill { display: flex; justify-content: space-between; align-items: center; }
	.recover small { font-weight: 500; opacity: .75; }
	.recover.lifted { bottom: calc(var(--tabbar-h) + var(--safe-b) + 64px); }
	.recover-space { height: 72px; }
	@media (min-width: 900px) {
		.recover { position: static; padding: var(--s5) 0 0; background: none; }
		.recover-space { display: none; }
	}
</style>
