export default {
	root: new URL(".", import.meta.url).pathname,
	server: { port: 5300, strictPort: false, host: "127.0.0.1" },
	esbuild: { jsx: "automatic" },
};
