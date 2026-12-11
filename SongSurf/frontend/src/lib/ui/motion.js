// Petits outils de mouvement partagés : fondu d'entrée du contenu, et
// « encre » (indicateur d'onglet) qui glisse d'un onglet à l'autre.
import { fade } from 'svelte/transition';

export const reduced = () => matchMedia('(prefers-reduced-motion: reduce)').matches;

/** Fondu d'entrée du nouveau contenu (onglets) : sur place, sans glisser. */
export const fadeIn = (node) => fade(node, { duration: reduced() ? 0 : 350 });

/**
 * Action Svelte : place l'élément `ink` (enfant positionné en absolu du conteneur)
 * sur l'onglet actif (`selector`), et le refait à chaque changement d'onglet ou
 * de taille. `inset: true` : à l'intérieur de la bordure de l'onglet (touches
 * rv-key) ; sinon sur toute sa largeur (soulignement).
 * Usage : <nav use:tabInk={{ selector: '[aria-current="page"]', key: onLibrary }}>
 */
export function tabInk(container, opts) {
	let o = opts;
	const ink = () => container.querySelector(':scope > .ink');
	function place() {
		const el = ink();
		const tab = container.querySelector(o.selector);
		if (!el || !tab || !tab.offsetWidth) return;
		const b = o.inset ? parseFloat(getComputedStyle(tab).borderLeftWidth) || 0 : 0;
		const tabs = [...container.querySelectorAll(o.all ?? o.selector)];
		Object.assign(el.style, {
			transform: `translate(${tab.offsetLeft + b + (o.shift ?? 0)}px, ${tab.offsetTop + b + (o.shift ?? 0)}px)`,
			width: `${tab.offsetWidth - 2 * b}px`,
			height: `${tab.offsetHeight - 2 * b}px`,
			...(o.radius ? { borderRadius: o.radius(tabs.indexOf(tab), tabs.length) } : {}),
		});
		// Première pose sans animation, glissement ensuite.
		if (!el.dataset.ready) requestAnimationFrame(() => { el.dataset.ready = '1'; });
	}
	const ro = new ResizeObserver(place);
	ro.observe(container);
	place();
	return {
		update(next) { o = next; requestAnimationFrame(place); },
		destroy() { ro.disconnect(); },
	};
}
