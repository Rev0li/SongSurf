// Extension Chrome « SongSurf Clip » : installée ? à jour ? (SSF-22)
// Elle répond sa version à cette page seulement (externally_connectable, manifest.json).
import { writable } from 'svelte/store';

// Même identifiant que SONGSURF_EXTENSION_ID (server/core/config.py), testé.
const EXTENSION_ID = 'ojhafabhkjjlganipbadmpifkikhnadf';
export const ZIP_URL = '/extension/songsurf-clip.zip';

/** null = rien à proposer (à jour, téléphone, fichier absent) ; 'install' | 'update' */
export const extensionOffer = writable(null);

function installedVersion() {
	return new Promise((resolve) => {
		const runtime = globalThis.chrome?.runtime;
		if (!runtime?.sendMessage) return resolve(null);
		const timer = setTimeout(() => resolve(null), 1500);
		try {
			runtime.sendMessage(EXTENSION_ID, { type: 'VERSION' }, (res) => {
				void runtime.lastError; // absente : erreur attendue, à lire pour ne pas la voir en console
				clearTimeout(timer);
				resolve(res?.version ?? null);
			});
		} catch { clearTimeout(timer); resolve(null); }
	});
}

export async function checkExtension() {
	if (!matchMedia('(hover: hover) and (pointer: fine)').matches) return; // téléphone : pas d'extension
	try {
		const r = await fetch('/extension/version.json', { cache: 'no-cache' });
		if (!r.ok) return;
		const { version } = await r.json();
		const mine = await installedVersion();
		extensionOffer.set(!mine ? 'install' : mine.localeCompare(version, undefined, { numeric: true }) < 0 ? 'update' : null);
	} catch { /* pas de bouton, rien de bloquant */ }
}
