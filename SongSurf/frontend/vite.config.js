import { sveltekit } from '@sveltejs/kit/vite';
import { defineConfig } from 'vite';

// Backend de dev : SongSurf lancé directement (DEV_MODE=true). Autre port → SONGSURF_API=http://localhost:8091
const api = process.env.SONGSURF_API || 'http://localhost:8081';

export default defineConfig({
	plugins: [sveltekit()],
	server: {
		port: 5173,
		proxy: {
			'/api': { target: api, changeOrigin: true },
			'/static': { target: api, changeOrigin: true },
		},
	},
});
