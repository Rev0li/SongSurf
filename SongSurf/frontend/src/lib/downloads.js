// Téléchargements vus par l'utilisateur : le titre en cours, la file (/api/status)
// et l'historique durable gardé par le serveur (/api/history).
import { writable, derived } from 'svelte/store';
import { api } from '#lib/api.js';
import { downloadStatus, addToast } from '#lib/stores.js';
import { asText, primaryArtist } from '#lib/utils.js';

/** [{ id, status: 'done'|'skipped'|'error', title, artist, album, file_path, error, can_retry, created_at }] (récent d'abord) */
export const dlHistory = writable([]);

let shownRev = null;  // history_last_id du dernier chargement
let newestSeen = null; // plus grand id déjà vu (null = premier chargement)

async function loadHistory() {
	const { entries } = await api.history();
	const fresh = newestSeen === null ? [] : entries.filter((e) => e.id > newestSeen);
	newestSeen = Math.max(newestSeen ?? 0, ...entries.map((e) => e.id));
	dlHistory.set(entries);
	return fresh;
}

/**
 * À appeler après chaque /api/status : recharge l'historique s'il a changé. Renvoie
 * les nouvelles entrées { completed: [...], failed: [...] } (vide au 1er appel).
 */
export async function ingestStatus(st) {
	const rev = st.history_last_id ?? 0;
	if (rev === shownRev) return { completed: [], failed: [] };
	const fresh = await loadHistory();
	shownRev = rev;
	return { completed: fresh.filter((e) => e.status !== 'error'), failed: fresh.filter((e) => e.status === 'error') };
}

/** Relance des échecs ; le serveur les retire de l'historique une fois repartis. */
export async function retryHistory(entries) {
	const ids = entries.filter((e) => e.can_retry).map((e) => e.id);
	if (!ids.length) return;
	try {
		const { retried } = await api.historyRetry(ids);
		addToast(retried > 1 ? `${retried} ajouts relancés.` : `« ${asText(entries[0].title, '…')} » relancé.`, 'info');
	} catch (e) {
		addToast(e.message || 'Impossible de relancer.', 'error', 8000);
	}
	await loadHistory().catch(() => {});
}

/** entries, ou 'all' pour tout vider. */
export async function deleteHistory(entries) {
	try {
		await api.historyDelete(entries === 'all' ? { all: true } : { ids: entries.map((e) => e.id) });
		await loadHistory();
	} catch (e) {
		addToast(e.message || 'Impossible d\'effacer.', 'error');
	}
}

/** Arrête un ajout : titres en attente retirés, titre en cours interrompu. */
export async function cancelDownload(jobId) {
	try {
		await api.cancelJob(jobId);
		downloadStatus.update((s) => ({ ...s, jobs: (s.jobs ?? []).filter((j) => j.job_id !== jobId) }));
		addToast('Ajout arrêté.', 'info');
	} catch (e) {
		addToast(e.message || 'Impossible d\'arrêter cet ajout.', 'error');
	}
}

// ── Regroupement : un album = une ligne, échecs et réussites séparés ─────────
export const albumKey = (artist, album) => `${primaryArtist(artist ?? '').toLowerCase()}|${asText(album).toLowerCase()}`;

export function groupHistory(list) {
	const groups = new Map();
	for (const h of list) {
		const status = h.status === 'error' ? 'error' : 'done';
		// Échecs : une ligne par raison, pour décider de chacune (Réessayer / Annuler)
		const key = `${status}|${h.album ? albumKey(h.artist, h.album) : h.id}|${status === 'error' ? h.error : ''}`;
		if (!groups.has(key)) groups.set(key, { key, status, album: h.album, artist: h.artist ? primaryArtist(h.artist) : '', items: [] });
		groups.get(key).items.push(h);
	}
	return [...groups.values()];
}

/** Chemin « Artiste/Album » d'un groupe, sinon null. */
export function albumOf(g) {
	const parts = (g.items.find((h) => h.file_path)?.file_path ?? '').split('/');
	return parts.length >= 3 ? parts.slice(0, -1).join('/') : null;
}

/** Vidéo (admin) : dans Jellyfin, pas dans Ma musique. */
export const isVideo = (g) => g.items.some((h) => h.file_path?.endsWith('.mp4'));

export function historyLabel(g) {
	const n = g.items.length;
	if (g.status === 'error') return n > 1 ? `${n} titres en échec : ${g.items[0].error}` : `Échec : ${g.items[0].error}`;
	const skipped = g.items.filter((h) => h.status === 'skipped').length;
	if (isVideo(g)) return skipped ? 'Déjà dans tes vidéos' : 'Ajoutée à tes vidéos';
	if (n === 1) return skipped ? 'Déjà dans ta bibliothèque' : 'Ajouté à Ma musique';
	if (skipped === n) return `${n} titres déjà dans ta bibliothèque`;
	return `${n - skipped} titre${n - skipped > 1 ? 's' : ''} ajouté${n - skipped > 1 ? 's' : ''}${skipped ? `, ${skipped} déjà là` : ''}`;
}

// Avancement : le serveur estime celui du titre en cours au temps écoulé
// (current_percent, qui ne recule pas). Un album = un job = une seule ligne
// « 3 / 12 titres » dont la barre avance titre après titre.
// La barre d'un job ne recule jamais (petit creux possible entre deux titres).
const maxSeen = new Map();
function keepMax(key, pct) {
	const v = Math.max(maxSeen.get(key) ?? 0, pct);
	maxSeen.set(key, v);
	return v;
}

/**
 * Vue « En cours » : { jobs, running, current, pending, waitingOther, songsBefore, active, count }
 * jobs : [{ key, isAlbum, album, artist, title, total, done, active, percent, currentTitle }]
 * running : le job dont un titre est en cours (mini-barre), sinon null.
 */
export const myDownloads = derived(downloadStatus, ($s) => {
	const mine = !!$s.is_mine && !!$s.in_progress && !!$s.current_download;
	const current = mine ? $s.current_download.metadata ?? {} : null;
	const curPct = mine ? Math.max(0, Math.min(100, Number($s.current_percent ?? 0))) : 0;
	const pending = $s.pending ?? [];
	const busyOther = !$s.is_mine && (!!$s.in_progress || ($s.queue_size ?? 0) > 0);

	const live = new Set();
	const jobs = ($s.jobs ?? []).map((j) => {
		const total = Math.max(1, Number(j.total ?? 1));
		const done = Math.max(0, total - Number(j.remaining ?? total));
		const running = !!j.active && mine;
		const key = `${j.job_id}:${total}:${j.album}`; // pas le titre : il change à chaque piste
		live.add(key);
		return {
			key, jobId: j.job_id, total, done, isAlbum: total > 1,
			album: asText(j.album), artist: asText(j.artist), title: asText(j.title, '…'),
			active: running,
			currentTitle: running ? asText(current?.title, '') : '',
			percent: keepMax(key, ((done + (running ? curPct / 100 : 0)) / total) * 100),
		};
	});
	for (const k of maxSeen.keys()) if (!live.has(k)) maxSeen.delete(k);

	const count = jobs.reduce((n, j) => n + j.total - j.done, 0) || (current ? 1 : 0) + pending.length;
	return {
		jobs,
		current,
		running: jobs.find((j) => j.active) ?? null,
		pending,
		waitingOther: busyOther && pending.length > 0,
		songsBefore: Number($s.worker?.songs_before_mine ?? 0),
		active: !!current || pending.length > 0 || jobs.length > 0,
		count,
	};
});

/** Ajouts restants aujourd'hui, titres en file déduits (membres) ; null = illimité (admin) ou inconnu. */
export const dailyLeft = derived(downloadStatus, ($s) =>
	$s.daily_limit ? ($s.daily_left ?? null) : null);
