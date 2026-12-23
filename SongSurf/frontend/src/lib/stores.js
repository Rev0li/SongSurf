import { writable, derived } from 'svelte/store';

export const user = writable(null); // { sub, uid, role, pseudo, home_url, version }

export const downloadStatus = writable({
	in_progress: false,
	current_download: null,
	history_last_id: 0,
	progress: null,
	queue_size: 0,
	batch_active: false,
	batch_total: 0,
	batch_done: 0,
	batch_percent: 0,
	is_mine: true,
	pending: [],
	worker: null, // { songs_before_mine, owner (admin), current (admin) }
});

export const workerBusy = derived(
	downloadStatus,
	($s) => !!$s.in_progress || ($s.queue_size ?? 0) > 0 || !!$s.batch_active
);

export const workerBusyByOther = derived(
	downloadStatus,
	($s) => (!!$s.in_progress || ($s.queue_size ?? 0) > 0 || !!$s.batch_active) && !$s.is_mine
);

// Theme: 'light' | 'dark' — partagé avec le portail (cookie rv_theme), voir +layout.svelte
export const theme = writable('light');

// ── Toasts ────────────────────────────────────────────────────────────────────

export const toasts = writable([]); // [{ id, message, type }]

let _toastId = 0;

export function addToast(message, type = 'info', duration = 4000) {
	const id = ++_toastId;
	toasts.update((list) => [...list, { id, message, type }]);
	if (duration > 0) setTimeout(() => removeToast(id), duration);
	return id;
}

export function removeToast(id) {
	toasts.update((list) => list.filter((t) => t.id !== id));
}

// ── Confirmation modal ──────────────────────────────────────────────────────────
// Remplace le confirm() natif par une modal SongSurf. Drop-in : await confirmAction(...).

export const confirmState = writable(null); // { title, message, confirmLabel, cancelLabel, danger, openedAt, resolve } | null

/**
 * Affiche une modal de confirmation et résout à true (confirmé) / false (annulé).
 * @param {{ title?: string, message: string, confirmLabel?: string, cancelLabel?: string, danger?: boolean }} opts
 * @returns {Promise<boolean>}
 */
export function confirmAction(opts) {
	return new Promise((resolve) => {
		confirmState.set({
			title: opts.title ?? 'Confirmer',
			message: opts.message ?? '',
			confirmLabel: opts.confirmLabel ?? 'OK',
			cancelLabel: opts.cancelLabel ?? 'Annuler',
			danger: opts.danger ?? false,
			// Instant d'ouverture : la touche qui a ouvert la modal (ex. Entrée dans un champ)
			// ne doit pas la valider dans la foulée — voir ConfirmModal.onKeydown.
			openedAt: performance.now(),
			resolve,
		});
	});
}
