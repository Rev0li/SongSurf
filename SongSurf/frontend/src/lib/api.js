async function request(url, options = {}) {
	const response = await fetch(url, {
		headers: { 'Content-Type': 'application/json', ...(options.headers ?? {}) },
		credentials: 'same-origin',
		...options,
	});
	const text = await response.text();
	let data;
	try {
		data = text ? JSON.parse(text) : {};
	} catch {
		data = { success: false, error: text || 'Réponse invalide' };
	}
	if (!response.ok) {
		throw new Error(data?.error ?? `HTTP ${response.status}`);
	}
	return data;
}

export const api = {
	me() {
		return request('/api/me');
	},
	getStatus() {
		return request('/api/status');
	},
	getLibrary() {
		return request('/api/library');
	},
	extract(url) {
		return request('/api/extract', { method: 'POST', body: JSON.stringify({ url }) });
	},
	download(payload) {
		return request('/api/download', { method: 'POST', body: JSON.stringify(payload) });
	},
	downloadPlaylist(payload) {
		return request('/api/download-playlist', { method: 'POST', body: JSON.stringify(payload) });
	},
	history() {
		return request('/api/history');
	},
	historyRetry(ids) {
		return request('/api/history/retry', { method: 'POST', body: JSON.stringify({ ids }) });
	},
	// what : { ids } ou { all: true }
	historyDelete(what) {
		return request('/api/history/delete', { method: 'POST', body: JSON.stringify(what) });
	},
	cancelJob(jobId) {
		return request('/api/cancel', { method: 'POST', body: JSON.stringify({ job_id: jobId }) });
	},
	prepareZip() {
		return request('/api/prepare-zip', { method: 'POST' });
	},
	// { status: 'idle' | 'building' | 'ready' | 'error', done, total, size_mb, download_url?, error? }
	zipStatus() {
		return request('/api/zip-status');
	},
	moveSong(source, targetFolder) {
		return request('/api/library/move', {
			method: 'POST',
			body: JSON.stringify({ source, target_folder: targetFolder }),
		});
	},
	moveFolder(folderPath, newParent) {
		return request('/api/library/move-folder', {
			method: 'POST',
			body: JSON.stringify({ folder_path: folderPath, new_parent: newParent }),
		});
	},
	deleteFolder(folderPath) {
		return request('/api/library/delete-folder', {
			method: 'POST',
			body: JSON.stringify({ folder_path: folderPath }),
		});
	},
	// ts = version stable (incrémentée à l'upload d'une pochette), jamais Date.now() :
	// une URL stable permet au navigateur de mettre l'image en cache.
	getFolderCoverUrl(folderPath, ts = 0) {
		return `/api/library/folder-cover?folder_path=${encodeURIComponent(folderPath)}&t=${ts}`;
	},
	songMeta(path) {
		return request(`/api/library/song-meta?path=${encodeURIComponent(path)}`);
	},
	saveSongMeta(path, tags) {
		return request('/api/library/song-meta/save', { method: 'POST', body: JSON.stringify({ path, tags }) });
	},
	albumTracks(folderPath) {
		return request(`/api/library/album-tracks?folder_path=${encodeURIComponent(folderPath)}`);
	},
	// SSF-13 : albums aux infos incomplètes de toute la bibliothèque (« À remplir »)
	todo() {
		return request('/api/library/todo');
	},
	// fields ⊂ { album, year, genre } — écrit sur tous les titres ; nouveau nom → dossier renommé
	saveAlbumTags(folderPath, fields) {
		return request('/api/library/album-tags/save', {
			method: 'POST',
			body: JSON.stringify({ folder_path: folderPath, ...fields }),
		});
	},
	deleteSong(path) {
		return request('/api/library/delete-song', { method: 'POST', body: JSON.stringify({ path }) });
	},
	albumStatus(folderPath) {
		return request(`/api/library/album-status?folder_path=${encodeURIComponent(folderPath)}`);
	},
	renumberAlbum(folderPath, paths) {
		return request('/api/library/renumber-album', {
			method: 'POST',
			body: JSON.stringify({ folder_path: folderPath, paths }),
		});
	},
	setArtistGenre(folderPath, genre) {
		return request('/api/library/set-artist-genre', {
			method: 'POST',
			body: JSON.stringify({ folder_path: folderPath, genre }),
		});
	},
	auditArtist(path) {
		return request(`/api/library/audit/artist?path=${encodeURIComponent(path)}`);
	},
	auditApply(changes) {
		return request('/api/library/audit/apply', { method: 'POST', body: JSON.stringify({ changes }) });
	},
	getArtistPictureUrl(folderPath, ts = 0) {
		return `/api/library/artist-picture?folder_path=${encodeURIComponent(folderPath)}&t=${ts}`;
	},
	uploadAlbumCover(folderPath, file) {
		const form = new FormData();
		form.append('folder_path', folderPath);
		form.append('image', file);
		return fetch('/api/library/album-cover/upload', { method: 'POST', credentials: 'same-origin', body: form })
			.then(async (r) => { const d = await r.json().catch(() => ({})); if (!r.ok) throw new Error(d.error ?? `HTTP ${r.status}`); return d; });
	},
	uploadArtistCover(folderPath, file) {
		const form = new FormData();
		form.append('folder_path', folderPath);
		form.append('image', file);
		return fetch('/api/library/artist-cover/upload', { method: 'POST', credentials: 'same-origin', body: form })
			.then(async (r) => { const d = await r.json().catch(() => ({})); if (!r.ok) throw new Error(d.error ?? `HTTP ${r.status}`); return d; });
	},
};
