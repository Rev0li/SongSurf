<script>
	// Compte : pseudo, rôle, retour au portail (le thème est dans la barre du haut).
	import { user } from '$lib/stores.js';
	import Sheet from '../ui/Sheet.svelte';
	import Icon from '../ui/Icon.svelte';

	let { onClose } = $props();
	let isAdmin = $derived($user?.role === 'admin');
</script>

<Sheet title={$user?.pseudo ?? 'Mon compte'} sub={isAdmin ? 'Administrateur · bibliothèque Jellyfin' : 'Membre'} {onClose}>
	<a class="rv-pill block" href="/logout"><Icon name="back" size={18} />Retour au portail</a>
	<p class="why">Tes téléchargements en cours continuent même si tu quittes SongSurf.</p>
</Sheet>

<style>
	a.rv-pill { display: inline-flex; gap: 8px; align-items: center; justify-content: center; text-decoration: none; }
</style>
