<script>
	// Compte : pseudo, rôle, thème, retour au portail.
	import { user, theme } from '$lib/stores.js';
	import Sheet from '../ui/Sheet.svelte';
	import Icon from '../ui/Icon.svelte';

	let { onClose } = $props();
	let isAdmin = $derived($user?.role === 'admin');
</script>

<Sheet title={$user?.pseudo ?? 'Mon compte'} sub={isAdmin ? 'Administrateur · bibliothèque Jellyfin' : 'Membre'} {onClose}>
	<div class="f">
		<span class="flab">Thème</span>
		<div class="themes" role="group" aria-label="Thème">
			<button type="button" class="rv-pill sm" class:solid={$theme === 'light'}
				aria-pressed={$theme === 'light'} onclick={() => theme.set('light')}><Icon name="sun" size={16} />Clair</button>
			<button type="button" class="rv-pill sm" class:solid={$theme === 'dark'}
				aria-pressed={$theme === 'dark'} onclick={() => theme.set('dark')}><Icon name="moon" size={16} />Sombre</button>
		</div>
	</div>
	<a class="rv-pill block" href="/logout"><Icon name="back" size={18} />Retour au portail</a>
	<p class="why">Tes téléchargements en cours continuent même si tu quittes SongSurf.</p>
</Sheet>

<style>
	.themes { display: flex; gap: var(--s2); }
	.themes .rv-pill { display: inline-flex; gap: 6px; align-items: center; }
	a.rv-pill { display: inline-flex; gap: 8px; align-items: center; justify-content: center; text-decoration: none; }
</style>
