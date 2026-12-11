// Transitions entre les pages de « Ma musique » : accueil ⇄ artiste ⇄ album.
//
// S'appuie sur l'API View Transitions du navigateur (Chrome 111+, Safari 18+,
// Firefox 144+), branchée sur la navigation de SvelteKit (onNavigate), comme
// le recommande la doc de SvelteKit. Le navigateur photographie la page avant
// et après, puis anime de l'une à l'autre : la pochette (ou la photo d'artiste)
// touchée vole jusqu'à sa place sur la nouvelle page, le reste se fond ;
// en-tête, onglets et mini-barre restent immobiles (styles/app.css).
// Sans l'API, ou avec « réduire les animations » : changement de page direct.
//
// Pochettes partagées : attribut data-vt="album:<chemin>" ou "artist:<chemin>"
// sur la pochette (ou sur un élément qui la contient). Une seule doit porter le
// nom de transition à la fois : on prend la première visible à l'écran.
//
// Ralenti pour régler les transitions : ?slowmo=5 dans l'URL (mémorisé sur
// l'appareil), ?slowmo=1 pour revenir à la normale.

import { onNavigate } from '$app/navigation';

const NAME = 'ssf-hero';
const LS_SLOW = 'ssf.slowmo';

const reduced = () => matchMedia('(prefers-reduced-motion: reduce)').matches;

// Élément partagé entre les deux pages : l'album ouvert ou quitté en priorité,
// sinon l'artiste.
function heroKey(from, to) {
	const p = (u, k) => u.searchParams.get(k);
	if (p(to, 'album')) return `album:${p(to, 'album')}`;
	if (p(from, 'album')) return `album:${p(from, 'album')}`;
	if (p(to, 'artist')) return `artist:${p(to, 'artist')}`;
	if (p(from, 'artist')) return `artist:${p(from, 'artist')}`;
	return '';
}

function find(key) {
	if (!key) return null;
	for (const el of document.querySelectorAll(`[data-vt="${CSS.escape(key)}"]`)) {
		const cover = el.matches('.cover') ? el : el.querySelector('.cover') ?? el;
		const r = cover.getBoundingClientRect();
		const onScreen = r.width > 0 && r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth;
		if (onScreen && getComputedStyle(el).visibility !== 'hidden') return cover;
	}
	return null;
}

let named = null;
function name(el) {
	unname();
	if (el) { el.style.viewTransitionName = NAME; named = el; }
}
function unname() {
	if (named) named.style.viewTransitionName = '';
	named = null;
}

// La nouvelle photo doit être chargée avant la prise de vue, sinon la pochette
// vole « vide » (initiales) puis l'image apparaît d'un coup à l'arrivée.
function ready(el) {
	const img = el?.querySelector('img');
	if (!img || img.complete) return Promise.resolve();
	return Promise.race([img.decode().catch(() => {}), new Promise((r) => setTimeout(r, 300))]);
}

function slowmo() {
	const q = new URLSearchParams(location.search).get('slowmo');
	try {
		if (q) localStorage.setItem(LS_SLOW, q);
		return Math.max(1, Number(localStorage.getItem(LS_SLOW)) || 1);
	} catch { return 1; }
}

/** À appeler une fois dans la page « Ma musique ». */
export function libraryTransitions() {
	onNavigate((nav) => {
		const { from, to } = nav;
		if (!document.startViewTransition || reduced() || !from || !to) return;
		if (from.url.pathname !== '/library' || to.url.pathname !== '/library') return;
		if (from.url.search === to.url.search) return;

		const key = heroKey(from.url, to.url);
		const root = document.documentElement;
		root.style.setProperty('--vt-slow', String(slowmo()));
		name(find(key));

		return new Promise((resolve) => {
			const vt = document.startViewTransition(async () => {
				unname();
				resolve();
				await nav.complete;
				const el = find(key);
				await ready(el);
				name(el);
			});
			vt.finished.finally(unname);
		});
	});
}
